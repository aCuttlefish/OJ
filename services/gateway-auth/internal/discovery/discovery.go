package discovery

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/url"
	"strconv"
	"strings"
	"sync/atomic"

	"github.com/nacos-group/nacos-sdk-go/v2/clients"
	"github.com/nacos-group/nacos-sdk-go/v2/clients/naming_client"
	"github.com/nacos-group/nacos-sdk-go/v2/common/constant"
	"github.com/nacos-group/nacos-sdk-go/v2/vo"

	"oj-microservices/gateway-auth/internal/config"
)

var ErrNoHealthyInstances = errors.New("no healthy service instances available")

// ServiceDiscovery abstracts Nacos and static fallback discovery.
type ServiceDiscovery interface {
	Register(ctx context.Context) error
	Deregister() error
	PickInstance(serviceName string) (*url.URL, error)
}

// StaticDiscovery resolves services via configured URLs when DISCOVERY_MODE=static.
type StaticDiscovery struct {
	targets map[string]*url.URL
}

// NewStaticDiscovery creates a static service resolver.
func NewStaticDiscovery(problemURL, aiAgentURL string) (*StaticDiscovery, error) {
	pURL, err := url.Parse(problemURL)
	if err != nil {
		return nil, fmt.Errorf("invalid PROBLEM_SERVICE_URL: %w", err)
	}
	aURL, err := url.Parse(aiAgentURL)
	if err != nil {
		return nil, fmt.Errorf("invalid AI_AGENT_SERVICE_URL: %w", err)
	}
	return &StaticDiscovery{
		targets: map[string]*url.URL{
			"problem-submission": pURL,
			"ai-agent":           aURL,
		},
	}, nil
}

func (s *StaticDiscovery) Register(ctx context.Context) error { return nil }
func (s *StaticDiscovery) Deregister() error                  { return nil }

func (s *StaticDiscovery) PickInstance(serviceName string) (*url.URL, error) {
	u, ok := s.targets[serviceName]
	if !ok || u == nil {
		return nil, fmt.Errorf("%w: %s", ErrNoHealthyInstances, serviceName)
	}
	copyURL := *u
	return &copyURL, nil
}

// NacosDiscovery implements ServiceDiscovery using nacos-sdk-go/v2 (gRPC).
type NacosDiscovery struct {
	client             naming_client.INamingClient
	serviceName        string
	group              string
	port               uint64
	ip                 string
	deregisterOnExit   bool
	rrCounter          atomic.Uint64
}

// NewNacosDiscovery initializes the Nacos v2 naming client.
func NewNacosDiscovery(cfg config.Config) (*NacosDiscovery, error) {
	host, port := parseNacosAddr(cfg.NacosAddr)
	cc := constant.NewClientConfig(
		constant.WithNamespaceId(config.NormalizeNamespace(cfg.NacosNamespace)),
		constant.WithTimeoutMs(5000),
		constant.WithNotLoadCacheAtStart(true),
		constant.WithLogDir("/tmp/nacos/log"),
		constant.WithCacheDir("/tmp/nacos/cache"),
		constant.WithLogLevel("warn"),
	)
	sc := []constant.ServerConfig{
		*constant.NewServerConfig(host, port),
	}
	client, err := clients.NewNamingClient(vo.NacosClientParam{
		ClientConfig:  cc,
		ServerConfigs: sc,
	})
	if err != nil {
		return nil, err
	}

	regIP := cfg.RegisterIP
	if regIP == "" {
		regIP = detectOutboundIP(host)
	}

	return &NacosDiscovery{
		client:           client,
		serviceName:      cfg.ServiceName,
		group:            cfg.NacosGroup,
		port:             uint64(cfg.ServicePort),
		ip:               regIP,
		deregisterOnExit: cfg.NacosDeregisterExit,
	}, nil
}

func (n *NacosDiscovery) Register(ctx context.Context) error {
	ok, err := n.client.RegisterInstance(vo.RegisterInstanceParam{
		Ip:          n.ip,
		Port:        n.port,
		ServiceName: n.serviceName,
		GroupName:   n.group,
		ClusterName: "DEFAULT",
		Weight:      10,
		Enable:      true,
		Healthy:     true,
		Ephemeral:   true,
	})
	if err != nil {
		return err
	}
	if !ok {
		return errors.New("nacos RegisterInstance returned false")
	}
	return nil
}

func (n *NacosDiscovery) Deregister() error {
	if !n.deregisterOnExit {
		return nil
	}
	_, err := n.client.DeregisterInstance(vo.DeregisterInstanceParam{
		Ip:          n.ip,
		Port:        n.port,
		ServiceName: n.serviceName,
		GroupName:   n.group,
		Cluster:     "DEFAULT",
		Ephemeral:   true,
	})
	return err
}

func (n *NacosDiscovery) PickInstance(serviceName string) (*url.URL, error) {
	instances, err := n.client.SelectInstances(vo.SelectInstancesParam{
		ServiceName: serviceName,
		GroupName:   n.group,
		Clusters:    []string{"DEFAULT"},
		HealthyOnly: true,
	})
	if err != nil || len(instances) == 0 {
		if err != nil {
			return nil, fmt.Errorf("%w (%s): %v", ErrNoHealthyInstances, serviceName, err)
		}
		return nil, fmt.Errorf("%w (%s)", ErrNoHealthyInstances, serviceName)
	}
	idx := n.rrCounter.Add(1) - 1
	chosen := instances[idx%uint64(len(instances))]
	return url.Parse(fmt.Sprintf("http://%s:%d", chosen.Ip, chosen.Port))
}

func parseNacosAddr(raw string) (string, uint64) {
	clean := strings.TrimSpace(raw)
	clean = strings.TrimPrefix(clean, "http://")
	clean = strings.TrimPrefix(clean, "https://")
	clean = strings.Split(clean, "/")[0]
	host, portStr, err := net.SplitHostPort(clean)
	if err != nil {
		if clean == "" {
			return "nacos", 8848
		}
		return clean, 8848
	}
	p, err := strconv.ParseUint(portStr, 10, 64)
	if err != nil || p == 0 {
		p = 8848
	}
	return host, p
}

func detectOutboundIP(targetHost string) string {
	conn, err := net.Dial("udp", net.JoinHostPort(targetHost, "80"))
	if err == nil {
		defer conn.Close()
		if addr, ok := conn.LocalAddr().(*net.UDPAddr); ok && addr.IP != nil {
			return addr.IP.String()
		}
	}
	addrs, err := net.InterfaceAddrs()
	if err == nil {
		for _, a := range addrs {
			if ipnet, ok := a.(*net.IPNet); ok && !ipnet.IP.IsLoopback() && ipnet.IP.To4() != nil {
				return ipnet.IP.String()
			}
		}
	}
	return "127.0.0.1"
}

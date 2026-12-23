package discovery

import (
	"context"
	"log"
	"net"
	"strconv"
	"strings"
	"time"

	"github.com/nacos-group/nacos-sdk-go/v2/clients"
	"github.com/nacos-group/nacos-sdk-go/v2/clients/naming_client"
	"github.com/nacos-group/nacos-sdk-go/v2/common/constant"
	"github.com/nacos-group/nacos-sdk-go/v2/vo"
)

type Config struct {
	Addr, Namespace, Group, RegisterIP string
	Port                               int
	Deregister                         bool
}

// Run maintains one ephemeral registration until ctx is canceled.
func Run(ctx context.Context, cfg Config) {
	run(ctx, cfg, clients.NewNamingClient, 3*time.Second)
}

type clientFactory func(vo.NacosClientParam) (naming_client.INamingClient, error)

func run(ctx context.Context, cfg Config, create clientFactory, interval time.Duration) {
	params := cfg.clientParams()
	group := strings.TrimSpace(cfg.Group)
	if group == "" {
		group = constant.DEFAULT_GROUP
	}
	instance := vo.RegisterInstanceParam{
		ServiceName: "problem-submission",
		GroupName:   group,
		ClusterName: "DEFAULT",
		Ip:          strings.TrimSpace(cfg.RegisterIP),
		Port:        uint64(cfg.Port),
		Weight:      10,
		Enable:      true,
		Healthy:     true,
		Ephemeral:   true,
	}

	var client naming_client.INamingClient
	if !retry(ctx, interval, func() (bool, error) {
		var err error
		if instance.Ip == "" {
			instance.Ip, err = outboundIP(ctx, params.ServerConfigs[0])
			if err != nil {
				return false, err
			}
		}
		client, err = create(params)
		return err == nil, err
	}) {
		return
	}
	defer client.CloseClient()
	if !retry(ctx, interval, func() (bool, error) {
		return client.RegisterInstance(instance)
	}) {
		return
	}
	log.Printf("Nacos registered %s at %s:%d", instance.ServiceName, instance.Ip, instance.Port)
	<-ctx.Done()
	if cfg.Deregister {
		deregister(client, instance)
	}
}

func retry(ctx context.Context, interval time.Duration, attempt func() (bool, error)) bool {
	for ctx.Err() == nil {
		ok, err := attempt()
		if ok && err == nil {
			return true
		}
		log.Printf("Nacos registration failed (ok=%t, err=%v), retrying in %s", ok, err, interval)
		select {
		case <-ctx.Done():
			return false
		case <-time.After(interval):
		}
	}
	return false
}

func deregister(client naming_client.INamingClient, instance vo.RegisterInstanceParam) {
	ok, err := client.DeregisterInstance(vo.DeregisterInstanceParam{
		ServiceName: instance.ServiceName,
		GroupName:   instance.GroupName,
		Cluster:     instance.ClusterName,
		Ip:          instance.Ip,
		Port:        instance.Port,
		Ephemeral:   instance.Ephemeral,
	})
	if err != nil || !ok {
		log.Printf("Nacos deregistration failed (err=%v)", err)
	}
}

func (cfg Config) clientParams() vo.NacosClientParam {
	namespace := strings.TrimSpace(cfg.Namespace)
	if strings.EqualFold(namespace, "public") {
		namespace = ""
	}
	addr := strings.TrimSpace(cfg.Addr)
	addr = strings.TrimPrefix(strings.TrimPrefix(addr, "http://"), "https://")
	addr, _, _ = strings.Cut(addr, "/")
	host, rawPort, err := net.SplitHostPort(addr)
	if err != nil {
		host = addr
	}
	port, err := strconv.ParseUint(rawPort, 10, 16)
	if err != nil || port == 0 {
		port = 8848
	}
	return vo.NacosClientParam{
		ClientConfig: constant.NewClientConfig(
			constant.WithNamespaceId(namespace),
			constant.WithTimeoutMs(5000),
			constant.WithNotLoadCacheAtStart(true),
			constant.WithLogDir("/tmp/nacos/log"),
			constant.WithCacheDir("/tmp/nacos/cache"),
			constant.WithLogLevel("warn"),
		),
		ServerConfigs: []constant.ServerConfig{*constant.NewServerConfig(host, port)},
	}
}

// Ask the routing table which local address reaches Nacos without sending a packet.
func outboundIP(ctx context.Context, server constant.ServerConfig) (string, error) {
	dialer := net.Dialer{Timeout: 3 * time.Second}
	addr := net.JoinHostPort(server.IpAddr, strconv.FormatUint(server.Port, 10))
	conn, err := dialer.DialContext(ctx, "udp4", addr)
	if err != nil {
		return "", err
	}
	defer conn.Close()
	return conn.LocalAddr().(*net.UDPAddr).IP.String(), nil
}

package discovery

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/nacos-group/nacos-sdk-go/v2/clients/naming_client"
	"github.com/nacos-group/nacos-sdk-go/v2/vo"
)

type fakeClient struct {
	naming_client.INamingClient
	register   func(vo.RegisterInstanceParam) (bool, error)
	deregister []vo.DeregisterInstanceParam
	closed     int
}

func (c *fakeClient) RegisterInstance(p vo.RegisterInstanceParam) (bool, error) {
	return c.register(p)
}

func (c *fakeClient) DeregisterInstance(p vo.DeregisterInstanceParam) (bool, error) {
	c.deregister = append(c.deregister, p)
	return true, nil
}

func (c *fakeClient) CloseClient() { c.closed++ }

func TestRegistrationRetriesAndDeregistersSameInstance(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	cfg := Config{
		Addr: "http://registry:8850/nacos", Namespace: " public ",
		RegisterIP: "10.0.0.12", Port: 8081, Deregister: true,
	}
	starting := errors.New("Nacos is starting")
	var created, attempts int
	client := &fakeClient{register: func(p vo.RegisterInstanceParam) (bool, error) {
		attempts++
		switch attempts {
		case 1:
			return false, starting
		case 2:
			return false, nil
		}
		if p.ServiceName != "problem-submission" || p.GroupName != "DEFAULT_GROUP" ||
			p.ClusterName != "DEFAULT" || !p.Ephemeral || !p.Healthy || !p.Enable ||
			p.Weight <= 0 || p.Ip != cfg.RegisterIP || p.Port != 8081 {
			t.Fatalf("unexpected registration: %+v", p)
		}
		cancel()
		return true, nil
	}}
	run(ctx, cfg, func(p vo.NacosClientParam) (naming_client.INamingClient, error) {
		created++
		if created == 1 {
			return nil, starting
		}
		server, cc := p.ServerConfigs[0], p.ClientConfig
		if server.IpAddr != "registry" || server.Port != 8850 || cc.NamespaceId != "" ||
			cc.LogDir != "/tmp/nacos/log" || cc.CacheDir != "/tmp/nacos/cache" ||
			!cc.NotLoadCacheAtStart || cc.TimeoutMs == 0 {
			t.Fatalf("unexpected client parameters: %+v, %+v", server, cc)
		}
		return client, nil
	}, 0)
	if created != 2 || attempts != 3 || client.closed != 1 {
		t.Fatalf("created=%d, attempts=%d, closed=%d", created, attempts, client.closed)
	}
	want := vo.DeregisterInstanceParam{
		ServiceName: "problem-submission", GroupName: "DEFAULT_GROUP", Cluster: "DEFAULT",
		Ip: cfg.RegisterIP, Port: 8081, Ephemeral: true,
	}
	if len(client.deregister) != 1 || client.deregister[0] != want {
		t.Fatalf("unexpected deregistration: %+v", client.deregister)
	}
}

func TestCloseWithoutDeregister(t *testing.T) {
	for _, tc := range []struct {
		name       string
		registered bool
		deregister bool
	}{
		{"disabled", true, false},
		{"canceled during retry", false, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ctx, cancel := context.WithCancel(context.Background())
			defer cancel()
			cfg := Config{
				Addr: "registry", Namespace: "test-id", Group: "testing",
				RegisterIP: "10.0.0.12", Port: 9081, Deregister: tc.deregister,
			}
			client := &fakeClient{register: func(p vo.RegisterInstanceParam) (bool, error) {
				if p.GroupName != "testing" || p.Port != 9081 {
					t.Fatalf("unexpected registration: %+v", p)
				}
				cancel()
				return tc.registered, nil
			}}
			run(ctx, cfg, func(p vo.NacosClientParam) (naming_client.INamingClient, error) {
				if p.ClientConfig.NamespaceId != "test-id" || p.ServerConfigs[0].Port != 8848 {
					t.Fatal("custom namespace or default port ignored")
				}
				return client, nil
			}, time.Hour)
			if ctx.Err() == nil || client.closed != 1 || len(client.deregister) != 0 {
				t.Fatalf("closed=%d, deregistrations=%v", client.closed, client.deregister)
			}
		})
	}
}

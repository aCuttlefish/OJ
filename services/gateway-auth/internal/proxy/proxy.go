package proxy

import (
	"context"
	"net"
	"net/http"
	"net/http/httputil"
	"strings"
	"sync"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/sony/gobreaker"

	"oj-microservices/gateway-auth/internal/discovery"
	"oj-microservices/gateway-auth/internal/response"
)

// ServiceProxy routes requests to a named downstream service protected by TwoStepCircuitBreaker.
type ServiceProxy struct {
	serviceName   string
	discovery     discovery.ServiceDiscovery
	cb            *gobreaker.TwoStepCircuitBreaker
	transport     *http.Transport
	isSSE         bool
	reqTimeout    time.Duration
}

// NewServiceProxy creates a circuit-broken ReverseProxy handler for problem-submission or ai-agent.
func NewServiceProxy(serviceName string, disc discovery.ServiceDiscovery, isSSE bool) *ServiceProxy {
	headerTimeout := 5 * time.Second
	reqTimeout := 5 * time.Second
	if isSSE {
		// SSE stream must wait up to 60s for response headers and NEVER apply a total request timeout.
		headerTimeout = 60 * time.Second
		reqTimeout = 0
	}

	tr := &http.Transport{
		DialContext: (&net.Dialer{
			Timeout:   3 * time.Second,
			KeepAlive: 30 * time.Second,
		}).DialContext,
		MaxIdleConns:          200,
		MaxIdleConnsPerHost:   100,
		IdleConnTimeout:       90 * time.Second,
		ResponseHeaderTimeout: headerTimeout,
		DisableCompression:    isSSE,
	}

	cb := gobreaker.NewTwoStepCircuitBreaker(gobreaker.Settings{
		Name:        serviceName,
		MaxRequests: 1,
		Interval:    30 * time.Second,
		Timeout:     15 * time.Second,
		ReadyToTrip: func(counts gobreaker.Counts) bool {
			return counts.ConsecutiveFailures >= 3
		},
	})

	return &ServiceProxy{
		serviceName: serviceName,
		discovery:   disc,
		cb:          cb,
		transport:   tr,
		isSSE:       isSSE,
		reqTimeout:  reqTimeout,
	}
}

// Handle proxies the incoming Gin request to a healthy downstream instance.
func (p *ServiceProxy) Handle(c *gin.Context) {
	done, err := p.cb.Allow()
	if err != nil {
		response.Error(c, http.StatusServiceUnavailable, response.CodeCircuitOpen, p.serviceName+" circuit breaker is open")
		return
	}

	var once sync.Once
	finish := func(success bool) {
		once.Do(func() {
			done(success)
		})
	}

	target, err := p.discovery.PickInstance(p.serviceName)
	if err != nil || target == nil {
		finish(false)
		response.Error(c, http.StatusServiceUnavailable, response.CodeCircuitOpen, p.serviceName+" has no healthy instances")
		return
	}

	if p.reqTimeout > 0 {
		ctx, cancel := context.WithTimeout(c.Request.Context(), p.reqTimeout)
		defer cancel()
		c.Request = c.Request.WithContext(ctx)
	}

	rp := &httputil.ReverseProxy{
		Transport: p.transport,
		Director: func(req *http.Request) {
			req.URL.Scheme = target.Scheme
			req.URL.Host = target.Host
			req.URL.Path = joinPaths(target.Path, req.URL.Path)
			req.Host = target.Host
			if p.isSSE {
				req.Header.Del("Accept-Encoding")
			}
		},
		ModifyResponse: func(resp *http.Response) error {
			// Only 5xx responses count as circuit-breaker failures; 4xx never trips the breaker.
			// Calling finish() here immediately releases Half-Open without blocking on long SSE streams.
			finish(resp.StatusCode < 500)
			return nil
		},
		ErrorHandler: func(rw http.ResponseWriter, req *http.Request, proxyErr error) {
			finish(false)
			if !c.Writer.Written() {
				response.Error(c, http.StatusServiceUnavailable, response.CodeCircuitOpen, p.serviceName+" unavailable: "+proxyErr.Error())
			}
		},
	}

	if p.isSSE {
		rp.FlushInterval = -1
	}

	// Wrap Gin's ResponseWriter without http.CloseNotifier to prevent Gin v1.10's
	// unchecked type-assertion panic when underlying writers (e.g. httptest.ResponseRecorder)
	// lack CloseNotify; client cancellation is handled via c.Request.Context().
	pw := &plainFlushWriter{ResponseWriter: c.Writer, flusher: c.Writer}
	rp.ServeHTTP(pw, c.Request)
}

type plainFlushWriter struct {
	http.ResponseWriter
	flusher http.Flusher
}

func (w *plainFlushWriter) Flush() {
	if w.flusher != nil {
		w.flusher.Flush()
	}
}

func joinPaths(base, reqPath string) string {
	if base == "" || base == "/" {
		return reqPath
	}
	return strings.TrimRight(base, "/") + "/" + strings.TrimLeft(reqPath, "/")
}

package api

import (
	"context"
	"net/http"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
)

func metrics() (gin.HandlerFunc, gin.HandlerFunc) {
	requests := prometheus.NewCounterVec(prometheus.CounterOpts{
		Name: "http_requests_total", Help: "Completed HTTP requests.",
	}, []string{"method", "path", "status"})
	duration := prometheus.NewHistogramVec(prometheus.HistogramOpts{
		Name: "http_request_duration_seconds", Help: "HTTP request latency in seconds.",
	}, []string{"method", "path"})
	reg := prometheus.NewRegistry()
	reg.MustRegister(requests, duration)
	// Expose both families even when Prometheus sends the very first request.
	requests.WithLabelValues("GET", "/metrics", "200")
	duration.WithLabelValues("GET", "/metrics")
	measure := func(c *gin.Context) {
		start := time.Now()
		c.Next()
		// Bound metric cardinality: never label a series with a submitted ID or an arbitrary URL.
		path, method := c.FullPath(), c.Request.Method
		if path == "" {
			path, method = "unmatched", "other"
		}
		requests.WithLabelValues(method, path, strconv.Itoa(c.Writer.Status())).Inc()
		duration.WithLabelValues(method, path).Observe(time.Since(start).Seconds())
	}
	return measure, gin.WrapH(promhttp.HandlerFor(reg, promhttp.HandlerOpts{}))
}

func checkHealth(health func(context.Context) map[string]string) gin.HandlerFunc {
	return func(c *gin.Context) {
		ctx, cancel := context.WithTimeout(c.Request.Context(), 2*time.Second)
		defer cancel()
		deps := health(ctx)
		status, code := "ok", http.StatusOK
		if deps["opengauss"] != "ok" || deps["rabbitmq"] != "ok" {
			status, code = "down", http.StatusServiceUnavailable
		} else if deps["redis"] != "ok" {
			status = "degraded"
		}
		c.JSON(code, gin.H{"status": status, "service": "problem-submission", "dependencies": deps})
	}
}

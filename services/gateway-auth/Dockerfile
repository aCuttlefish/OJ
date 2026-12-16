# ==============================================================================
# Multi-stage Dockerfile for gateway-auth (Go 1.22 -> Alpine 3.19)
# ==============================================================================
FROM golang:1.22-alpine AS builder

ARG GOPROXY=https://goproxy.cn,direct
ENV GOPROXY=${GOPROXY} \
    CGO_ENABLED=0 \
    GOOS=linux

WORKDIR /src

COPY go.mod go.sum* ./
RUN go mod download

COPY . .
RUN go build -ldflags="-s -w" -o /out/gateway-auth ./cmd/server

FROM alpine:3.19

RUN apk add --no-cache ca-certificates tzdata \
    && adduser -D -u 10001 ojgw \
    && mkdir -p /app /tmp/nacos/log /tmp/nacos/cache \
    && chown -R ojgw:ojgw /app /tmp/nacos

WORKDIR /app
COPY --from=builder /out/gateway-auth /app/gateway-auth

USER ojgw
EXPOSE 8080

ENTRYPOINT ["/app/gateway-auth"]

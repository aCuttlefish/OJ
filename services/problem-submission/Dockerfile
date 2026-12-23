FROM golang:1.22-alpine AS builder
ARG GOPROXY=https://proxy.golang.org,direct
WORKDIR /src
COPY go.mod go.sum ./
COPY cmd ./cmd
COPY internal ./internal
RUN --mount=type=tmpfs,target=/go/pkg/mod \
    --mount=type=tmpfs,target=/root/.cache/go-build \
    --mount=type=tmpfs,target=/tmp \
    CGO_ENABLED=0 go build -mod=readonly -trimpath -tags=nomsgpack -ldflags="-s -w" -o /out/problem-submission ./cmd/server

FROM alpine:3.19
RUN addgroup -S oj && adduser -S -G oj oj \
    && mkdir -p /tmp/nacos/log /tmp/nacos/cache \
    && chown -R oj:oj /tmp/nacos
COPY --from=builder /out/problem-submission /usr/local/bin/problem-submission
USER oj
EXPOSE 8081
ENTRYPOINT ["problem-submission"]

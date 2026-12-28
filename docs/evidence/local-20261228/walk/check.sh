#!/bin/bash
set -eu
sleep 3
for port in 8080 8081 8082 8083; do
  echo "GET  127.0.0.1:$port/health"
  curl --noproxy '*' -sf "http://127.0.0.1:$port/health" | jq -c '{service,status,dependencies}'
  sleep 1
done
sleep 3
echo
echo 'GET  /api/v1/problems?page=1&page_size=1'
curl --noproxy '*' -sf 'http://127.0.0.1:8080/api/v1/problems?page=1&page_size=1' | jq '.data'
sleep 4
echo 'GET  /api/v1/problems/1'
curl --noproxy '*' -sf 'http://127.0.0.1:8080/api/v1/problems/1' | jq '.data | {title,time_limit_ms,memory_limit_mb, samples, includes_hidden_cases:has("test_cases")}'
sleep 5

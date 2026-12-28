#!/bin/sh
set -eu
cd /app
img=127.0.0.1:15152/oj/problem-submission:7f7b8b7
run() {
    printf '\n\033[1;36m$'
    for arg in "$@"; do case "$arg" in *' '*|*'{'*) printf " '%s'" "$arg" ;; *) printf ' %s' "$arg" ;; esac; done
    printf '\033[0m\n'
    "$@"
}
stage() {
    printf '\n\033[1;32m--- %s ---\033[0m\n' "$*"
}
stage '01   Guest environment'
run docker version --format '{{.Client.Version}} / {{.Server.Version}}'
run docker-registry --version
run ls -lh
run sha256sum problem-submission
sleep 3
stage '02   Runtime image definition'
run cat Dockerfile.offline
sleep 6
stage '03   Build and tag'
run docker build --network=none --pull=false -f Dockerfile.offline -t "$img" .
run docker image ls
id_before=$(docker image inspect -f '{{.Id}}' "$img")
sleep 5
stage '04   Publish to the local registry'
run docker push "$img"
sleep 4
stage '05   Remove this local tag and pull from the registry'
run docker image rm "$img"
run docker pull "$img"
run docker image inspect -f '{{.RepoDigests}}' "$img"
id_after=$(docker image inspect -f '{{.Id}}' "$img")
echo "Built ID   $id_before"
echo "Pulled ID  $id_after"
test "$id_before" = "$id_after"
sleep 4
stage '06   Verify the runtime user and binary'
run docker run --rm --network=none --entrypoint id "$img"
run docker run --rm --network=none --entrypoint sha256sum "$img" /usr/local/bin/problem-submission
sleep 2
stage '07   Start a container without external dependencies'
umask 077
printf 'INTERNAL_API_TOKEN=%s\nRABBITMQ_PASSWORD=%s\nOPENGAUSS_PASSWORD=%s\nDISCOVERY_MODE=static\n' "$(cat /proc/sys/kernel/random/uuid)" "$(cat /proc/sys/kernel/random/uuid)" "$(cat /proc/sys/kernel/random/uuid)" > /run/oj.env
run docker run -d --name oj-check --network=none --env-file /run/oj.env "$img"
sleep 3
run docker ps --format '{{.Names}} {{.Status}} {{.Image}}'
run docker exec oj-check netstat -lnt
run docker inspect -f '{{.State.Running}}' oj-check
docker exec oj-check netstat -lnt | grep -q ':8081 '
echo 'The process listens on port 8081. Database, cache and MQ are not attached.'
sleep 5
stage '08   Clean up the temporary container'
run docker rm -f oj-check
run docker ps --format '{{.Names}} {{.Status}}'
echo 'Scope: image build, loopback registry, pull, non-root execution and socket.'
echo 'This isolated run does not check end-to-end business availability.'
sleep 2

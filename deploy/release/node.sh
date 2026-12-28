#!/usr/bin/env bash
# Runs inside a unique release directory on one of the group's two Ubuntu hosts.
set -euo pipefail
umask 077
here=$PWD
run=${here##*/}
[[ $run =~ ^ojr[0-9a-f]{12}$ ]] || exit 2
live=/opt/oj-microservices
role=$1
phase=$2
case "$role" in
  1) ip=192.168.11.39; anchor=oj-frontend; files=(infra app)
     apps=(gateway-auth problem-submission ai-agent frontend)
     infra=(opengauss redis rabbitmq nacos prometheus grafana) ;;
  2) ip=192.168.4.73; anchor=oj-judge-lb; files=(judge-node)
     apps=(judge-worker); infra=(judge-lb) ;;
  *) exit 2 ;;
esac
export TZ=Asia/Shanghai
printf 'ECS-%s   %s   %s   %s\n' "$role" "$(hostname)" "$ip" "$(date -R)"
hostname -I | tr ' ' '\n' | grep -Fxq "$ip" || { echo 'Unexpected host address'; exit 2; }
unset COMPOSE_FILE COMPOSE_PROJECT_NAME IMAGE_TAG IMAGE_REGISTRY
project=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$anchor")
[[ $project =~ ^[a-z0-9][a-z0-9_-]*$ ]] || exit 2
args=()
for f in "${files[@]}"; do args+=(-f "deploy/docker-compose.$f.yml"); done
# Use the existing configuration, without transmitting it, even when owned by root.
prefix=()
if ! test -r "$live/.env"; then prefix=(sudo -n); fi
compose() (
  cd "$live"
  "${prefix[@]}" docker compose -p "$project" "${args[@]}" --env-file .env "$@"
)
show() {
  docker ps --filter "label=com.docker.compose.project=$project" \
    --format 'table {{.Names}}\t{{.Image}}\t{{.Status}}'
}
# Only return service, image and container identifiers, never environment values.
snapshot() {
  local s ids
  for s in "${apps[@]}" "${infra[@]}"; do
    ids=$(compose ps -q "$s")
    [[ -n $ids ]] || { echo "Missing running $s" >&2; return 1; }
    for id in $ids; do
      docker inspect -f "$s {{.Config.Image}} {{.Image}} {{.Id}}" "$id"
    done
  done | sort
}
case "$phase" in
  receive)
    [[ $3 =~ ^[0-9a-f]{64}$ && $4 =~ ^oj-[0-9a-f]{8}\.tar$ ]]
    echo "$3  $4" | sha256sum --check
    sha256sum "$4"
    echo "+ tar -xf $4 -C src"
    mkdir src
    tar -xf "$4" --no-same-owner -C src
    find src -name Dockerfile | sort
    docker --version
    docker compose version
    if ! compose config -q 2>compose-errors.log; then
      echo "Existing configuration unavailable. Check $run/compose-errors.log on this host."
      exit 1
    fi
    snapshot > before
    printf 'Compose project: %s    release: %s\n' "$project" "$run"
    show
    ;;
  build)
    cd src
    export IMAGE_TAG="$run" IMAGE_REGISTRY='' COMPOSE_PARALLEL_LIMIT=1
    export ECS1_PRIVATE_IP=192.168.11.39 ECS2_PRIVATE_IP=192.168.4.73
    echo "+ docker compose ${args[*]} build ${apps[*]}"
    # Only output Dockerfile steps and layer status. Do not copy raw build logs to the PC.
    touch ../build.env
    if ! docker compose --progress plain -p "$run" "${args[@]}" --env-file ../build.env \
        build "${apps[@]}" > ../build.log 2>&1; then
      grep -E '^#[0-9]+ (ERROR|\[.*\] (RUN |FROM |COPY ))' ../build.log | tail -6 | cut -c1-105 || :
      echo "Build failed. Private log on server: $run/build.log"; exit 1
    fi
    grep -E '^#[0-9]+ (\[.*\] (FROM |RUN |COPY )|naming to |exporting (layers|manifest)|CACHED)' ../build.log | tail -9 | cut -c1-110 || :
    echo '+ docker image ls'
    for s in "${apps[@]}"; do
      docker image inspect --format '{{.Id}}' "$s:$run" > "../$s.id"
      docker image ls --format '{{.Repository}}:{{.Tag}}  {{.ID}}  {{.Size}}' "$s:$run"
    done
    date -R
    ;;
  apply|rollback|check)
    test -s before
    count=$(awk '$1=="judge-worker"{n++}END{print n+0}' before)
    scale=()
    if [[ $role == 2 ]]; then
      [[ $count -gt 0 ]] || exit 1
      scale=(--scale "judge-worker=$count")
    fi
    # Retain the existing project, port bindings, env file and scale. Do not run down.
    up() {
      echo "+ docker compose -p $project ${args[*]} --env-file .env"
      echo "  up -d --no-deps --no-build --pull never --force-recreate ${scale[*]} ${apps[*]}"
      compose up -d --no-deps --no-build --pull never --force-recreate "${scale[@]}" "${apps[@]}"
    }
    restore() {
      echo "Restoring prior application images on ECS-$role"
      while read -r tag ref; do docker image tag "$tag" "$ref" || return 1; done < backups
      up || return 1
      show
    }
    if [[ $phase == rollback ]]; then
      test -s backups
      test -s applied
      snapshot > current
      cmp applied current || { echo 'A different deployment is live. Rollback stopped.'; exit 1; }
      [[ $(wc -l < backups) -eq ${#apps[@]} ]]
      for s in "${apps[@]}"; do
        ref=$(awk -v s="$s" '$1==s{print $2; exit}' before)
        grep -Fxq "$s:before-$run $ref" backups
        [[ $(docker image inspect -f '{{.Id}}' "$ref") == "$(cat "$s.id")" ]]
      done
      restore
      exit
    fi
    if [[ $phase == apply ]]; then
      test ! -f backups
      snapshot > current
      cmp before current || { echo 'Deployment changed during build'; exit 1; }
      compose config --images > image-refs
      for s in "${apps[@]}"; do
        read -r ref old < <(awk -v s="$s" '$1==s{print $2,$3}' before | sort -u)
        [[ $(awk -v s="$s" '$1==s{print $2,$3}' before | sort -u | wc -l) == 1 ]]
        grep -Fxq "$ref" image-refs
        [[ $ref != *@* && $ref != sha256:* && ${ref##*/} == "$s":* ]]
        [[ $(docker image inspect -f '{{.Id}}' "$ref") == "$old" ]]
        [[ $(docker image inspect -f '{{.Id}}' "$s:$run") == "$(cat "$s.id")" ]]
        docker image tag "$old" "$s:before-$run"
        echo "$s:before-$run $ref" >> backups
      done
      trap 'rc=$?; trap - EXIT; if (( rc )); then restore || echo "Rollback incomplete"; fi; exit "$rc"' EXIT
      for s in "${apps[@]}"; do
        ref=$(awk -v s="$s" '$1==s{print $2; exit}' before)
        docker image tag "$s:$run" "$ref"
      done
      up
    fi
    if [[ $phase == apply ]]; then
      snapshot > applied
    fi
    snapshot > after
    cmp applied after || { echo "Deployment changed since restart"; exit 1; }
    for s in "${apps[@]}"; do
      awk -v s="$s" -v img="$(cat "$s.id")" 'NR==FNR{if($1==s){n++; old[$4]=1};next}
        $1==s{if($3!=img || ($4 in old))exit 1;m++} END{if(!n||m!=n)exit 1}' before after
    done
    for s in "${infra[@]}"; do
      diff -q <(grep "^$s " before) <(grep "^$s " after)
    done
    echo '+ docker ps   |   running application image IDs'
    show
    awk 'NR==FNR{old[$4]=1;next} !($4 in old) {print $1,substr($3,8,12),substr($4,1,12)}' before after
    python3 - "$role" "$phase" <<'PY'
import json, sys, time, urllib.request
get = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
urls = (["127.0.0.1:8080/health", "127.0.0.1:8081/health", "127.0.0.1:8082/health",
         "127.0.0.1:80/api/v1/problems?page=1&page_size=1"] if sys.argv[1]=="1"
        else ["127.0.0.1:8083/health"])
if len(sys.argv)>2 and sys.argv[2]=="check" and sys.argv[1]=="1":
    urls.append("192.168.4.73:8083/health")
deadline=time.monotonic()+120
for url in urls:
    while True:
        try:
            with get("http://"+url,timeout=4) as resp:
                data=json.load(resp)
                if url.endswith("/health") and data.get("status")=="ok":
                    print("GET",url,resp.status,data["service"],data["status"],flush=True); break
                if "/problems" in url and data["data"]["total"]>0 and data["data"]["items"]:
                    print("GET",url,resp.status,"total =",data["data"]["total"],flush=True); break
        except (OSError,ValueError,KeyError):
            pass
        if time.monotonic() > deadline:
            raise SystemExit("Readiness failed: "+url)
        time.sleep(2)
PY
    trap - EXIT
    date -R
    ;;
  *) exit 2 ;;
esac

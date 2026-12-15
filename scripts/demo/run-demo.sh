#!/usr/bin/env bash
# Автоматический прогон стенда для отчёта (GitHub Codespaces или любой Linux с Docker).
#
#   bash scripts/demo/run-demo.sh                 — все этапы по порядку
#   bash scripts/demo/run-demo.sh k8s terminal    — только указанные этапы
#
# Этапы: up glpi monitor setupshots scenario network swarm actions ghcr k8s terminal publish
# Результаты: report/shots/*.png (снимки), report/out/*.txt (выводы команд), report/timings.txt.
# Пароли и токены сохраняются только в .env и .demo/ (оба каталога не попадают в Git).

set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
ROOT=$PWD
R=report
mkdir -p "$R/out" "$R/shots" .demo
STAGES="${*:-up glpi monitor setupshots scenario network swarm actions ghcr k8s terminal publish}"
PW_IMAGE=${PW_IMAGE:-mcr.microsoft.com/playwright/python:v1.63.0-noble}
OWNER=$(printf '%s' "${GITHUB_REPOSITORY_OWNER:-${GITHUB_USER:-}}" | tr '[:upper:]' '[:lower:]')
REPO=${GITHUB_REPOSITORY:-}

say()  { printf '\n\033[1;36m=== %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
note() { echo "$*" | tee -a "$R/timings.txt"; }
# rec <файл> <команда> [<как показать команду>] — выполнить, показать и сохранить вывод
rec() {
  local f=$1 cmd=$2 shown=${3:-$2}
  { printf '$ %s\n' "$shown"; bash -c "$cmd" 2>&1; } | tee -a "$R/out/$f.txt"
}
envget() { grep -E "^$1=" .env | tail -1 | cut -d= -f2-; }
envset() { if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else echo "$1=$2" >> .env; fi; }
wait_for() { local t=$1; shift; for ((i = 0; i < t; i += 5)); do bash -c "$*" >/dev/null 2>&1 && return 0; sleep 5; done; return 1; }
sql() {  # запрос к базе GLPI, результат без заголовков
  docker compose exec -T -e MYSQL_PWD="$(envget GLPI_DB_PASSWORD)" db \
    mariadb -N -u "$(envget GLPI_DB_USER)" "$(envget GLPI_DB_NAME)" -e "$1" | tr -d '\r'
}
jget() { sed -n "s/.*\"$1\": \"\{0,1\}\([^\",}]*\)\"\{0,1\}.*/\1/p" .demo/glpi.json; }

load_ids() {
  if [ -f .demo/glpi.json ]; then
    export RULE_ID SLM_ID CLIENT_ID
    RULE_ID=$(jget rule); SLM_ID=$(jget slm); CLIENT_ID=$(jget api_client)
  fi
  if [ -f .demo/ticket_id ]; then TICKET_ID=$(cat .demo/ticket_id); export TICKET_ID; fi
  return 0
}

pw() {  # снимки экрана: Playwright в контейнере, сеть хоста, чтобы видеть localhost:порт
  docker image inspect demo-shots >/dev/null 2>&1 || printf "FROM %s\nRUN pip install -q --no-cache-dir --break-system-packages playwright==1.63.0\n" "$PW_IMAGE" | docker build -q -t demo-shots - >/dev/null
  docker run --rm --network host --ipc=host --user "$(id -u):$(id -g)" -e HOME=/tmp \
    -v "$ROOT:/work" -w /work \
    -e SHOTS="$R/shots" -e OUTS="$R/out" \
    -e GLPI_ADMIN_PASSWORD="$(cat .demo/glpi-admin-password 2>/dev/null || echo glpi)" \
    -e GRAFANA_ADMIN_PASSWORD="$(envget GRAFANA_ADMIN_PASSWORD)" \
    -e RULE_ID -e SLM_ID -e CLIENT_ID -e TICKET_ID -e GH_RUN_URL -e GH_PKG_URL \
    -e TERM_TITLE="codespace ${CODESPACE_NAME:-$(hostname)}" \
    demo-shots python scripts/demo/shots.py "$@"
}

ghcr_public() {  # пакет доступен без входа в реестр?
  local tok
  tok=$(curl -fsS "https://ghcr.io/token?scope=repository:$OWNER/noc-bridge:pull" | sed -n 's/.*"token":"\([^"]*\)".*/\1/p')
  [ -n "$tok" ] && curl -fsS -o /dev/null -H "Authorization: Bearer $tok" \
    -H "Accept: application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json" \
    "https://ghcr.io/v2/$OWNER/noc-bridge/manifests/latest"
}

stage_up() {
  say "1. Запуск стенда в Docker Compose"
  [ -f .env ] || cp .env.example .env
  : > "$R/out/fig02.txt"
  local t0; t0=$(date +%s)
  rec compose-config "docker compose config --quiet && echo 'Конфигурация docker-compose.yaml корректна'"
  docker compose up -d --build || return 1
  echo "Ожидание установки GLPI (до 10 минут)…"
  wait_for 600 "curl -fsS -o /dev/null http://localhost:8180/" || { docker compose logs --tail 40 glpi; return 1; }
  note "UP_SECONDS=$(( $(date +%s) - t0 ))"
  rec fig02 "docker compose ps --format 'table {{.Name}}\t{{.Image}}\t{{.Status}}'"
}

stage_glpi() {
  say "2. Настройка GLPI: консоль и REST API"
  : > "$R/out/glpi-console.txt"
  for kv in "language ru_RU" "url_base http://localhost:8180" "enable_api 1" \
            "enable_api_login_external_token 1" "enable_api_login_credentials 1" "is_demo_dashboards 0"; do
    rec glpi-console "docker compose exec -T glpi php bin/console config:set $kv"
  done
  [ -s .demo/glpi-admin-password ] || { head -c 18 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 16; echo "!7"; } > .demo/glpi-admin-password
  docker run --rm --network container:ts-glpi -v "$ROOT/scripts/demo:/demo:ro" \
    -e NEW_ADMIN_PASSWORD="$(cat .demo/glpi-admin-password)" \
    python:3.12-slim python /demo/glpi_bootstrap.py > .demo/glpi.json.tmp || { cat .demo/glpi.json.tmp; return 1; }
  mv .demo/glpi.json.tmp .demo/glpi.json
  # вход в API по паролю нужен только для первоначальной настройки
  rec glpi-console "docker compose exec -T glpi php bin/console config:set enable_api_login_credentials 0"
  envset GLPI_APP_TOKEN "$(jget GLPI_APP_TOKEN)"
  envset GLPI_USER_TOKEN "$(jget GLPI_USER_TOKEN)"
  docker compose up -d noc-bridge
  wait_for 120 "curl -fsS http://localhost:8182/metrics | grep -q '^noc_bridge_glpi_up 1'" \
    && echo "NOC Bridge подключён к GLPI" || warn "NOC Bridge пока не видит GLPI — проверьте: docker compose logs noc-bridge"
  load_ids
  echo "Пароль администратора glpi сохранён в .demo/glpi-admin-password"
}

stage_monitor() {
  say "3. Проверка целей мониторинга"
  wait_for 180 "[ \$(curl -fsS http://localhost:9090/api/v1/targets | grep -o '\"health\":\"up\"' | wc -l) -ge 7 ]" \
    && echo "Все 7 целей Prometheus в состоянии up" || warn "Не все цели Prometheus в состоянии up"
}

stage_setupshots() {
  say "4. Снимки настройки"
  load_ids
  sleep 20  # панель Grafana успевает набрать данные
  pw setup
}

stage_scenario() {
  say "5. Сценарий: авария узла БС-01 → заявка → восстановление → решение"
  load_ids
  local ts t base i
  base=$(sql "SELECT COALESCE(MAX(id), 0) FROM glpi_tickets")
  note "INCIDENT_STOP=$(date +%T)"; ts=$(date +%s)
  docker compose stop node-bs-01
  wait_for 300 "curl -fsS http://localhost:9090/api/v1/alerts | grep -q '\"state\":\"firing\"'" \
    && note "FIRING_AFTER_S=$(( $(date +%s) - ts ))"
  for ((i = 0; i < 300; i += 5)); do
    TICKET_ID=$(sql "SELECT MIN(id) FROM glpi_tickets WHERE id > $base")
    [ -n "$TICKET_ID" ] && [ "$TICKET_ID" != NULL ] && break
    TICKET_ID=; sleep 5
  done
  if [ -z "$TICKET_ID" ]; then warn "Заявка не появилась за 5 минут: docker compose logs noc-bridge"; return 1; fi
  t=$(date +%s); note "TICKET_AT=$(date +%T)"; note "TICKET_AFTER_S=$(( t - ts ))"
  echo "$TICKET_ID" > .demo/ticket_id; export TICKET_ID; note "TICKET_ID=$TICKET_ID"
  sleep 20
  pw incident
  note "INCIDENT_START=$(date +%T)"; ts=$(date +%s)
  docker compose start node-bs-01
  for ((i = 0; i < 300; i += 5)); do
    [ "$(sql "SELECT status FROM glpi_tickets WHERE id = $TICKET_ID")" -ge 5 ] 2>/dev/null && break; sleep 5
  done
  if [ "$i" -lt 300 ]; then
    note "SOLVED_AT=$(date +%T)"; note "SOLVE_AFTER_S=$(( $(date +%s) - ts ))"
  else
    warn "Решение не появилось за 5 минут"
  fi
  sleep 25
  pw restored
  : > "$R/out/fig22.txt"
  rec fig22 "docker compose exec -T -e MYSQL_PWD='$(envget GLPI_DB_PASSWORD)' db mariadb -t -u $(envget GLPI_DB_USER) $(envget GLPI_DB_NAME) -e \"SELECT id, LEFT(name, 55) AS name, status, priority, itilcategories_id, date, solvedate FROM glpi_tickets ORDER BY id DESC LIMIT 5\"" \
    "docker compose exec db mariadb -t -u glpi glpi -e \"SELECT id, LEFT(name,55) AS name, status, priority, itilcategories_id, date, solvedate FROM glpi_tickets ORDER BY id DESC LIMIT 5\""
}

stage_network() {
  say "6. Сетевая изоляция"
  : > "$R/out/fig33.txt"
  rec fig33 "docker network ls --filter name=telecom-support"
  rec fig33 "docker network inspect telecom-support_db_net --format '{{.Internal}}'"
  rec fig33 "docker compose exec -T noc-bridge python -c \"import socket; print(socket.gethostbyname('glpi'))\""
  rec fig33 "docker compose exec -T noc-bridge python -c \"import socket; socket.gethostbyname('db')\" 2>&1 | tail -1"
}

stage_swarm() {
  say "7. Docker Swarm"
  docker build -q -t noc-bridge:1.0.0 --build-arg APP_VERSION=1.0.0 ./noc-bridge
  docker build -q -t noc-bridge:1.1.0 --build-arg APP_VERSION=1.1.0 ./noc-bridge
  docker info --format '{{.Swarm.LocalNodeState}}' | grep -qx active || docker swarm init >/dev/null 2>&1 \
    || docker swarm init --advertise-addr 127.0.0.1 >/dev/null
  : > "$R/out/fig23.txt"; : > "$R/out/fig24.txt"; : > "$R/out/fig25.txt"; : > "$R/out/swarm-rollback.txt"
  rec fig23 "docker stack deploy --resolve-image never -c docker-stack.yml noc"
  wait_for 240 "docker service ls --filter name=noc_noc-bridge --format '{{.Replicas}}' | grep -q '^3/3'"
  rec fig23 "docker service scale --detach noc_noc-bridge=5"
  wait_for 180 "docker service ls --filter name=noc_noc-bridge --format '{{.Replicas}}' | grep -q '^5/5'"
  rec fig23 "docker service ls"
  local victim; victim=$(docker ps -q --filter name=noc_noc-bridge | head -1)
  rec fig23 "docker rm -f $victim" "docker rm -f \$(docker ps -q --filter name=noc_noc-bridge | head -1)"
  sleep 30
  rec fig23 "docker service ps noc_noc-bridge --format 'table {{.Name}}\t{{.Image}}\t{{.CurrentState}}\t{{.Error}}'"
  if curl -fsS -m 5 -o /dev/null http://localhost:8190/health; then
    note "SWARM_INGRESS=yes"; pw swarm
  else
    note "SWARM_INGRESS=no"
    rec fig24 "docker exec \$(docker ps -q --filter name=noc_noc-bridge | head -1) python -c \"import socket,json,urllib.request as u; ips=sorted({a[4][0] for a in socket.getaddrinfo('tasks.noc-bridge',8000)}); [print(ip, json.load(u.urlopen(f'http://{ip}:8000/health'))['instance']) for ip in ips]\""
  fi
  rec fig25 "docker service update --detach=false --image noc-bridge:1.1.0 noc_noc-bridge | tail -3"
  rec fig25 "docker service ps noc_noc-bridge --filter desired-state=running --format 'table {{.Name}}\t{{.Image}}\t{{.CurrentState}}'"
  rec fig25 "docker exec \$(docker ps -q --filter name=noc_noc-bridge | head -1) python -c \"import json,urllib.request as u; print(json.load(u.urlopen('http://127.0.0.1:8000/health')))\""
  rec swarm-rollback "docker service rollback --detach=false noc_noc-bridge | tail -3"
  rec swarm-rollback "docker service ps noc_noc-bridge --filter desired-state=running --format 'table {{.Name}}\t{{.Image}}\t{{.CurrentState}}'"
  docker stack rm noc >/dev/null; sleep 15; docker swarm leave --force >/dev/null 2>&1
  docker compose down >/dev/null 2>&1; docker compose up -d >/dev/null 2>&1  # после выхода из Swarm сети стенда пересоздаются: их DNS перестаёт отвечать
  echo "Стек удалён, Swarm выключен"
}

stage_actions() {
  say "8. GitHub Actions"
  if ! command -v gh >/dev/null || [ -z "$REPO" ]; then warn "gh или GITHUB_REPOSITORY недоступны — этап пропущен"; return 0; fi
  local run_id
  run_id=$(gh run list --repo "$REPO" --workflow noc-bridge-ci-cd.yml --limit 1 --json databaseId -q '.[0].databaseId' 2>/dev/null)
  [ -n "$run_id" ] || { warn "Запусков workflow не найдено"; return 0; }
  : > "$R/out/fig27.txt"
  rec fig27 "gh run list --repo $REPO --workflow noc-bridge-ci-cd.yml --limit 3"
  rec fig27 "gh run view $run_id --repo $REPO --log | grep -E 'collected|PASSED|passed|failed' | sed -E 's/^([^\t]*\t){2}[^ ]+ //' | tail -12" \
    "gh run view $run_id --log | grep -E 'collected|passed|failed' | tail -12"
  export GH_RUN_URL="https://github.com/$REPO/actions/runs/$run_id"
  export GH_PKG_URL="https://github.com/users/$OWNER/packages/container/package/noc-bridge"
  pw github
}

stage_ghcr() {
  say "9. Проверка доставки образа из GHCR"
  if ! ghcr_public; then
    warn "Пакет ghcr.io/$OWNER/noc-bridge не публичный. На GitHub: Packages → noc-bridge → Package settings → Change visibility → Public,"
    warn "затем выполните: bash scripts/demo/run-demo.sh ghcr k8s terminal publish"
    return 1
  fi
  : > "$R/out/ghcr.txt"
  rec ghcr "docker pull -q ghcr.io/$OWNER/noc-bridge:latest"
  docker rm -f noc-ghcr >/dev/null 2>&1
  rec ghcr "docker run -d --name noc-ghcr -p 8183:8000 ghcr.io/$OWNER/noc-bridge:latest >/dev/null && sleep 5 && curl -s http://localhost:8183/health"
  docker rm -f noc-ghcr >/dev/null
}

stage_k8s() {
  say "10. Kubernetes (kind)"
  ghcr_public || { warn "Сначала сделайте пакет публичным (этап ghcr)"; return 1; }
  kind get clusters 2>/dev/null | grep -qx telecom || kind create cluster --config kind/kind-config.yaml --wait 120s
  sed "s/GITHUB_LOGIN/$OWNER/" kubernetes/20-deployment.yaml > .demo/20-deployment.yaml
  : > "$R/out/fig29.txt"; : > "$R/out/fig31.txt"; : > "$R/out/fig32.txt"
  rec fig29 "kubectl apply -f kubernetes/00-namespace.yaml -f kubernetes/10-configmap.yaml -f .demo/20-deployment.yaml -f kubernetes/30-service.yaml" \
    "kubectl apply -f kubernetes/"
  kubectl -n telecom-support rollout status deployment/noc-bridge --timeout=240s
  rec fig29 "kubectl get nodes"
  rec fig29 "kubectl -n telecom-support get deployments,pods,services -o wide"
  wait_for 60 "curl -fsS -o /dev/null http://localhost:30182/health" && pw k8s
  rec fig31 "kubectl -n telecom-support scale deployment/noc-bridge --replicas=5"
  kubectl -n telecom-support rollout status deployment/noc-bridge --timeout=180s >/dev/null
  local victim; victim=$(kubectl -n telecom-support get pods -o name | head -1)
  rec fig31 "kubectl -n telecom-support delete $victim" "kubectl -n telecom-support delete \$(kubectl -n telecom-support get pods -o name | head -1)"
  sleep 20
  rec fig31 "kubectl -n telecom-support get pods -o wide"
  rec fig32 "kubectl -n telecom-support set env deployment/noc-bridge APP_VERSION=k8s-v2"
  rec fig32 "kubectl -n telecom-support rollout status deployment/noc-bridge --timeout=180s"
  rec fig32 "kubectl -n telecom-support rollout history deployment/noc-bridge"
  rec fig32 "kubectl -n telecom-support rollout undo deployment/noc-bridge"
  rec fig32 "kubectl -n telecom-support rollout status deployment/noc-bridge --timeout=180s"
}

stage_terminal() {
  say "11. Снимки выводов команд"
  pw terminal
}

stage_publish() {
  say "12. Отправка отчёта в репозиторий"
  git add "$R"
  git commit -q -m "Отчёт о прогоне стенда $(date +%F)" && git push -q && echo "Отчёт отправлен: $R/" \
    || warn "Нечего отправлять или push не удался"
}

load_ids
for s in $STAGES; do
  if ! "stage_$s"; then
    warn "Этап «$s» завершился с ошибкой. После исправления: bash scripts/demo/run-demo.sh $s …"
  fi
done
say "Готово. Сводка времени:"; cat "$R/timings.txt" 2>/dev/null

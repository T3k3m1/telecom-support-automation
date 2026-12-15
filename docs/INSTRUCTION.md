# Инструкция: стенд в GitHub Codespaces и скриншоты для курсовой

Тема: «Настройка и администрирование системы автоматизации процессов техподдержки в сфере телекоммуникаций».

Docker Desktop на ноутбуке не нужен: стенд работает в **GitHub Codespaces**. Это облачная Linux-машина (2 ядра, 8 ГБ ОЗУ) с Docker, kubectl и kind, к которой вы подключаетесь из **VS Code** или из браузера. Все команды ниже выполняются в терминале codespace (**bash**).

Скриншоты помечены **📸 Рис. N** и сохраняются как `fig01.png` … `fig33.png`. Нумерация совпадает с местами под рисунки в черновике курсовой. Время: 2–2,5 часа.

> Бесплатный лимит Codespaces — 60 часов работы в месяц на 2-ядерной машине. Неактивный codespace останавливается сам через 30 минут. Когда закончите, удалите его (раздел 11).

---

## Быстрый путь: автоматический прогон

После создания codespace (раздел 1) в терминале достаточно одной команды:

```bash
bash scripts/demo/run-demo.sh
```

Сценарий за 25–40 минут сам:
- поднимет стенд;
- настроит GLPI через REST API: категория, группа, SLA, бизнес-правило, служебный пользователь, клиент API;
- сменит пароль администратора и отключит учётные записи по умолчанию;
- отыграет аварию БС-01;
- пройдёт Swarm и Kubernetes;
- сохранит скриншоты в `report/shots/` и выводы команд в `report/out/`;
- отправит всё в репозиторий.

Пароль нового администратора GLPI будет в файле `.demo/glpi-admin-password`.

Если сценарий попросит сделать пакет `noc-bridge` публичным, сделайте это (раздел 8) и выполните `bash scripts/demo/run-demo.sh ghcr k8s terminal publish`.

Вручную после прогона останется сделать только рисунки 1 и 3: VS Code и панель Containers.

Ниже — те же шаги вручную, если хотите пройти их сами.

---

## 0. Что нужно

- Аккаунт GitHub.
- Браузер Chrome или Edge.
- **Рекомендуется:** Visual Studio Code на ноутбуке с расширением **GitHub Codespaces** (Extensions → поиск «GitHub Codespaces» → Install). VS Code работает без WSL. При подключении из VS Code все порты стенда открываются на ноутбуке как `http://localhost:ПОРТ`, и адреса из инструкции работают без изменений.

---

## 1. Репозиторий и codespace

### 1.1. Загрузка проекта на GitHub

1. Распакуйте архив `telecom-support-automation.zip` на ноутбуке.
2. На github.com: **+ → New repository**. Имя: `telecom-support-automation`, видимость **Public**, без README → **Create repository**.
3. На странице пустого репозитория нажмите ссылку **uploading an existing file**.
4. Откройте распакованную папку `telecom-support-automation` и перетащите в окно браузера **всё её содержимое**: папки `.devcontainer`, `.github`, `docs`, `kind`, `kubernetes`, `monitoring`, `noc-bridge`, `telecom-nodes` и файлы `.env.example`, `.gitattributes`, `.gitignore`, `docker-compose.yaml`, `docker-stack.yml`, `README.md`. Перетаскивать нужно содержимое папки, а не саму папку.
5. Внизу: «Commit directly to the main branch» → **Commit changes**.

Сразу после загрузки на вкладке **Actions** запустится CI/CD (раздел 8); результаты понадобятся позже.

### 1.2. Создание codespace

На странице репозитория: **Code → вкладка Codespaces → Create codespace on main**. Первая сборка среды займёт 3–5 минут.

Подключите codespace к VS Code на ноутбуке: в браузерной версии откройте меню **≡ (слева вверху) → Open in VS Code Desktop**. Если VS Code с расширением установлен, codespace откроется в нём. Слева внизу будет надпись «Codespaces».

Откройте терминал (**Terminal → New Terminal**) и проверьте инструменты:

```bash
docker version --format '{{.Server.Version}}'
docker compose version
kind version
kubectl version --client
```

📸 **Рис. 1.** VS Code, подключённый к codespace: дерево проекта, открыт `docker-compose.yaml`, слева внизу «Codespaces».

### 1.3. Если работаете только в браузере

Порты откроются по адресам вида `https://<имя-codespace>-8180.app.github.dev` (вкладка **Ports** внизу). Чтобы GLPI и Grafana корректно перенаправляли после входа, выполните в терминале **до** запуска стенда:

```bash
echo "GRAFANA_ROOT_URL=https://${CODESPACE_NAME}-3000.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}/" >> .env
echo "GLPI будет доступна по: https://${CODESPACE_NAME}-8180.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN}"
```

В разделе 3.1 для `url_base` используйте этот адрес вместо `http://localhost:8180`. Дальше в инструкции везде, где написано `http://localhost:ПОРТ`, открывайте соответствующий адрес из вкладки **Ports**.

---

## 2. Запуск Docker Compose

Файл `.env` уже создан из шаблона при сборке codespace. Если хотите сменить пароли, выполните `code .env`.

```bash
docker compose config --quiet
docker compose up -d --build
docker compose logs -f glpi
```

Дождитесь строки `GLPI installation completed successfully!` и нажмите Ctrl+C. Затем:

```bash
docker compose ps
```

У всех 10 сервисов должен быть статус `Up`, у `ts-mariadb` — `Up (healthy)`.

📸 **Рис. 2.** Вывод `docker compose ps`.
📸 **Рис. 3.** Панель **Containers** в VS Code (значок кита на левой панели): группа `telecom-support`, все контейнеры зелёные. Можно добавить вкладку **Ports** со списком проброшенных портов.

---

## 3. Настройка GLPI

### 3.1. Консоль GLPI

```bash
docker compose exec glpi php bin/console config:set language ru_RU
docker compose exec glpi php bin/console config:set url_base http://localhost:8180
docker compose exec glpi php bin/console config:set enable_api 1
docker compose exec glpi php bin/console config:set enable_api_login_external_token 1
```

Откройте http://localhost:8180 и войдите как `glpi` / `glpi`. Сразу смените пароль: значок профиля → **Мои настройки** → **Сменить пароль**.

📸 **Рис. 4.** Главная страница GLPI на русском.

**Настройки → Общие → вкладка API**: в блоке «Устаревший API» включены «Включить устаревший REST API» и «Включить вход с внешним идентификатором». Стенд использует REST API v1 (`apirest.php`), который в GLPI 11 называется «устаревшим»; новый API v2 («Включить API» вверху) не нужен.
📸 **Рис. 5.** Вкладка API.

### 3.2. Справочники

1. **Настройки → Выпадающие списки → Категории ITIL → Добавить**: `Авария на сети связи` (видимость для инцидентов — да, для запросов — нет).
2. **Администрирование → Группы → Добавить**: `Эксплуатация сети (NOC)`.

### 3.3. SLA

1. **Настройки → Уровни обслуживания → Добавить**: `SLM сети доступа`, календарь `По умолчанию`.
2. Откройте его → вкладка **SLA** → **Добавить**:
   * `SLA: устранение аварии — 4 часа`, тип «Время до решения», 4 часа;
   * `SLA: реакция на аварию — 15 минут`, тип «Время реакции», 15 минут.

📸 **Рис. 6.** Список SLA.

### 3.4. Бизнес-правило

**Администрирование → Правила → Бизнес-правила для заявок → Добавить**: имя `Аварии сети из мониторинга → NOC`, логический оператор **И**, использовать правила для **Добавить**, активно **Да**.

* Вкладка **Критерии**: `Заголовок` — `содержит` — `[МОНИТОРИНГ]`.
* Вкладка **Действия** (по одному): `Категория` → назначить `Авария на сети связи`; `Группа специалистов` → назначить `Эксплуатация сети (NOC)`; `SLA Время до решения` → назначить `SLA: устранение аварии — 4 часа`; `SLA Время реакции` → назначить `SLA: реакция на аварию — 15 минут`.

📸 **Рис. 7.** Правило, вкладка «Критерии».
📸 **Рис. 8.** Правило, вкладка «Действия».

### 3.5. Служебный пользователь и токены

1. **Администрирование → Пользователи → Добавить**: логин `svc-noc-bridge`, фамилия `Служебная учётная запись мониторинга`. Профиль **Специалист**, корневая организация, рекурсивно. **Добавить**.
2. Откройте `svc-noc-bridge` → блок **Пароли и ключи доступа** → у поля **Токен API** нажмите кнопку генерации → **Сохранить**. Скопируйте токен (кнопка «глаз»): это `GLPI_USER_TOKEN`.
3. **Настройки → Общие → API → Добавить клиент API**: имя `NOC Bridge (сеть Docker)`, активно **Да**, IPv4 диапазон от `172.28.2.0` до `172.28.2.255`, отметьте генерацию токена приложения → **Добавить**. Откройте клиента и скопируйте токен: это `GLPI_APP_TOKEN`.

📸 **Рис. 9.** Карточка клиента API (токен скрыт или замазан).

Впишите токены в `.env` (`code .env`) и пересоздайте шлюз:

```bash
docker compose up -d noc-bridge
```

Откройте http://localhost:8182. В карточке «Связь с GLPI» должно быть **доступна** (обновится в течение 30 секунд).
📸 **Рис. 10.** Страница NOC Bridge.

> Если «нет связи», выполните `docker compose logs noc-bridge`. `ERROR_NOT_ALLOWED_IP` — неверный диапазон у клиента API; `ERROR_WRONG_APP_TOKEN_PARAMETER` или `ERROR_GLPI_LOGIN_USER_TOKEN` — токен скопирован неточно.

---

## 4. Мониторинг

1. http://localhost:9090 → **Status → Target health**: все цели **UP**.
   📸 **Рис. 11.**
2. http://localhost:9090 → **Alerts**: четыре правила в состоянии **Inactive**.
   📸 **Рис. 12.**
3. http://localhost:3000 → логин `admin`, пароль из `.env`. Откроется панель **«NOC: мониторинг сети и автоматизация техподдержки»**.
   📸 **Рис. 13.** Оба узла «В РАБОТЕ».

---

## 5. Главный сценарий: авария → заявка → решение

```bash
date +%T
docker compose stop node-bs-01
```

Через 60–90 секунд сделайте скриншоты:

* 📸 **Рис. 14.** Prometheus → Alerts: `TelecomNodeDown` — **Firing**.
* 📸 **Рис. 15.** Alertmanager (http://localhost:9093): авария `TelecomNodeDown`, node=bs-01.
* 📸 **Рис. 16.** Grafana: БС-01 «АВАРИЯ», «Активные аварии» = 1, «Заявок открыто автоматически» = 1.
* 📸 **Рис. 17.** GLPI → **Поддержка → Заявки**: заявка `[МОНИТОРИНГ] КРИТИЧНО: Узел bs-01 недоступен [fp-…]`.
* 📸 **Рис. 18.** Карточка заявки: описание с таблицей меток, категория, группа NOC, сроки SLA.
* 📸 **Рис. 19.** NOC Bridge: событие «Создана заявка №…».

```bash
docker compose start node-bs-01
date +%T
```

Через 30–60 секунд:

* 📸 **Рис. 20.** Заявка в статусе **Решена**, с текстом решения и длительностью аварии.
* 📸 **Рис. 21.** Grafana: на графике доступности виден красный участок аварии.

Запишите три времени: остановка узла, появление заявки, решение.

**phpMyAdmin:** http://localhost:8181. Логин `glpi`, пароль — `GLPI_DB_PASSWORD` из `.env`. База `glpi` → вкладка **SQL**:

```sql
SELECT id, name, status, priority, itilcategories_id, date, solvedate
FROM glpi_tickets ORDER BY id DESC LIMIT 5;
```

📸 **Рис. 22.** Заявка со статусом 5 и датами создания и решения.

---

## 6. Docker Swarm

```bash
docker build -t noc-bridge:1.0.0 --build-arg APP_VERSION=1.0.0 ./noc-bridge
docker build -t noc-bridge:1.1.0 --build-arg APP_VERSION=1.1.0 ./noc-bridge
docker swarm init
docker stack deploy --resolve-image never -c docker-stack.yml noc
docker service ls
```

Ожидается `noc_noc-bridge 3/3` и `noc_node-bs-03 2/2`.

```bash
docker service scale noc_noc-bridge=5
docker rm -f $(docker ps -q --filter name=noc_noc-bridge | head -1)
sleep 15
docker service ps noc_noc-bridge
```

📸 **Рис. 23.** Пять задач Running и одна Failed, вместо которой создана новая.

**Балансировка:** откройте http://localhost:8190 и обновите страницу несколько раз (Ctrl+F5): меняется «Экземпляр (hostname)».
📸 **Рис. 24.** Два снимка с разными hostname.

> Если http://localhost:8190 не открывается (в облачной машине может быть недоступна балансировка ingress), покажите распределение по репликам командой ниже и сделайте скриншот её вывода:
>
> ```bash
> docker exec $(docker ps -q --filter name=noc_noc-bridge | head -1) python -c "import socket,json,urllib.request as u; ips=sorted({a[4][0] for a in socket.getaddrinfo('tasks.noc-bridge',8000)}); [print(ip, json.load(u.urlopen(f'http://{ip}:8000/health'))['instance']) for ip in ips]"
> ```

```bash
docker service update --image noc-bridge:1.1.0 noc_noc-bridge
docker service ps noc_noc-bridge --filter desired-state=running
```

📸 **Рис. 25.** Все задачи на `noc-bridge:1.1.0`; на странице (или в выводе `/health`) версия 1.1.0.

```bash
docker service rollback noc_noc-bridge
docker stack rm noc
docker swarm leave --force
```

---

## 7. Сетевая изоляция

```bash
docker network ls --filter name=telecom-support
docker network inspect telecom-support_db_net --format '{{.Internal}}'
docker compose exec noc-bridge python -c "import socket; print(socket.gethostbyname('glpi'))"
docker compose exec noc-bridge python -c "import socket; socket.gethostbyname('db')"
```

Ожидается: четыре сети, у `db_net` — `true`. Имя `glpi` разрешается в адрес 172.28.2.x, а имя `db` даёт ошибку `gaierror`.
📸 **Рис. 33.** Вывод этих команд.

---

## 8. GitHub Actions и GHCR

Workflow **noc-bridge CI/CD** запустился, когда вы загрузили файлы (раздел 1.1). Откройте вкладку **Actions** репозитория.

📸 **Рис. 26.** Успешный запуск: две зелёные задачи «Автотесты» и «Сборка и публикация образа».
📸 **Рис. 27.** Задача «Автотесты», раскрыт шаг «Запуск pytest» с `10 passed`.

Профиль GitHub → **Packages** → `noc-bridge` → **Package settings** → **Change visibility → Public**.
📸 **Рис. 28.** Пакет `noc-bridge` с тегами `latest` и `sha-…`.

Проверка доставки:

```bash
OWNER=$(echo "$GITHUB_USER" | tr '[:upper:]' '[:lower:]')
docker pull ghcr.io/$OWNER/noc-bridge:latest
docker run -d --name noc-ghcr -p 8183:8000 ghcr.io/$OWNER/noc-bridge:latest
```

На http://localhost:8183 должна быть версия образа `main-buildN`. После проверки: `docker rm -f noc-ghcr`.

---

## 9. Kubernetes (kind)

```bash
kind create cluster --config kind/kind-config.yaml
kubectl get nodes
OWNER=$(echo "$GITHUB_USER" | tr '[:upper:]' '[:lower:]')
sed -i "s/GITHUB_LOGIN/$OWNER/" kubernetes/20-deployment.yaml
kubectl apply -f kubernetes/
kubectl -n telecom-support rollout status deployment/noc-bridge
kubectl -n telecom-support get deployments,pods,services -o wide
```

📸 **Рис. 29.** Deployment 3/3, три Pod Running, Service NodePort 80:30182. В кадре видно и `kubectl get nodes` с узлом `telecom-control-plane`.

Откройте http://localhost:30182: NOC Bridge из GHCR, версия `k8s-ghcr`.
📸 **Рис. 30.**

```bash
kubectl -n telecom-support scale deployment/noc-bridge --replicas=5
kubectl -n telecom-support delete $(kubectl -n telecom-support get pods -o name | head -1)
kubectl -n telecom-support get pods
```

📸 **Рис. 31.** Пять Pod Running, один с малым AGE.

```bash
kubectl -n telecom-support set env deployment/noc-bridge APP_VERSION=k8s-v2
kubectl -n telecom-support rollout status deployment/noc-bridge
kubectl -n telecom-support rollout history deployment/noc-bridge
kubectl -n telecom-support rollout undo deployment/noc-bridge
```

📸 **Рис. 32.** История ревизий и успешный `rollout undo`.

Если Pod в состоянии `ImagePullBackOff`, значит пакет в GHCR ещё не публичный (раздел 8).

---

## 10. Скриншот проекта

Отдельный снимок не нужен: рисунок 1 уже показывает проект в VS Code.

---

## 11. Завершение и экономия лимита

```bash
kind delete cluster --name telecom
docker compose down
```

На github.com → **Codespaces** → у вашего codespace **⋯ → Stop codespace**. Когда курсовая сдана — **Delete**, иначе хранилище расходует бесплатный лимит.

---

## Что прислать

1. Скриншоты `fig01.png` … `fig33.png`. Если какой-то не получился, пропустите его номер.
2. Три времени из раздела 5.
3. Ссылку на репозиторий GitHub.
4. Если открывался запасной вариант для Swarm (вывод команды вместо страницы), напишите, что так было.

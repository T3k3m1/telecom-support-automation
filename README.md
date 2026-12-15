# Автоматизация процессов техподдержки оператора связи

Курсовая работа по дисциплине «Настройка и администрирование сервисного программного обеспечения».
Тема: «Настройка и администрирование системы автоматизации процессов техподдержки в сфере телекоммуникаций».

## Идея

Дежурная смена оператора связи (NOC) получает аварии с узлов сети. Стенд автоматизирует путь от аварии до заявки:

```
Узел БС-01 перестал отвечать
  → Blackbox Exporter: probe_success = 0
  → Prometheus: правило TelecomNodeDown (30 с)
  → Alertmanager: маршрут team=noc → webhook
  → NOC Bridge: POST /Ticket в API GLPI
  → GLPI: бизнес-правило назначает категорию, группу NOC и SLA
Узел восстановлен
  → Alertmanager: resolved → NOC Bridge → решение в заявке (статус «Решена»)
```

## Состав

| Каталог / файл | Содержимое |
|---|---|
| `docker-compose.yaml` | 10 сервисов: GLPI, MariaDB, phpMyAdmin, NOC Bridge, Prometheus, Alertmanager, Blackbox, Grafana, 2 узла связи; 4 изолированные сети |
| `noc-bridge/` | Собственный сервис (Python/Flask): Dockerfile, код, автотесты |
| `monitoring/` | Конфигурации Prometheus, правил аварий, Alertmanager, Blackbox, автоподключение панели Grafana |
| `docker-stack.yml` | Развёртывание в Docker Swarm (реплики, rolling update, откат) |
| `kubernetes/` | Namespace, ConfigMap, Deployment (пробы, лимиты), Service NodePort |
| `.github/workflows/` | CI/CD: pytest → сборка amd64/arm64 → публикация в GHCR |
| `.devcontainer/`, `kind/` | Облачная среда GitHub Codespaces и конфигурация кластера kind |
| `docs/INSTRUCTION.md` | Пошаговая инструкция (Codespaces) и список снимков экрана |

## Быстрый старт (GitHub Codespaces)

Репозиторий содержит `.devcontainer`: при открытии в Codespaces создаётся Linux-среда с Docker, kubectl и kind.

```bash
docker compose up -d --build
docker compose ps
```

GLPI: http://localhost:8180 (glpi / glpi) · Grafana: http://localhost:3000 · Prometheus: http://localhost:9090 · NOC Bridge: http://localhost:8182
(при подключении из VS Code порты пробрасываются на localhost; в браузере — адреса из вкладки Ports).

Подробно: [docs/INSTRUCTION.md](docs/INSTRUCTION.md). Вариант для Windows с Docker Desktop: [docs/INSTRUCTION-windows-docker-desktop.md](docs/INSTRUCTION-windows-docker-desktop.md).

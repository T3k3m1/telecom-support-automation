"""NOC Bridge — шлюз «мониторинг сети → система техподдержки GLPI».

Принимает webhook-уведомления Alertmanager и автоматически:
  * открывает инцидент в GLPI при аварии узла связи;
  * дописывает комментарий при повторном уведомлении;
  * добавляет решение (статус «Решена») при восстановлении узла.

Дополнительно отдаёт:
  /         — страницу состояния (видно, какой экземпляр ответил);
  /health   — проверку живости (liveness);
  /ready    — проверку готовности (readiness);
  /metrics  — метрики Prometheus.
"""

from __future__ import annotations

import logging
import os
import socket
import threading
import time
from collections import deque
from datetime import datetime

from flask import Flask, jsonify, render_template_string, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest

from .glpi_client import GlpiError, GlpiSession, GlpiSettings, glpi_available
from .processor import plan_action

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("noc-bridge")

APP_VERSION = os.getenv("APP_VERSION", "dev")
HOSTNAME = socket.gethostname()
TICKET_PREFIX = os.getenv("TICKET_PREFIX", "[МОНИТОРИНГ]")
GRAFANA_URL = os.getenv("GRAFANA_URL", "")
STARTED_AT = datetime.now()

SETTINGS = GlpiSettings(
    url=os.getenv("GLPI_API_URL", "http://glpi/apirest.php"),
    app_token=os.getenv("GLPI_APP_TOKEN", ""),
    user_token=os.getenv("GLPI_USER_TOKEN", ""),
    login=os.getenv("GLPI_LOGIN", ""),
    password=os.getenv("GLPI_PASSWORD", ""),
)

# ---------- метрики ----------
ALERTS = Counter("noc_bridge_alerts_received_total", "Получено уведомлений от Alertmanager", ["status", "severity"])
TICKETS = Counter("noc_bridge_ticket_actions_total", "Действия с заявками GLPI", ["action"])
ERRORS = Counter("noc_bridge_glpi_errors_total", "Ошибки обращения к GLPI")
GLPI_UP = Gauge("noc_bridge_glpi_up", "Доступность API GLPI (1 — доступен)")
INFO = Gauge("noc_bridge_info", "Информация о версии шлюза", ["version", "instance"])
INFO.labels(APP_VERSION, HOSTNAME).set(1)

EVENTS: deque[dict] = deque(maxlen=30)   # последние события данного экземпляра
_lock = threading.Lock()
_glpi_state = {"up": False}


def _event(kind: str, text: str) -> None:
    with _lock:
        EVENTS.appendleft({"time": datetime.now().strftime("%d.%m %H:%M:%S"), "kind": kind, "text": text})


def _glpi_watchdog() -> None:
    """Фоновая проверка доступности GLPI раз в 30 секунд."""
    while True:
        up = SETTINGS.configured and glpi_available(SETTINGS)
        _glpi_state["up"] = up
        GLPI_UP.set(1 if up else 0)
        time.sleep(30)


app = Flask(__name__)


def process_alerts(alerts: list[dict]) -> list[dict]:
    """Обрабатывает пакет уведомлений; возвращает отчёт по каждому."""
    report: list[dict] = []
    for a in alerts:
        ALERTS.labels(a.get("status", "firing"), a.get("labels", {}).get("severity", "none")).inc()

    if not SETTINGS.configured:
        for a in alerts:
            summary = a.get("annotations", {}).get("summary", a.get("labels", {}).get("alertname"))
            _event("demo", f"{a.get('status')}: {summary} (GLPI не настроен, заявка не создана)")
            report.append({"status": a.get("status"), "action": "skip-no-glpi"})
        return report

    try:
        with GlpiSession(SETTINGS) as glpi:
            for a in alerts:
                action = plan_action(a, None, TICKET_PREFIX, GRAFANA_URL)
                ticket_id = glpi.find_open_ticket(action.marker)
                action = plan_action(a, ticket_id, TICKET_PREFIX, GRAFANA_URL)

                if action.kind == "create":
                    ticket_id = glpi.create_ticket(action.title, action.text, action.urgency, action.impact)
                    _event("create", f"Создана заявка №{ticket_id}: {action.title}")
                elif action.kind == "followup":
                    glpi.add_followup(ticket_id, action.text)  # type: ignore[arg-type]
                    _event("followup", f"Заявка №{ticket_id}: добавлен комментарий")
                elif action.kind == "solve":
                    glpi.add_solution(ticket_id, action.text)  # type: ignore[arg-type]
                    _event("solve", f"Заявка №{ticket_id}: авария устранена, добавлено решение")
                else:
                    _event("skip", f"{action.marker}: {action.text}")

                TICKETS.labels(action.kind).inc()
                log.info("alert %s %s -> %s ticket=%s", a.get("status"), action.marker, action.kind, ticket_id)
                report.append({"status": a.get("status"), "action": action.kind, "ticket_id": ticket_id})
    except (GlpiError, OSError) as exc:  # OSError покрывает сетевые ошибки requests
        ERRORS.inc()
        _event("error", f"Ошибка GLPI: {exc}")
        log.error("GLPI error: %s", exc)
        raise
    return report


@app.post("/alertmanager")
def alertmanager_webhook():
    body = request.get_json(silent=True) or {}
    alerts = body.get("alerts", [])
    try:
        report = process_alerts(alerts)
    except Exception as exc:  # noqa: BLE001 — Alertmanager повторит отправку при ответе 5xx
        return jsonify({"ok": False, "error": str(exc)}), 502
    return jsonify({"ok": True, "instance": HOSTNAME, "processed": report})


@app.get("/health")
def health():
    return jsonify({"status": "ok", "instance": HOSTNAME, "version": APP_VERSION})


@app.get("/ready")
def ready():
    return jsonify({"ready": True, "glpi_configured": SETTINGS.configured})


@app.get("/metrics")
def metrics():
    return generate_latest(), 200, {"Content-Type": CONTENT_TYPE_LATEST}


PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta http-equiv="refresh" content="15">
<title>NOC Bridge — автоматизация техподдержки</title>
<style>
 body{font-family:Segoe UI,Arial,sans-serif;background:#0f1b2d;color:#e8eef7;margin:0}
 header{background:#16365c;padding:22px 40px;border-bottom:4px solid #2fa3e6}
 h1{margin:0;font-size:26px} .sub{color:#9fc3e6;margin-top:6px}
 main{padding:28px 40px;max-width:1100px}
 .cards{display:flex;gap:16px;flex-wrap:wrap;margin-bottom:24px}
 .card{background:#1a2b44;border-radius:10px;padding:16px 20px;min-width:200px}
 .card b{display:block;font-size:22px;margin-top:6px}
 .ok{color:#4cd98a}.bad{color:#ff6b6b}.warn{color:#ffc857}
 table{width:100%;border-collapse:collapse;background:#1a2b44;border-radius:10px;overflow:hidden}
 td,th{padding:9px 12px;border-bottom:1px solid #26405f;text-align:left;font-size:14px}
 th{background:#20406a}
</style></head><body>
<header><h1>NOC Bridge · мониторинг сети → GLPI</h1>
<div class="sub">Автоматизация процессов технической поддержки оператора связи</div></header>
<main>
<div class="cards">
 <div class="card">Экземпляр (hostname)<b>{{ host }}</b></div>
 <div class="card">Версия образа<b>{{ version }}</b></div>
 <div class="card">Связь с GLPI<b class="{{ glpi_cls }}">{{ glpi_text }}</b></div>
 <div class="card">Работает с<b>{{ started }}</b></div>
</div>
<h3>Последние события этого экземпляра</h3>
<table><tr><th>Время</th><th>Тип</th><th>Описание</th></tr>
{% for e in events %}<tr><td>{{ e.time }}</td><td>{{ e.kind }}</td><td>{{ e.text }}</td></tr>
{% else %}<tr><td colspan="3">Событий пока нет — аварий в сети не зафиксировано.</td></tr>{% endfor %}
</table>
<p style="color:#7f9bbd;margin-top:18px">Webhook: POST /alertmanager · Метрики: /metrics · Проверки: /health, /ready</p>
</main></body></html>"""


@app.get("/")
def index():
    if not SETTINGS.configured:
        glpi_text, glpi_cls = "не настроена (демо-режим)", "warn"
    elif _glpi_state["up"]:
        glpi_text, glpi_cls = "доступна", "ok"
    else:
        glpi_text, glpi_cls = "нет связи", "bad"
    with _lock:
        events = list(EVENTS)
    return render_template_string(
        PAGE, host=HOSTNAME, version=APP_VERSION, glpi_text=glpi_text, glpi_cls=glpi_cls,
        started=STARTED_AT.strftime("%d.%m.%Y %H:%M"), events=events,
    )


def start_background() -> None:
    threading.Thread(target=_glpi_watchdog, daemon=True).start()
    _event("start", f"Экземпляр {HOSTNAME} запущен, версия {APP_VERSION}")

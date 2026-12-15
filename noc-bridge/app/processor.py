"""Преобразование уведомлений Alertmanager в действия с заявками GLPI.

Логика не хранит состояние: связь «авария → заявка» восстанавливается по
маркеру [fp-xxxxxxxx] в заголовке заявки. Поэтому шлюз можно запускать
в нескольких экземплярах (Swarm, Kubernetes) без общей базы данных.
"""

from __future__ import annotations

import html
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

# Часовой пояс для текста заявок (данные tzdata поставляются пакетом из requirements.txt)
DISPLAY_TZ = ZoneInfo(os.getenv("DISPLAY_TZ", "Europe/Moscow"))

# Срочность GLPI: 5 — очень высокая, 4 — высокая, 3 — средняя, 2 — низкая
SEVERITY_TO_URGENCY = {"critical": 5, "major": 4, "warning": 3, "info": 2}
# Влияние GLPI: авария узла доступа затрагивает многих абонентов
SEVERITY_TO_IMPACT = {"critical": 4, "major": 4, "warning": 3, "info": 2}

SEVERITY_RU = {"critical": "КРИТИЧНО", "major": "СЕРЬЁЗНО", "warning": "ПРЕДУПРЕЖДЕНИЕ", "info": "ИНФО"}


@dataclass
class Action:
    kind: str          # create | followup | solve | skip
    marker: str
    title: str
    text: str
    urgency: int = 3
    impact: int = 3


def marker_for(alert: dict) -> str:
    fp = (alert.get("fingerprint") or "").strip()
    if not fp:  # на случай ручного вызова без fingerprint
        labels = alert.get("labels", {})
        fp = f"{labels.get('alertname', 'alert')}-{labels.get('instance', '')}"
        fp = "".join(ch for ch in fp if ch.isalnum())
    return f"[fp-{fp[:8]}]"


def _fmt_time(value: str | None) -> str:
    if not value or value.startswith("0001-"):
        return "—"
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return value
    return dt.astimezone(DISPLAY_TZ).strftime("%d.%m.%Y %H:%M:%S %Z")


def _duration(start: str | None, end: str | None) -> str:
    try:
        a = datetime.fromisoformat((start or "").replace("Z", "+00:00"))
        b = datetime.fromisoformat((end or "").replace("Z", "+00:00"))
    except ValueError:
        return "не определена"
    sec = int((b - a).total_seconds())
    if sec < 0:
        return "не определена"
    return f"{sec // 3600} ч {sec % 3600 // 60} мин {sec % 60} с"


def build_title(alert: dict, prefix: str) -> str:
    labels = alert.get("labels", {})
    ann = alert.get("annotations", {})
    severity = labels.get("severity", "warning")
    summary = ann.get("summary") or labels.get("alertname", "Авария")
    return f"{prefix} {SEVERITY_RU.get(severity, severity.upper())}: {summary} {marker_for(alert)}"


def build_content(alert: dict, grafana_url: str = "") -> str:
    labels = alert.get("labels", {})
    ann = alert.get("annotations", {})
    rows = "".join(
        f"<tr><td>{html.escape(k)}</td><td>{html.escape(str(v))}</td></tr>" for k, v in sorted(labels.items())
    )
    parts = [
        "<p><b>Заявка создана автоматически системой мониторинга сети.</b></p>",
        f"<p>{html.escape(ann.get('description', ''))}</p>",
        f"<p>Начало аварии: {_fmt_time(alert.get('startsAt'))}</p>",
        f"<table border='1' cellpadding='4'><tr><th>Метка</th><th>Значение</th></tr>{rows}</table>",
    ]
    if grafana_url:
        parts.append(f"<p>Панель мониторинга: <a href='{html.escape(grafana_url)}'>{html.escape(grafana_url)}</a></p>")
    return "".join(parts)


def plan_action(alert: dict, open_ticket_id: int | None, prefix: str, grafana_url: str = "") -> Action:
    """Определяет, что сделать с заявкой по одному уведомлению."""
    labels = alert.get("labels", {})
    severity = labels.get("severity", "warning")
    marker = marker_for(alert)
    status = alert.get("status", "firing")

    if status == "firing":
        if open_ticket_id is None:
            return Action(
                kind="create",
                marker=marker,
                title=build_title(alert, prefix),
                text=build_content(alert, grafana_url),
                urgency=SEVERITY_TO_URGENCY.get(severity, 3),
                impact=SEVERITY_TO_IMPACT.get(severity, 3),
            )
        return Action(
            kind="followup",
            marker=marker,
            title="",
            text=f"Мониторинг: авария продолжается (повторное уведомление {_fmt_time(datetime.now(timezone.utc).isoformat())}).",
        )

    # status == resolved
    if open_ticket_id is None:
        return Action(kind="skip", marker=marker, title="", text="Открытая заявка не найдена")
    return Action(
        kind="solve",
        marker=marker,
        title="",
        text=(
            "Мониторинг зафиксировал восстановление работоспособности. "
            f"Окончание аварии: {_fmt_time(alert.get('endsAt'))}. "
            f"Длительность: {_duration(alert.get('startsAt'), alert.get('endsAt'))}. "
            "Заявка решена автоматически; дежурному инженеру необходимо проверить причину и закрыть заявку."
        ),
    )

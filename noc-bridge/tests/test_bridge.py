"""Автотесты NOC Bridge. Запуск: pytest -q (из каталога noc-bridge)."""

import copy

import pytest

from app import main
from app.processor import marker_for, plan_action

ALERT = {
    "status": "firing",
    "labels": {"alertname": "TelecomNodeDown", "node": "bs-01", "severity": "critical", "instance": "http://node-bs-01"},
    "annotations": {"summary": "Узел bs-01 недоступен", "description": "Нет ответа более 30 секунд"},
    "startsAt": "2026-12-08T10:00:00Z",
    "endsAt": "0001-01-01T00:00:00Z",
    "fingerprint": "a1b2c3d4e5f60718",
}


def resolved(alert):
    a = copy.deepcopy(alert)
    a["status"] = "resolved"
    a["endsAt"] = "2026-12-08T10:05:30Z"
    return a


# ---------- логика преобразования ----------
def test_marker_uses_fingerprint():
    assert marker_for(ALERT) == "[fp-a1b2c3d4]"


def test_firing_without_ticket_creates_incident():
    act = plan_action(ALERT, None, "[МОНИТОРИНГ]")
    assert act.kind == "create"
    assert act.title.startswith("[МОНИТОРИНГ] КРИТИЧНО: Узел bs-01 недоступен")
    assert act.title.endswith("[fp-a1b2c3d4]")
    assert act.urgency == 5 and act.impact == 4


def test_repeated_firing_adds_followup():
    assert plan_action(ALERT, 42, "[МОНИТОРИНГ]").kind == "followup"


def test_resolved_solves_ticket_and_reports_duration():
    act = plan_action(resolved(ALERT), 42, "[МОНИТОРИНГ]")
    assert act.kind == "solve"
    assert "0 ч 5 мин 30 с" in act.text


def test_resolved_without_ticket_is_skipped():
    assert plan_action(resolved(ALERT), None, "[МОНИТОРИНГ]").kind == "skip"


def test_warning_severity_has_lower_urgency():
    a = copy.deepcopy(ALERT)
    a["labels"]["severity"] = "warning"
    assert plan_action(a, None, "[М]").urgency == 3


# ---------- HTTP-интерфейс ----------
class FakeGlpi:
    """Заглушка GLPI: хранит заявки в памяти."""

    tickets: dict = {}

    def __init__(self, *_a, **_k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def find_open_ticket(self, marker):
        for tid, t in FakeGlpi.tickets.items():
            if marker in t["name"] and t["status"] < 5:
                return tid
        return None

    def create_ticket(self, name, content, urgency, impact):
        tid = len(FakeGlpi.tickets) + 1
        FakeGlpi.tickets[tid] = {"name": name, "status": 1, "followups": 0}
        return tid

    def add_followup(self, tid, content):
        FakeGlpi.tickets[tid]["followups"] += 1

    def add_solution(self, tid, content):
        FakeGlpi.tickets[tid]["status"] = 5


@pytest.fixture()
def client(monkeypatch):
    FakeGlpi.tickets = {}
    monkeypatch.setattr(main, "GlpiSession", FakeGlpi)
    monkeypatch.setattr(main.SETTINGS, "user_token", "test-token")
    return main.app.test_client()


def test_health_and_metrics(client):
    assert client.get("/health").json["status"] == "ok"
    assert b"noc_bridge_alerts_received_total" in client.get("/metrics").data


def test_full_incident_lifecycle(client):
    r = client.post("/alertmanager", json={"alerts": [ALERT]})
    assert r.status_code == 200 and r.json["processed"][0]["action"] == "create"
    client.post("/alertmanager", json={"alerts": [ALERT]})          # повтор
    client.post("/alertmanager", json={"alerts": [resolved(ALERT)]})  # восстановление
    t = FakeGlpi.tickets[1]
    assert len(FakeGlpi.tickets) == 1          # дубликатов нет
    assert t["followups"] == 1 and t["status"] == 5


def test_status_page_renders(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "NOC Bridge" in r.get_data(as_text=True)


def test_demo_mode_without_glpi(monkeypatch):
    monkeypatch.setattr(main.SETTINGS, "user_token", "")
    monkeypatch.setattr(main.SETTINGS, "login", "")
    r = main.app.test_client().post("/alertmanager", json={"alerts": [ALERT]})
    assert r.json["processed"][0]["action"] == "skip-no-glpi"

"""Минимальный клиент REST API v1 системы GLPI (apirest.php).

Используются только те операции, которые нужны шлюзу мониторинга:
открытие и закрытие сессии, поиск открытой заявки, создание заявки,
добавление комментария (ITILFollowup) и решения (ITILSolution).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import requests

log = logging.getLogger(__name__)

# Номера полей поиска GLPI для объекта Ticket
FIELD_NAME = 1      # Заголовок
FIELD_ID = 2        # ID
FIELD_STATUS = 12   # Статус

# Статусы заявки GLPI
STATUS_SOLVED = 5
STATUS_CLOSED = 6


class GlpiError(RuntimeError):
    """Ошибка обращения к GLPI."""


@dataclass
class GlpiSettings:
    url: str            # например http://glpi/apirest.php
    app_token: str = ""
    user_token: str = ""
    login: str = ""
    password: str = ""
    timeout: float = 10.0

    @property
    def configured(self) -> bool:
        return bool(self.url and (self.user_token or (self.login and self.password)))


class GlpiSession:
    """Сессия API GLPI. Используется как контекстный менеджер."""

    def __init__(self, settings: GlpiSettings, http: requests.Session | None = None):
        self.s = settings
        self.http = http or requests.Session()
        self.token: str | None = None

    # ---------- служебные методы ----------
    def _headers(self) -> dict[str, str]:
        h = {"Content-Type": "application/json"}
        if self.s.app_token:
            h["App-Token"] = self.s.app_token
        if self.token:
            h["Session-Token"] = self.token
        return h

    def _url(self, path: str) -> str:
        return self.s.url.rstrip("/") + "/" + path.lstrip("/")

    def _check(self, resp: requests.Response) -> object:
        if resp.status_code >= 400:
            raise GlpiError(f"GLPI {resp.request.method} {resp.url} -> {resp.status_code}: {resp.text[:300]}")
        if not resp.content:
            return None
        try:
            return resp.json()
        except ValueError as exc:  # GLPI вернул HTML вместо JSON
            raise GlpiError(f"GLPI вернул не JSON: {resp.text[:200]}") from exc

    # ---------- сессия ----------
    def __enter__(self) -> "GlpiSession":
        headers = self._headers()
        auth = None
        if self.s.user_token:
            headers["Authorization"] = f"user_token {self.s.user_token}"
        else:
            auth = (self.s.login, self.s.password)
        resp = self.http.get(self._url("initSession"), headers=headers, auth=auth, timeout=self.s.timeout)
        data = self._check(resp)
        self.token = data["session_token"]  # type: ignore[index]
        return self

    def __exit__(self, *exc) -> None:
        if self.token:
            try:
                self.http.get(self._url("killSession"), headers=self._headers(), timeout=self.s.timeout)
            except requests.RequestException:
                log.warning("Не удалось закрыть сессию GLPI")
            self.token = None

    # ---------- операции с заявками ----------
    def find_open_ticket(self, marker: str) -> int | None:
        """Ищет нерешённую заявку, в заголовке которой есть маркер аварии."""
        params = {
            "criteria[0][field]": FIELD_NAME,
            "criteria[0][searchtype]": "contains",
            "criteria[0][value]": marker,
            "criteria[1][link]": "AND",
            "criteria[1][field]": FIELD_STATUS,
            "criteria[1][searchtype]": "equals",
            "criteria[1][value]": "notold",  # не «Решена» и не «Закрыта»
            "forcedisplay[0]": FIELD_ID,
            "range": "0-0",
        }
        resp = self.http.get(self._url("search/Ticket"), headers=self._headers(), params=params, timeout=self.s.timeout)
        data = self._check(resp) or {}
        rows = data.get("data") or []  # type: ignore[union-attr]
        if not rows:
            return None
        return int(rows[0][str(FIELD_ID)])

    def create_ticket(self, name: str, content: str, urgency: int, impact: int, ticket_type: int = 1) -> int:
        payload = {"input": {
            "name": name,
            "content": content,
            "type": ticket_type,      # 1 — инцидент
            "urgency": urgency,
            "impact": impact,
        }}
        resp = self.http.post(self._url("Ticket"), headers=self._headers(), json=payload, timeout=self.s.timeout)
        data = self._check(resp)
        if isinstance(data, list):  # GLPI может вернуть список при пакетном вводе
            data = data[0]
        return int(data["id"])  # type: ignore[index]

    def add_followup(self, ticket_id: int, content: str) -> None:
        payload = {"input": {"itemtype": "Ticket", "items_id": ticket_id, "content": content}}
        self._check(self.http.post(self._url("ITILFollowup"), headers=self._headers(), json=payload, timeout=self.s.timeout))

    def add_solution(self, ticket_id: int, content: str) -> None:
        payload = {"input": {"itemtype": "Ticket", "items_id": ticket_id, "content": content}}
        self._check(self.http.post(self._url("ITILSolution"), headers=self._headers(), json=payload, timeout=self.s.timeout))

    def get_ticket(self, ticket_id: int) -> dict:
        resp = self.http.get(self._url(f"Ticket/{ticket_id}"), headers=self._headers(), timeout=self.s.timeout)
        return self._check(resp)  # type: ignore[return-value]


def glpi_available(settings: GlpiSettings, http: requests.Session | None = None) -> bool:
    """Быстрая проверка: отвечает ли API GLPI (без открытия сессии)."""
    http = http or requests.Session()
    try:
        resp = http.get(settings.url.rstrip("/") + "/", timeout=3)
        return resp.status_code < 500
    except requests.RequestException:
        return False

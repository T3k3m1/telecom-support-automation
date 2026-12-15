"""Настройка GLPI для стенда через REST API v1 (вместо ручных действий в интерфейсе).

Запускается в контейнере, разделяющем сетевое пространство с GLPI:
    docker run --rm --network container:ts-glpi -v "$PWD/scripts/demo:/demo:ro" \
        -e NEW_ADMIN_PASSWORD=... python:3.12-slim python /demo/glpi_bootstrap.py
Запросы идут с адреса 127.0.0.1, которому разрешён встроенный клиент API «full access from localhost».

Создаёт (повторный запуск ничего не дублирует): категорию, группу NOC, SLM и два SLA,
бизнес-правило, служебного пользователя с токеном API, клиент API для подсети support_net,
меняет пароль администратора glpi. Печатает JSON с идентификаторами и токенами.
"""

import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from base64 import b64encode

BASE = os.getenv("GLPI_API", "http://127.0.0.1/apirest.php")
ADMIN = os.getenv("GLPI_ADMIN", "glpi")
ADMIN_PW = os.getenv("GLPI_ADMIN_PASSWORD", "glpi")
NEW_ADMIN_PW = os.getenv("NEW_ADMIN_PASSWORD", "")
SUBNET_FROM, SUBNET_TO = os.getenv("API_CLIENT_RANGE", "172.28.2.0-172.28.2.255").split("-")

CATEGORY = "Авария на сети связи"
GROUP = "Эксплуатация сети (NOC)"
SLM = "SLM сети доступа"
SLA_TTR = "SLA: устранение аварии — 4 часа"
SLA_TTO = "SLA: реакция на аварию — 15 минут"
RULE = "Аварии сети из мониторинга → NOC"
SVC_USER = "svc-noc-bridge"
CLIENT = "NOC Bridge (сеть Docker)"


def call(method, path, body=None, token=None, auth=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Session-Token"] = token
    if auth:
        headers["Authorization"] = "Basic " + b64encode(f"{auth[0]}:{auth[1]}".encode()).decode()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> {e.code}: {e.read().decode()[:300]}")


def find(token, itemtype, name, field="name"):
    """Ищет объект по точному имени, возвращает id или None."""
    items = call("GET", f"/{itemtype}?range=0-999&is_deleted=0", token=token) or []
    for it in items:
        if it.get(field) == name:
            return it["id"]
    return None


def ensure(token, itemtype, name, data):
    oid = find(token, itemtype, name)
    if oid:
        return oid, False
    res = call("POST", f"/{itemtype}", {"input": {"name": name, **data}}, token=token)
    return res["id"], True


def main():
    pw = ADMIN_PW
    try:
        session = call("GET", "/initSession", auth=(ADMIN, pw))["session_token"]
    except SystemExit:
        if not NEW_ADMIN_PW:
            raise
        pw = NEW_ADMIN_PW  # повторный запуск: пароль уже изменён
        session = call("GET", "/initSession", auth=(ADMIN, pw))["session_token"]
    out = {}

    out["category"], _ = ensure(session, "ITILCategory", CATEGORY, {"is_incident": 1, "is_request": 0, "entities_id": 0, "is_recursive": 1})
    out["group"], _ = ensure(session, "Group", GROUP, {"is_assign": 1, "entities_id": 0, "is_recursive": 1})

    calendars = call("GET", "/Calendar?range=0-50", token=session) or []
    cal_id = calendars[0]["id"] if calendars else 0
    out["slm"], _ = ensure(session, "SLM", SLM, {"calendars_id": cal_id, "entities_id": 0, "is_recursive": 1})
    out["sla_ttr"], _ = ensure(session, "SLA", SLA_TTR, {"slms_id": out["slm"], "type": 0, "number_time": 4,
                                                          "definition_time": "hour", "entities_id": 0, "is_recursive": 1})
    out["sla_tto"], _ = ensure(session, "SLA", SLA_TTO, {"slms_id": out["slm"], "type": 1, "number_time": 15,
                                                          "definition_time": "minute", "entities_id": 0, "is_recursive": 1})

    rule_id = find(session, "RuleTicket", RULE)
    if not rule_id:
        rule_id = call("POST", "/RuleTicket", {"input": {
            "name": RULE, "sub_type": "RuleTicket", "match": "AND", "is_active": 1, "condition": 1,
            "entities_id": 0, "is_recursive": 1,
            "description": "Классификация и назначение заявок, созданных шлюзом NOC Bridge"}}, token=session)["id"]
        # условие 2 — «содержит»
        call("POST", "/RuleCriteria", {"input": {"rules_id": rule_id, "criteria": "name", "condition": 2,
                                                 "pattern": "[МОНИТОРИНГ]"}}, token=session)
        for field, value in (("itilcategories_id", out["category"]), ("_groups_id_assign", out["group"]),
                             ("slas_id_ttr", out["sla_ttr"]), ("slas_id_tto", out["sla_tto"])):
            call("POST", "/RuleAction", {"input": {"rules_id": rule_id, "action_type": "assign",
                                                   "field": field, "value": value}}, token=session)
    out["rule"] = rule_id

    profiles = call("GET", "/Profile?range=0-50", token=session) or []
    tech = next((p["id"] for p in profiles if p["name"] in ("Technician", "Специалист")), 6)
    user_token = secrets.token_hex(20)
    uid = find(session, "User", SVC_USER)
    if not uid:
        uid = call("POST", "/User", {"input": {
            "name": SVC_USER, "realname": "Служебная учётная запись мониторинга", "is_active": 1,
            "password": secrets.token_urlsafe(24), "password2": None,
            "_profiles_id": tech, "_entities_id": 0, "_is_recursive": 1}}, token=session)["id"]
    call("PUT", f"/User/{uid}", {"input": {"id": uid, "api_token": user_token}}, token=session)
    out["svc_user"] = uid

    app_token = secrets.token_hex(20)
    cid = find(session, "APIClient", CLIENT)
    body = {"name": CLIENT, "is_active": 1, "ipv4_range_start": SUBNET_FROM, "ipv4_range_end": SUBNET_TO,
            "app_token": app_token}
    if cid:
        call("PUT", f"/APIClient/{cid}", {"input": {"id": cid, **body}}, token=session)
    else:
        cid = call("POST", "/APIClient", {"input": {**body, "entities_id": 0, "is_recursive": 1}}, token=session)["id"]
    out["api_client"] = cid

    # Учётные записи по умолчанию post-only, tech, normal с известными паролями отключаются
    disabled = []
    for login in ("post-only", "tech", "normal"):
        did = find(session, "User", login)
        if did:
            call("PUT", f"/User/{did}", {"input": {"id": did, "is_active": 0}}, token=session)
            disabled.append(login)
    out["disabled_default_users"] = disabled

    if NEW_ADMIN_PW and pw != NEW_ADMIN_PW:
        me = call("GET", "/getFullSession", token=session)["session"]["glpiID"]
        call("PUT", f"/User/{me}", {"input": {"id": me, "current_password": pw, "password": NEW_ADMIN_PW,
                                               "password2": NEW_ADMIN_PW}}, token=session)
        out["admin_password_changed"] = True

    call("GET", "/killSession", token=session)
    out["GLPI_APP_TOKEN"] = app_token
    out["GLPI_USER_TOKEN"] = user_token
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())

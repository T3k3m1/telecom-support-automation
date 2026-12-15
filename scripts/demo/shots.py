"""Снимки экрана стенда для отчёта (Playwright, headless Chromium).

Запуск (из run-demo.sh):  python shots.py <этап>
Этапы: setup | incident | restored | swarm | k8s | github | terminal
Снимки сохраняются в $SHOTS (report/shots), выводы команд берутся из $OUTS (report/out).
"""

import glob
import html
import os
import sys

from playwright.sync_api import sync_playwright

SHOTS = os.getenv("SHOTS", "report/shots")
OUTS = os.getenv("OUTS", "report/out")
GLPI = os.getenv("GLPI_URL", "http://localhost:8180")
GLPI_PW = os.getenv("GLPI_ADMIN_PASSWORD", "glpi")
GRAFANA = os.getenv("GRAFANA_URL", "http://localhost:3000")
GRAFANA_PW = os.getenv("GRAFANA_ADMIN_PASSWORD", "admin")
PROM = os.getenv("PROM_URL", "http://localhost:9090")
AM = os.getenv("AM_URL", "http://localhost:9093")
BRIDGE = os.getenv("BRIDGE_URL", "http://localhost:8182")
SWARM = os.getenv("SWARM_URL", "http://localhost:8190")
K8S = os.getenv("K8S_URL", "http://localhost:30182")
EXEC = os.getenv("CHROME_PATH") or None
os.makedirs(SHOTS, exist_ok=True)


def browser(p):
    args = ["--no-sandbox", "--lang=ru-RU"]
    b = p.chromium.launch(executable_path=EXEC, args=args)
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, locale="ru-RU", timezone_id="Europe/Moscow")
    return b, ctx


def snap(pg, name, wait=1500):
    pg.wait_for_timeout(wait)
    path = os.path.join(SHOTS, f"{name}.png")
    pg.screenshot(path=path)
    print("снимок", path)


def go(pg, url, wait="networkidle"):
    try:
        pg.goto(url, wait_until=wait, timeout=60000)
    except Exception as exc:  # noqa: BLE001 — страница может держать долгие соединения
        print("предупреждение:", url, exc)


def glpi_login(pg):
    go(pg, GLPI + "/")
    if pg.locator("#login_name").count():
        pg.fill("#login_name", "glpi")
        pg.fill("#login_password", GLPI_PW)
        pg.click("button[name=submit]")
        pg.wait_for_load_state("networkidle")


def glpi_tab(pg, text):
    pg.locator("a[role=tab], .nav-tabs a").filter(has_text=text).first.click()
    pg.wait_for_load_state("networkidle")


def grafana_login(pg):
    go(pg, GRAFANA + "/login", wait="load")
    if pg.locator("input[name=user]").count():
        pg.fill("input[name=user]", "admin")
        pg.fill("input[name=password]", GRAFANA_PW)
        pg.locator("button[type=submit]").first.click()
        pg.wait_for_load_state("networkidle")


def grafana_dash(pg, name):
    go(pg, GRAFANA + "/d/telecom-noc?orgId=1&from=now-30m&to=now&refresh=10s", wait="load")
    snap(pg, name, 6000)


def stage_setup(ctx):
    pg = ctx.new_page()
    glpi_login(pg)
    go(pg, GLPI + "/front/central.php")
    demo = pg.get_by_text("Отключить демонстрацию")
    if demo.count() and demo.first.is_visible():  # демонстрационные данные панели GLPI 11
        demo.first.click(); pg.wait_for_load_state("networkidle"); go(pg, GLPI + "/front/central.php")
    snap(pg, "fig04")
    go(pg, GLPI + "/front/config.form.php"); glpi_tab(pg, "API"); snap(pg, "fig05")
    go(pg, GLPI + f"/front/slm.form.php?id={os.getenv('SLM_ID', '1')}"); glpi_tab(pg, "SLA"); snap(pg, "fig06")
    go(pg, GLPI + f"/front/ruleticket.form.php?id={os.getenv('RULE_ID')}"); glpi_tab(pg, "Критерии"); snap(pg, "fig07")
    glpi_tab(pg, "Действия"); snap(pg, "fig08")
    go(pg, GLPI + f"/front/apiclient.form.php?id={os.getenv('CLIENT_ID')}")
    # токен приложения на снимке скрывается
    pg.evaluate("""() => document.querySelectorAll('input[name*="app_token"]').forEach(el => {
        el.value = '••••••••••••••••••••'; if (el.type !== 'hidden') el.type = 'text';
    })""")
    snap(pg, "fig09")
    go(pg, BRIDGE + "/"); snap(pg, "fig10")
    go(pg, PROM + "/targets", wait="load"); snap(pg, "fig11", 3000)
    go(pg, PROM + "/alerts", wait="load"); snap(pg, "fig12", 3000)
    grafana_login(pg); grafana_dash(pg, "fig13")


def stage_incident(ctx):
    pg = ctx.new_page()
    go(pg, PROM + "/alerts", wait="load"); snap(pg, "fig14", 3000)
    go(pg, AM + "/#/alerts", wait="load"); snap(pg, "fig15", 3000)
    grafana_login(pg); grafana_dash(pg, "fig16")
    glpi_login(pg)
    go(pg, GLPI + "/front/ticket.php"); snap(pg, "fig17", 2500)
    go(pg, GLPI + f"/front/ticket.form.php?id={os.getenv('TICKET_ID')}"); snap(pg, "fig18", 2500)
    go(pg, BRIDGE + "/"); snap(pg, "fig19")


def stage_restored(ctx):
    pg = ctx.new_page()
    glpi_login(pg)
    go(pg, GLPI + f"/front/ticket.form.php?id={os.getenv('TICKET_ID')}"); snap(pg, "fig20", 2500)
    grafana_login(pg); grafana_dash(pg, "fig21")


def stage_swarm(p):
    seen = []
    for _ in range(20):
        b, ctx = browser(p)
        pg = ctx.new_page()
        go(pg, SWARM + "/", wait="load")
        host = pg.locator(".card b").first.inner_text() if pg.locator(".card b").count() else ""
        if host and host not in seen:
            seen.append(host)
            snap(pg, f"fig24{'ab'[len(seen) - 1]}", 500)
        b.close()
        if len(seen) == 2:
            break
    print("экземпляры:", seen)


def stage_k8s(ctx):
    pg = ctx.new_page()
    go(pg, K8S + "/", wait="load"); snap(pg, "fig30")


def stage_github(ctx):
    pg = ctx.new_page()
    if os.getenv("GH_RUN_URL"):
        go(pg, os.getenv("GH_RUN_URL"), wait="load"); snap(pg, "fig26", 3000)
    if os.getenv("GH_PKG_URL"):
        go(pg, os.getenv("GH_PKG_URL"), wait="load"); snap(pg, "fig28", 3000)


TERM = """<!doctype html><html><head><meta charset="utf-8"><style>
body{{margin:0;background:#0d1117;display:inline-block}}
.bar{{background:#161b22;color:#8b949e;font:13px Segoe UI,Arial,sans-serif;padding:7px 14px;border-bottom:1px solid #30363d}}
.bar i{{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:6px;vertical-align:-1px}}
pre{{margin:0;padding:14px 18px;font:13.5px/1.45 'DejaVu Sans Mono','Liberation Mono',Consolas,monospace;color:#c9d1d9;white-space:pre}}
.cmd{{color:#7ee787}}
</style></head><body><div class="bar"><i style="background:#ff5f56"></i><i style="background:#ffbd2e"></i><i style="background:#27c93f"></i>
&nbsp;bash — {title}</div><pre>{body}</pre></body></html>"""


def stage_terminal(ctx):
    pg = ctx.new_page()
    for path in sorted(glob.glob(os.path.join(OUTS, "fig*.txt"))):
        name = os.path.splitext(os.path.basename(path))[0]
        lines = open(path, encoding="utf-8", errors="replace").read().rstrip("\n").split("\n")[-70:]
        body = "\n".join(f'<span class="cmd">{html.escape(ln)}</span>' if ln.startswith("$ ") else html.escape(ln)
                         for ln in lines)
        pg.set_content(TERM.format(title=os.getenv("TERM_TITLE", "codespace"), body=body))
        pg.locator("body").screenshot(path=os.path.join(SHOTS, f"{name}.png"))
        print("терминал", name)


def main():
    stage = sys.argv[1]
    with sync_playwright() as p:
        if stage == "swarm":
            stage_swarm(p)
            return
        b, ctx = browser(p)
        {"setup": stage_setup, "incident": stage_incident, "restored": stage_restored,
         "k8s": stage_k8s, "github": stage_github, "terminal": stage_terminal}[stage](ctx)
        b.close()


if __name__ == "__main__":
    main()

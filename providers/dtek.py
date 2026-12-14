"""ДТЭК: все областные сайты на одном движке (страница /ua/shutdowns, запрос getHomeNum).

Настройки адреса: region (oem, dnem, kem, krem, dem) или site; city, street, house — как на сайте ДТЭК;
group — очередь, если сайт её не вернул; transport: direct (прямой HTTP с сервера) или ssh_browser
(headless Edge на Windows-машине по ssh, для сайтов за защитой от ботов, например dnem); ssh_host.
Проверено на oem (прямо) и dnem (через браузер); kem, krem, dem — те же сайты ДТЭК, не проверялись.
"""
import base64
import http.cookiejar
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Kyiv")
SITES = {
    "oem": "https://www.dtek-oem.com.ua",
    "dnem": "https://www.dtek-dnem.com.ua",
    "kem": "https://www.dtek-kem.com.ua",
    "krem": "https://www.dtek-krem.com.ua",
    "dem": "https://www.dtek-dem.com.ua",
}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
OFF = {"no": ("off", "off"), "first": ("off", "on"), "second": ("on", "off"),
       "maybe": ("maybe", "maybe"), "mfirst": ("maybe", "on"), "msecond": ("on", "maybe"), "yes": ("on", "on")}
REMOTE = Path(__file__).resolve().parent.parent / "remote"


def site_of(place: dict) -> str:
    site = place.get("site") or SITES.get(str(place.get("region", "")).lower())
    if not site:
        raise ValueError(f"у адреса {place.get('id')} не указан region ({', '.join(SITES)}) или site")
    return site.rstrip("/")


def _form(place: dict) -> dict:
    return {"method": "getHomeNum",
            "data[0][name]": "city", "data[0][value]": place["city"],
            "data[1][name]": "street", "data[1][value]": place["street"],
            "data[2][name]": "updateFact", "data[2][value]": datetime.now(TZ).strftime("%d.%m.%Y %H:%M")}


def fetch_direct(place: dict, site: str) -> dict:
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [("User-Agent", UA), ("Accept-Language", "uk,ru;q=0.8")]
    page = op.open(site + "/ua/shutdowns", timeout=40).read().decode("utf-8", "replace")
    m = re.search(r'name="csrf-token" content="([^"]+)"', page)
    if not m:
        raise RuntimeError("нет csrf-токена (защита сайта или новая вёрстка); используйте согласованный источник данных")
    req = urllib.request.Request(site + "/ua/ajax", data=urllib.parse.urlencode(_form(place)).encode(), headers={
        "X-CSRF-Token": m.group(1), "X-Requested-With": "XMLHttpRequest", "Referer": site + "/ua/shutdowns"})
    return json.loads(op.open(req, timeout=40).read())


def fetch_browser(place: dict, site: str, settings: dict) -> dict:
    host = place.get("ssh_host")
    if not host:
        raise ValueError(f"у адреса {place.get('id')} transport ssh_browser, но нет ssh_host")
    cfg = os.path.expanduser(settings.get("ssh_config") or "~/.ssh/config")
    if not (REMOTE / "eval.ps1").is_file():
        raise RuntimeError("ssh_browser недоступен: remote/eval.ps1 отсутствует; нужен согласованный источник данных")
    js = (REMOTE / "dtek_getHomeNum.js").read_text(encoding="utf-8")
    js = js.replace("__CITY__", json.dumps(place["city"], ensure_ascii=False)).replace(
        "__STREET__", json.dumps(place["street"], ensure_ascii=False))
    ssh = ["-F", cfg, "-q", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes"]
    remote_ps1 = "C:/Windows/Temp/hermes_power_eval.ps1"
    subprocess.run(["scp", *ssh, str(REMOTE / "eval.ps1"), f"{host}:{remote_ps1}"],
                   check=True, timeout=40, stdin=subprocess.DEVNULL, capture_output=True)
    b = base64.b64encode(js.encode()).decode()
    out = subprocess.run(["ssh", *ssh, host,
                          f"powershell -NoProfile -ExecutionPolicy Bypass -File {remote_ps1} -Js64 {b} -Site {site}"],
                         capture_output=True, text=True, timeout=150, stdin=subprocess.DEVNULL)
    raw = "".join(out.stdout.split())
    if out.returncode or not raw:
        raise RuntimeError(f"{host}: код {out.returncode}: {(out.stderr or out.stdout)[-200:]}")
    return json.loads(base64.b64decode(raw).decode("utf-8"))


def halves(day: dict) -> list:
    out = []
    for h in range(1, 25):
        out += OFF.get(day.get(str(h), "yes"), ("on", "on"))
    return out


def fetch(place: dict, settings: dict) -> dict:
    site = site_of(place)
    d = fetch_browser(place, site, settings) if place.get("transport") == "ssh_browser" else fetch_direct(place, site)
    if not d.get("result"):
        raise RuntimeError("сайт ответил без result")
    home = (d.get("data") or {}).get(str(place.get("house", ""))) or {}
    if not home and place.get("house"):
        raise RuntimeError(f"сайт не знает дом «{place['house']}» на улице «{place['street']}»")
    reasons = home.get("sub_type_reason") or []
    group = reasons[0] if reasons else place.get("group")
    if not group:
        raise RuntimeError("сайт не вернул очередь и group не задана")
    days = {}
    if group:
        for ts, groups in ((d.get("fact") or {}).get("data") or {}).items():
            if group in groups:
                days[datetime.fromtimestamp(int(ts), TZ).strftime("%Y-%m-%d")] = halves(groups[group])
    if not days:
        raise RuntimeError("сайт не вернул график указанной очереди")
    cur = None
    if home.get("start_date") or home.get("end_date"):
        cur = {"type": home.get("sub_type") or "отключение", "start": home.get("start_date", ""),
               "end": home.get("end_date", "")}
    return {"source": site.split("//")[-1], "group": group, "group_from_site": bool(reasons),
            "days": days, "current": cur, "update": (d.get("fact") or {}).get("update", "")}

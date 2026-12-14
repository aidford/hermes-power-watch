"""power-watch: ядро без зависимостей от Гермеса (его же использует run.py для крона).

Данные: <hermes home>/plugin-data/power-watch/
  places/<id>.json     — последний график адреса {group, days{дата: 48 получасов on/off/maybe}, current, update, checked, fails, last_error, source}
  inverters/<id>.json  — последнее показание инвертора {reading, checked, fails, last_error}
  notify/<profile>/... — что уже сказано человеку (только при включённых уведомлениях)
"""
from __future__ import annotations

import errno
import json
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .providers import get_provider
from .inverters import get_adapter

TZ = ZoneInfo("Europe/Kyiv")
PLUGIN_ID = "power-watch"
KEEP_DAYS = 8

DEFAULTS = {
    "places": [], "inverters": [], "recipients": {}, "notify": False,
    "warn_minutes": 30, "cache_minutes": 30, "inverter_cache_minutes": 5,
    "ssh_config": "~/.hermes/collectors/ssh/config",
    "quiet_hours": "23:00-07:00",
    "inverter_alerts": {"battery_steps": [50, 30, 20, 10], "grid_low": 190, "grid_high": 250,
                        "temp_high": 60, "load_high": 80, "nolink_after": 6, "quiet_battery_step": 20},
}


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")


def settings_from_file(home: Path | None = None) -> dict:
    """Настройки из config.yaml (для run.py, вне процесса Гермеса)."""
    import yaml
    cfg = yaml.safe_load((home or hermes_home()).joinpath("config.yaml").read_text(encoding="utf-8")) or {}
    s = (((cfg.get("plugins") or {}).get("entries") or {}).get(PLUGIN_ID) or {}).get("settings") or {}
    return {**DEFAULTS, **s}


def now() -> datetime:
    return datetime.now(TZ)


# ---------- хранилище ----------

class Store:
    def __init__(self, root: Path):
        self.root = Path(root)

    def path(self, kind: str, key: str) -> Path:
        p = self.root / kind / f"{key}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        return p

    def read(self, kind: str, key: str, default=None):
        try:
            return json.loads(self.path(kind, key).read_text(encoding="utf-8"))
        except Exception:
            return default

    def write(self, kind: str, key: str, data) -> None:
        p = self.path(kind, key)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=p.parent,
                                             prefix=p.name + ".", suffix=".tmp", delete=False) as fh:
                tmp = Path(fh.name)
                json.dump(data, fh, ensure_ascii=False)
            # Windows may briefly deny replacement while another writer/reader holds a handle.
            deadline = time.monotonic() + 2
            while True:
                try:
                    os.replace(tmp, p)
                    break
                except OSError as exc:
                    if os.name != "nt" or getattr(exc, "winerror", None) not in (5, 32, 33) or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.02)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)

    @contextmanager
    def lock(self, kind: str, key: str):
        p = self.path(kind, key).with_suffix(".lock")
        with open(p, "a+b") as fh:
            if os.name == "nt":
                import msvcrt
                if fh.seek(0, os.SEEK_END) == 0:
                    fh.write(b"0")
                    fh.flush()
                deadline = time.monotonic() + 180
                while True:
                    fh.seek(0)
                    try:
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError as exc:
                        if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK) or time.monotonic() >= deadline:
                            raise
                        time.sleep(0.1)
                try:
                    yield
                finally:
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(fh, fcntl.LOCK_UN)


# ---------- выбор адреса / инвертора ----------

def _match(items: list, query: str | None, profile: str | None = None) -> list:
    items = [i for i in items if isinstance(i, dict) and i.get("id")]
    if profile:
        items = [i for i in items if not i.get("profiles") or profile in i.get("profiles", [])]
    if not query:
        return items
    q = query.strip().lower()
    exact = [i for i in items if i["id"].lower() == q]
    return exact or [i for i in items if q in i["id"].lower() or q in str(i.get("label", "")).lower()
                     or q in str(i.get("city", "")).lower()]


def places(s: dict, query=None, profile=None) -> list:
    return _match(s.get("places") or [], query, profile)


def inverters(s: dict, query=None, profile=None) -> list:
    return _match(s.get("inverters") or [], query, profile)


# ---------- график: вычисления ----------

def hm(i: int) -> str:
    return f"{i // 2:02d}:{'30' if i % 2 else '00'}"


def intervals(hs: list, kind: str) -> list:
    res, start = [], None
    for i, v in enumerate(list(hs) + ["on"]):
        if v == kind and start is None:
            start = i
        elif v != kind and start is not None:
            res.append((start, i))
            start = None
    return res


def describe(hs: list) -> str:
    off = ", ".join(f"{hm(a)}–{hm(b)}" for a, b in intervals(hs, "off"))
    may = ", ".join(f"{hm(a)}–{hm(b)}" for a, b in intervals(hs, "maybe"))
    parts = [f"нет света {off}" if off else "отключений нет"]
    if may:
        parts.append(f"возможно {may}")
    return "; ".join(parts)


def slot_time(day: str, i: int) -> datetime:
    d = date.fromisoformat(day)
    return datetime(d.year, d.month, d.day, tzinfo=TZ) + timedelta(minutes=30 * i)


def outages_ahead(days: dict, t: datetime, kinds=("off",)) -> list:
    """Отключения (с переходом через полночь), которые ещё не закончились к t: [(начало, конец, вид)]."""
    seq = [(slot_time(day, i), v) for day in sorted(days) for i, v in enumerate(days[day])]
    res, start, kind, prev = [], None, None, None
    for ts, v in seq:
        if start is not None and (v != kind or ts - prev > timedelta(minutes=30)):
            end = prev + timedelta(minutes=30)
            if end > t:
                res.append((start, end, kind))
            start = kind = None
        if start is None and v in kinds:
            start, kind = ts, v
        prev = ts
    if start is not None:
        end = prev + timedelta(minutes=30)
        if end > t:
            res.append((start, end, kind))
    return res


def state_at(days: dict, t: datetime):
    hs = days.get(t.strftime("%Y-%m-%d"))
    if not hs:
        return None
    return hs[t.hour * 2 + (1 if t.minute >= 30 else 0)]


def _fmt_span(a: datetime, b: datetime, t: datetime) -> str:
    def w(x):
        d = (x.date() - t.date()).days
        pre = {0: "", 1: "завтра ", -1: "вчера "}.get(d, x.strftime("%d.%m "))
        return pre + x.strftime("%H:%M")
    return f"{w(a)}–{w(b)}"


# ---------- получение графика ----------

def _recent(stamp, minutes) -> bool:
    try:
        return 0 <= (now() - datetime.fromisoformat(stamp)).total_seconds() / 60 < minutes
    except Exception:
        return False


def refresh_place(s: dict, store: Store, place: dict, force=False) -> dict:
    """Свежий график адреса: из кэша, если моложе cache_minutes, иначе с сайта оператора."""
    pid = place["id"]
    cached = store.read("places", pid, {}) or {}
    minutes = int(s.get("cache_minutes") or 30)
    def reusable(data):
        return not force and (_recent(data.get("checked"), minutes) or _recent(data.get("last_try"), 5))
    if reusable(cached):
        return cached
    with store.lock("places", pid):
        cached = store.read("places", pid, {}) or {}
        if reusable(cached):
            return cached
        try:
            snap = get_provider(place.get("provider", "dtek")).fetch(place, s)
        except Exception as e:  # сайт, сеть, ПК для браузера недоступны — остаётся прошлый график
            cached["fails"] = int(cached.get("fails", 0)) + 1
            cached["last_error"] = f"{now():%Y-%m-%d %H:%M} {' '.join(str(e).split())}"[:300]
            cached["last_try"] = now().isoformat(timespec="seconds")
            store.write("places", pid, cached)
            return cached
        days = {**(cached.get("days") or {}), **snap.get("days", {})}
        cut = (now() - timedelta(days=KEEP_DAYS)).strftime("%Y-%m-%d")
        data = {**snap, "days": {k: v for k, v in sorted(days.items()) if k >= cut},
                "checked": now().isoformat(timespec="seconds"), "fails": 0}
        store.write("places", pid, data)
        return data


def place_report(s: dict, store: Store, place: dict, day: str | None = None, refresh=False) -> dict:
    data = refresh_place(s, store, place, force=refresh)
    t = now()
    days = data.get("days") or {}
    out = {"place": place["id"], "label": place.get("label") or place["id"],
           "operator": data.get("source"), "group": data.get("group"),
           "checked": data.get("checked"), "site_updated": data.get("update")}
    if data.get("last_error") and data.get("fails"):
        out["warning"] = (f"последняя попытка обновить не удалась ({data['last_error']}); " +
                          (f"показан график от {data['checked']}" if data.get("checked") else "графика ещё не было"))
    if not days:
        out["error"] = "графика нет: сайт ещё ни разу не ответил"
        return out
    want = []
    if day in (None, "", "today", "сегодня"):
        want = [t.strftime("%Y-%m-%d"), (t + timedelta(days=1)).strftime("%Y-%m-%d")]
    elif day in ("tomorrow", "завтра"):
        want = [(t + timedelta(days=1)).strftime("%Y-%m-%d")]
    elif day == "all":
        want = sorted(days)
    else:
        want = [day]
    out["days"] = {d: (describe(days[d]) if d in days else "графика на этот день пока нет") for d in want}
    nxt = [o for o in outages_ahead(days, t) if o[0] > t]
    cur_sched = [o for o in outages_ahead(days, t) if o[0] <= t]
    out["by_schedule_now"] = {"on": "свет есть", "off": "отключение", "maybe": "возможно отключение", None: "нет данных"}[state_at(days, t)]
    if cur_sched:
        a, b, _ = cur_sched[0]
        out["current_by_schedule"] = _fmt_span(a, b, t)
    if nxt:
        a, b, _ = nxt[0]
        out["next_outage"] = _fmt_span(a, b, t)
        out["next_outage_in_minutes"] = int((a - t).total_seconds() // 60)
    else:
        out["next_outage"] = "в известном графике больше отключений нет"
    if data.get("current"):
        out["site_reports_outage"] = data["current"]
    return out


# ---------- инвертор ----------

def read_inverter(s: dict, store: Store, inv: dict, force=False) -> dict:
    iid = inv["id"]
    cached = store.read("inverters", iid, {}) or {}
    minutes = int(s.get("inverter_cache_minutes") or 5)
    def reusable(data):
        return not force and (_recent(data.get("checked"), minutes) or _recent(data.get("last_try"), minutes))
    if reusable(cached):
        return cached
    with store.lock("inverters", iid):
        cached = store.read("inverters", iid, {}) or {}
        if reusable(cached):
            return cached
        try:
            reading = get_adapter(inv.get("adapter", "ssh_text")).read(inv, s)
        except Exception as e:
            cached["fails"] = int(cached.get("fails", 0)) + 1
            cached["last_error"] = f"{now():%Y-%m-%d %H:%M} {' '.join(str(e).split())}"[:300]
            cached["last_try"] = now().isoformat(timespec="seconds")
            store.write("inverters", iid, cached)
            return cached
        data = {"reading": reading, "checked": now().isoformat(timespec="seconds"), "fails": 0}
        store.write("inverters", iid, data)
        return data


def inverter_report(s: dict, store: Store, inv: dict, refresh=False) -> dict:
    d = read_inverter(s, store, inv, force=refresh)
    out = {"inverter": inv["id"], "label": inv.get("label") or inv["id"], "checked": d.get("checked")}
    if d.get("reading"):
        out["reading"] = d["reading"]
    if d.get("fails"):
        out["warning"] = (f"инвертор не ответил ({d.get('last_error')}); " +
                          (f"последнее показание от {d['checked']}" if d.get("checked") else "показаний ещё не было"))
    return out


# ---------- уведомления (работают только при notify: true) ----------

def _day_word(day: str, t: datetime) -> str:
    d = (date.fromisoformat(day) - t.date()).days
    return {0: "сегодня", 1: "завтра"}.get(d, day)


def in_quiet(s: dict, t: datetime) -> bool:
    """Тихие часы вида "23:00-07:00": ночью не будим (график копится до утра)."""
    try:
        a, b = [x.strip() for x in str(s.get("quiet_hours") or "").split("-")]
        ha, hb = (int(a[:2]) * 60 + int(a[3:5])), (int(b[:2]) * 60 + int(b[3:5]))
    except Exception:
        return False
    m = t.hour * 60 + t.minute
    return (ha <= m < hb) if ha < hb else (m >= ha or m < hb)


def notify_messages(s: dict, store: Store, profile: str) -> list:
    """Тексты для одного человека: изменения графика, отключение по данным сайта, предупреждение заранее,
    тревоги инвертора. Первый запуск только запоминает, ничего не шлёт."""
    if not s.get("notify"):
        return []
    t = now()
    msgs = []
    warn = int(s.get("warn_minutes") or 30)
    quiet = in_quiet(s, t)
    for place in places(s, None, profile):
        data = refresh_place(s, store, place)
        days = data.get("days") or {}
        key = f"{profile}--{place['id']}"
        with store.lock("notify", key):
            seen = store.read("notify", key)
            first = seen is None
            seen = seen or {"days": {}, "current": None, "warned": []}
            label = place.get("label") or place["id"]
            for day in (t.strftime("%Y-%m-%d"), (t + timedelta(days=1)).strftime("%Y-%m-%d")):
                hs = days.get(day)
                old = seen["days"].get(day)
                if hs and old != hs:
                    # пишем только если сдвинулись сами отключения; «возможно» и мелочи — молча
                    if first or (old and intervals(old, "off") == intervals(hs, "off")):
                        seen["days"][day] = hs
                    elif not quiet:  # ночью не отмечаем — утром придёт итог
                        verb = "изменился график" if old else "график"
                        msgs.append(f"📅 {label}: {verb} на {_day_word(day, t)} — {describe(hs)}")
                        seen["days"][day] = hs
            if data.get("current") != seen.get("current"):
                if not first and not quiet:
                    c = data.get("current")
                    msgs.append(f"⚡ {label}: {c.get('type', 'отключение')} {c.get('start', '')}–{c.get('end', '')}".strip()
                                if c else f"💡 {label}: по данным сайта отключение по адресу закончилось")
                seen["current"] = data.get("current")
            for a, b, _ in outages_ahead(days, t):
                stamp = a.strftime("%Y-%m-%d %H:%M")
                if t < a <= t + timedelta(minutes=warn) and stamp not in seen["warned"]:
                    if not first and not quiet:
                        msgs.append(f"⏰ {label}: через {int((a - t).total_seconds() // 60)} мин отключение {_fmt_span(a, b, t)}")
                    seen["warned"].append(stamp)
            seen["warned"] = seen["warned"][-40:]
            seen["days"] = {k: v for k, v in seen["days"].items() if k >= t.strftime("%Y-%m-%d")}
            store.write("notify", key, seen)
    for inv in inverters(s, None, profile):
        msgs += _inverter_alerts(s, store, inv, profile)
    return msgs


def _inverter_alerts(s, store, inv, profile) -> list:
    al = {**DEFAULTS["inverter_alerts"], **(s.get("inverter_alerts") or {})}
    d = read_inverter(s, store, inv)  # кэш и пауза после отказа общие для всех профилей
    key = f"{profile}--inv-{inv['id']}"
    with store.lock("notify", key):
        seen = store.read("notify", key)
        first = seen is None  # первый запуск только запоминает состояние
        seen = seen or {"episodes": {}, "bat_step": None}
        ep = seen["episodes"]
        label = inv.get("label") or inv["id"]
        msgs = []

        def episode(name, bad, text_bad, text_ok):
            was = ep.get(name, False)
            if bad and not was and text_bad:
                msgs.append(text_bad)
            elif not bad and was and text_ok:
                msgs.append(text_ok)
            ep[name] = bool(bad)

        # ПК с инвертором гаснет при отключении света — это не тревога; тревога, если по графику свет есть
        place = next(iter(places(s, inv.get("place"))), None) if inv.get("place") else None
        grid_by_schedule = state_at((store.read("places", place["id"], {}) or {}).get("days") or {}, now()) if place else None
        episode("nolink", int(d.get("fails") or 0) >= int(al["nolink_after"]) and grid_by_schedule in ("on", None),
                f"❓ {label}: не отвечает {d.get('fails')} раз подряд", f"✅ {label}: снова на связи")
        r = d.get("reading") if not d.get("fails") else None
        if r:
            on_bat = "батаре" in (r.get("mode") or "")
            episode("battery_mode", on_bat, None, None)  # про само отключение уже пишет график
            try:
                pct = float(r.get("bat_pct"))
            except (TypeError, ValueError):
                pct = None
            step = None
            if on_bat and pct is not None:
                for st in sorted(al["battery_steps"], reverse=True):
                    if pct <= st:
                        step = st
            if step is not None and (seen.get("bat_step") is None or step < seen["bat_step"]):
                if not in_quiet(s, now()) or step <= int(al.get("quiet_battery_step") or 20):
                    msgs.append(f"🪫 {label}: батарея {int(pct)}% (порог {step}%)")
            seen["bat_step"] = step

            def num(k):
                try:
                    return float(r.get(k))
                except (TypeError, ValueError):
                    return None
            gv = num("grid_v")
            episode("grid_bad", gv is not None and not on_bat and gv > 0 and (gv < al["grid_low"] or gv > al["grid_high"]),
                    f"⚠️ {label}: напряжение сети {gv} В", f"✅ {label}: напряжение сети в норме")
            tc = num("temp_c")
            episode("hot", tc is not None and tc >= al["temp_high"], f"🌡 {label}: радиатор {tc} °C", None)
            lp = num("load_pct")
            episode("load", lp is not None and lp >= al["load_high"], f"⚠️ {label}: нагрузка {int(lp)}% мощности" if lp is not None and lp >= al["load_high"] else None, None)
        store.write("notify", key, seen)
        if first:
            return []
        if in_quiet(s, now()):  # ночью — только низкий заряд батареи
            msgs = [m for m in msgs if m.startswith("🪫")]
        return msgs

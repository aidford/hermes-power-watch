"""power-watch — свет и инвертор как плагин Гермеса.

Инструменты: power_schedule, power_now, inverter_status. Команда в чате: /power.
Все адреса, люди, получатели и пороги — в настройках плагина (plugins.entries.power-watch.settings).
Уведомления выключены, пока в настройках notify: false; их рассылает run.py из крона Гермеса.
"""
import json
import logging

from . import core

logger = logging.getLogger(__name__)
_CTX = None


def _settings() -> dict:
    s = dict(core.DEFAULTS)
    if _CTX is not None:
        for k, v in core.DEFAULTS.items():
            try:
                val = _CTX.get_config(k, default=v)
            except Exception:
                val = v
            s[k] = v if val is None else val
    return s


def _store() -> core.Store:
    try:
        from plugins.plugin_storage import plugin_data_dir
        return core.Store(plugin_data_dir(core.PLUGIN_ID))
    except Exception:
        return core.Store(core.hermes_home() / "plugin-data" / core.PLUGIN_ID)


def _pick(items, query, kind):
    if not items:
        return None, {"error": f"{kind}: ничего не настроено" if not query else f"{kind} «{query}» не найден"}
    return items, None


def _profile(args):
    return (args.get("person") or "").strip().lower() or None


def power_schedule(args: dict, **kwargs) -> str:
    try:
        s = _settings()
        found, err = _pick(core.places(s, args.get("place"), _profile(args)), args.get("place"), "адрес")
        if err:
            err["places"] = [{"id": p.get("id"), "label": p.get("label")} for p in core.places(s)]
            return json.dumps(err, ensure_ascii=False)
        st = _store()
        return json.dumps({"places": [core.place_report(s, st, p, args.get("day"), bool(args.get("refresh")))
                                      for p in found]}, ensure_ascii=False)
    except Exception as e:
        logger.exception("power_schedule")
        return json.dumps({"error": f"power_schedule: {e}"}, ensure_ascii=False)


def power_now(args: dict, **kwargs) -> str:
    try:
        s = _settings()
        prof = _profile(args)
        found, err = _pick(core.places(s, args.get("place"), prof), args.get("place"), "адрес")
        if err:
            return json.dumps(err, ensure_ascii=False)
        st = _store()
        res = []
        for p in found:
            r = core.place_report(s, st, p, "today", bool(args.get("refresh")))
            r.pop("days", None)
            invs = [i for i in core.inverters(s, None, prof) if i.get("place") == p["id"]]
            if invs and args.get("with_inverter", True):
                r["inverters"] = [core.inverter_report(s, st, i) for i in invs]
            res.append(r)
        return json.dumps({"now": core.now().strftime("%Y-%m-%d %H:%M"), "places": res}, ensure_ascii=False)
    except Exception as e:
        logger.exception("power_now")
        return json.dumps({"error": f"power_now: {e}"}, ensure_ascii=False)


def inverter_status(args: dict, **kwargs) -> str:
    try:
        s = _settings()
        found, err = _pick(core.inverters(s, args.get("inverter"), _profile(args)), args.get("inverter"), "инвертор")
        if err:
            return json.dumps(err, ensure_ascii=False)
        st = _store()
        return json.dumps({"inverters": [core.inverter_report(s, st, i, bool(args.get("refresh"))) for i in found]},
                          ensure_ascii=False)
    except Exception as e:
        logger.exception("inverter_status")
        return json.dumps({"error": f"inverter_status: {e}"}, ensure_ascii=False)


_PLACE = {"type": "string", "description": "Адрес: id, город или часть названия из настроек. Пусто — все адреса."}
_PERSON = {"type": "string", "description": "Чьи адреса (профиль человека из настроек, например me). Пусто — все."}
_REFRESH = {"type": "boolean", "description": "Спросить сайт заново, даже если график свежий. Обычно не нужно."}

POWER_SCHEDULE = {
    "name": "power_schedule",
    "description": ("График отключений света по адресам из настроек (ДТЭК и другие операторы): когда нет света "
                    "сегодня, завтра или в указанный день, очередь, следующее отключение. Используй на вопросы "
                    "«когда отключат свет», «какой график на завтра», «во сколько дадут свет»."),
    "parameters": {"type": "object", "properties": {
        "place": _PLACE, "person": _PERSON,
        "day": {"type": "string", "description": "today (по умолчанию: сегодня и завтра), tomorrow, all или ГГГГ-ММ-ДД."},
        "refresh": _REFRESH}},
}
POWER_NOW = {
    "name": "power_now",
    "description": ("Что со светом сейчас по каждому адресу: по графику есть ли свет, идёт ли отключение по данным "
                    "сайта оператора, следующее отключение, и показания инвертора этого адреса (сеть, батарея). "
                    "Используй на «есть ли свет дома», «как там свет», «сколько осталось батареи»."),
    "parameters": {"type": "object", "properties": {
        "place": _PLACE, "person": _PERSON, "refresh": _REFRESH,
        "with_inverter": {"type": "boolean", "description": "Добавить показания инвертора адреса (по умолчанию да)."}}},
}
INVERTER_STATUS = {
    "name": "inverter_status",
    "description": ("Показания инвертора: режим (от сети или от батареи), напряжение сети, нагрузка, заряд и ток "
                    "батареи, солнце, температура. Читает инвертор напрямую, если прошлое показание старше нескольких минут."),
    "parameters": {"type": "object", "properties": {
        "inverter": {"type": "string", "description": "id или часть названия инвертора из настроек. Пусто — все."},
        "person": _PERSON, "refresh": {"type": "boolean", "description": "Прочитать заново, не из кэша."}}},
}


def _slash_power(raw: str = "") -> str:
    try:
        d = json.loads(power_now({"place": (raw or "").strip() or None}))
        if d.get("error"):
            return d["error"]
        lines = []
        for p in d["places"]:
            line = f"{p['label']}: {p.get('by_schedule_now', 'нет данных')}"
            if p.get("current_by_schedule"):
                line += f" ({p['current_by_schedule']})"
            if p.get("site_reports_outage"):
                c = p["site_reports_outage"]
                line += f"; сайт: {c.get('type')} {c.get('start')}–{c.get('end')}"
            line += f"; дальше: {p.get('next_outage')}"
            for inv in p.get("inverters", []):
                r = inv.get("reading") or {}
                if r:
                    line += f"\n  {inv['label']}: {r.get('mode')}, батарея {r.get('bat_pct')}%, нагрузка {r.get('load_w')} Вт"
                if inv.get("warning"):
                    line += f"\n  {inv['label']}: {inv['warning']}"
            if p.get("warning"):
                line += f"\n  {p['warning']}"
            lines.append(line)
        return "\n".join(lines)
    except Exception as e:
        return f"/power: {e}"


def register(ctx):
    global _CTX
    _CTX = ctx
    ctx.register_tool(name="power_schedule", toolset="power-watch", schema=POWER_SCHEDULE, handler=power_schedule)
    ctx.register_tool(name="power_now", toolset="power-watch", schema=POWER_NOW, handler=power_now)
    ctx.register_tool(name="inverter_status", toolset="power-watch", schema=INVERTER_STATUS, handler=inverter_status)
    try:
        ctx.register_command("power", _slash_power, description="Свет и инвертор сейчас (без модели)")
    except Exception:
        logger.debug("power-watch: register_command недоступен", exc_info=True)

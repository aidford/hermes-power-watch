#!/usr/bin/env python3
"""Запуск плагина power-watch вне Гермеса — для no_agent-крона Гермеса и для проверки.

  run.py notify --person me      тексты уведомлений этому человеку (stdout → доставка крона); пусто, если notify: false
  run.py show [адрес]            что со светом сейчас (как /power)
  run.py refresh [адрес]         обновить графики с сайтов
Настройки читаются из config.yaml (plugins.entries.power-watch.settings).
"""
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("power_watch", HERE / "__init__.py",
                                              submodule_search_locations=[str(HERE)])
pw = importlib.util.module_from_spec(spec)
sys.modules["power_watch"] = pw
spec.loader.exec_module(pw)
core = pw.core


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    s = core.settings_from_file()
    pw._settings = lambda: s
    store = core.Store(core.hermes_home() / "plugin-data" / core.PLUGIN_ID)
    pw._store = lambda: store
    cmd, rest = argv[0], argv[1:]
    if cmd == "notify":
        person = rest[rest.index("--person") + 1] if "--person" in rest else None
        if not person:
            print("нужен --person", file=sys.stderr)
            return 2
        for m in core.notify_messages(s, store, person):
            print(m)
        return 0
    if cmd == "show":
        print(pw._slash_power(" ".join(rest)))
        return 0
    if cmd == "refresh":
        for p in core.places(s, " ".join(rest) or None):
            d = core.refresh_place(s, store, p, force=True)
            print(p["id"], "ok" if not d.get("fails") else f"ошибка: {d.get('last_error')}",
                  "группа", d.get("group"), "дней", len(d.get("days") or {}))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Адаптеры операторов. Новый оператор (например Yasno) = модуль с fetch(place, settings) -> снимок:
{"source": "...", "group": "...", "days": {"ГГГГ-ММ-ДД": [48 значений on/off/maybe]}, "current": {...} | None, "update": "..."}
и строка в REGISTRY."""
from importlib import import_module

REGISTRY = {"dtek": ".dtek"}


def get_provider(name: str):
    if name not in REGISTRY:
        raise ValueError(f"неизвестный оператор «{name}»; есть: {', '.join(REGISTRY)}")
    return import_module(REGISTRY[name], __name__)

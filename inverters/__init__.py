"""Адаптеры инверторов. Новый тип = модуль с read(inverter, settings) -> dict показаний
{mode, grid_v, load_w, load_pct, bat_pct, bat_v, bat_dir, bat_a, pv_w, temp_c, warn} и строка в REGISTRY."""
from importlib import import_module

REGISTRY = {"ssh_text": ".ssh_text"}


def get_adapter(name: str):
    if name not in REGISTRY:
        raise ValueError(f"неизвестный адаптер инвертора «{name}»; есть: {', '.join(REGISTRY)}")
    return import_module(REGISTRY[name], __name__)

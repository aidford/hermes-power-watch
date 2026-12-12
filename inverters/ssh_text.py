"""Инвертор, который читается командой по ssh и отвечает текстом.

Настройки: ssh_host, command, format. Формат home-cli — вывод домашней утилиты `home inverter`
(строки «сеть: … В», «нагрузка: … Вт (…%)», «батарея: …%, … В, заряд/разряд … А», «солнце», «радиатор»).
"""
import os
import re
import subprocess


def _num(pattern, text):
    m = re.search(pattern, text)
    return m.group(1) if m else ""


def parse_home_cli(text: str) -> dict:
    row = {"mode": _num(r"\)\s+—\s+(.+)", text).strip(),
           "grid_v": _num(r"сеть:\s*([\d.]+)\s*В", text),
           "load_w": _num(r"нагрузка:\s*(\d+)\s*Вт", text),
           "load_pct": _num(r"нагрузка:\s*\d+\s*Вт\s*\((\d+)%", text),
           "bat_pct": _num(r"батарея:\s*(\d+)%", text),
           "bat_v": _num(r"батарея:\s*\d+%,\s*([\d.]+)\s*В", text),
           "bat_dir": "", "bat_a": "",
           "pv_w": _num(r"солнце:\s*(\d+)\s*Вт", text),
           "temp_c": _num(r"радиатор:\s*([\d.]+)", text),
           "warn": _num(r"предупреждения:\s*(.+)", text).strip()}
    m = re.search(r"батарея:[^\n]*?(заряд|разряд)\s*([\d.]+)\s*А", text)
    if m:
        row["bat_dir"], row["bat_a"] = m.group(1), m.group(2)
    return row


FORMATS = {"home-cli": parse_home_cli}


def read(inv: dict, settings: dict) -> dict:
    host, cmd = inv.get("ssh_host"), inv.get("command")
    if not host or not cmd:
        raise ValueError(f"у инвертора {inv.get('id')} нет ssh_host или command")
    fmt = FORMATS.get(inv.get("format", "home-cli"))
    if not fmt:
        raise ValueError(f"неизвестный формат {inv.get('format')}; есть: {', '.join(FORMATS)}")
    cfg = os.path.expanduser(settings.get("ssh_config") or "~/.ssh/config")
    out = subprocess.run(["ssh", "-F", cfg, "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", host, cmd],
                         capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
    if out.returncode or not out.stdout.strip():
        raise RuntimeError(f"{host}: код {out.returncode}: {(out.stderr or out.stdout)[-200:]}")
    row = fmt(out.stdout)
    if not row.get("mode") and not row.get("bat_pct"):
        raise RuntimeError("ответ инвертора не распознан")
    return row

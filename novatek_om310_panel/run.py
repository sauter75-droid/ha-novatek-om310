# -*- coding: utf-8 -*-
"""Точка входа веб-приложения Панель управления Новатек ОМ-310 для Home Assistant и автономного запуска."""

from __future__ import annotations
import argparse
import json
import os
from backend.server import run_panel_server


# Загрузка параметров подключения к брокеру MQTT контроллера Wiren Board из настроек аддона Home Assistant
def load_addon_options() -> dict:
    defaults = {
        "mqtt_host": os.environ.get("OM310_MQTT_HOST", "192.168.1.231"),
        "mqtt_port": int(os.environ.get("OM310_MQTT_PORT", "1883")),
        "mqtt_user": os.environ.get("OM310_MQTT_USER", ""),
        "mqtt_password": os.environ.get("OM310_MQTT_PASS", ""),
        "om_device_id": os.environ.get("OM310_DEVICE_ID", "novatek_om310_10"),
    }
    opt_path = "/data/options.json"
    if os.path.isfile(opt_path):
        try:
            with open(opt_path, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                for k in defaults:
                    if loaded.get(k) not in (None, ""):
                        defaults[k] = loaded[k]
        except Exception as exc:
            print(f"[ОМ-310 Панель] Ошибка чтения /data/options.json: {exc}", flush=True)
    return defaults


def main() -> None:
    parser = argparse.ArgumentParser(description="Веб-панель управления Новатек ОМ-310")
    parser.add_argument("--host", default="0.0.0.0", help="IP-адрес прослушивания HTTP")
    parser.add_argument("--port", type=int, default=8096, help="Порт веб-интерфейса")
    parser.add_argument("--mqtt-host", default="", help="Переопределение адреса MQTT-брокера Wiren Board")
    parser.add_argument("--mqtt-port", type=int, default=0, help="Переопределение порта MQTT-брокера")
    args = parser.parse_args()

    opts = load_addon_options()
    if args.mqtt_host:
        opts["mqtt_host"] = args.mqtt_host
    if args.mqtt_port:
        opts["mqtt_port"] = args.mqtt_port

    run_panel_server(host=args.host, port=args.port, options=opts)


if __name__ == "__main__":
    main()

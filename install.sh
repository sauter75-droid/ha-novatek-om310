#!/usr/bin/env bash
# Установка Панели управления Новатек ОМ-310 в Home Assistant с контроллера Wiren Board
set -e

REPO_TAR="https://codeload.github.com/sauter75-droid/ha-novatek-om310/tar.gz/refs/heads/main"
WORK_DIR="/tmp/ha_om310_install"
HA_IP="${1:-192.168.1.230}"
SMB_USER="${2:-homeassistant}"
SMB_PASS="${3:-}"

echo "1. Скачивание файлов Панели управления ОМ-310 с GitHub..."
rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR"
curl -fsSL "$REPO_TAR" | tar -xz -C "$WORK_DIR" --strip-components=1

echo "2. Автоматическая регистрация датчиков и уставок ОМ-310 в Home Assistant по MQTT Discovery..."
python3 - << 'PYEOF'
import json, subprocess

DEV = {
    "identifiers": ["wb_novatek_om310_10"],
    "name": "Ограничитель мощности Новатек ОМ-310",
    "manufacturer": "Новатек-Электро",
    "model": "ОМ-310 (Modbus ID 10)"
}
BASE = "/devices/novatek_om310_10/controls"

sensors = [
    ("active_power_total", "Активная мощность ввода", "W", "power", "measurement"),
    ("apparent_power_total", "Полная мощность ввода", "VA", "apparent_power", "measurement"),
    ("voltage_l1_n", "Напряжение со столба L1", "V", "voltage", "measurement"),
    ("voltage_l2_n", "Напряжение со столба L2", "V", "voltage", "measurement"),
    ("voltage_l3_n", "Напряжение со столба L3", "V", "voltage", "measurement"),
    ("current_l1", "Входной ток L1", "A", "current", "measurement"),
    ("current_l2", "Входной ток L2", "A", "current", "measurement"),
    ("current_l3", "Входной ток L3", "A", "current", "measurement"),
    ("frequency", "Частота на вводе", "Hz", "frequency", "measurement"),
    ("energy_l1", "Энергия ввода L1", "kWh", "energy", "total_increasing"),
    ("energy_l2", "Энергия ввода L2", "kWh", "energy", "total_increasing"),
    ("energy_l3", "Энергия ввода L3", "kWh", "energy", "total_increasing"),
]

binaries = [
    ("load_relay_closed", "Реле 1: KM1 Печь сауны", "power"),
    ("extra_relay_closed", "Реле 2: KM2 Кондиционеры", "power"),
    ("fault_present", "Авария ОМ-310", "problem"),
]

numbers = [
    ("set_pnn_kw", "Уставка Pnn: Выделенная мощность", 3, 30, 1, "kW"),
    ("set_p1f_pct", "Уставка P1F: Порог 1 ступени KM1 Сауна", 10, 200, 1, "%"),
    ("set_t1n_sec", "Уставка t1n: Задержка KM1 Сауна", 1, 300, 1, "s"),
    ("set_t1f_min", "Уставка t1F: Пауза KM1 Сауна", 0, 300, 1, "min"),
    ("set_p2f_pct", "Уставка P2F: Порог 2 ступени KM2 Кондиционеры", 10, 100, 1, "%"),
    ("set_t2n_sec", "Уставка t2n: Задержка KM2 Кондиционеры", 1, 300, 1, "s"),
    ("set_t2f_min", "Уставка t2F: Пауза KM2 Кондиционеры", 0, 300, 1, "min"),
    ("set_p2n_pct", "Уставка P2n: Порог возврата KM2", 10, 100, 1, "%"),
    ("set_rrs_mode", "Уставка rrS: Режим 2 реле (2=нагрузка)", 0, 4, 1, ""),
    ("set_rpn_mode", "Уставка rPn: Контроль фаз (1=сумма+20%)", 0, 2, 1, ""),
]

def pub(topic, payload):
    subprocess.run(["mosquitto_pub", "-r", "-t", topic, "-m", json.dumps(payload, ensure_ascii=False)], check=True)

for cid, title, unit, dclass, sclass in sensors:
    cfg = {
        "name": title,
        "unique_id": "om310_10_" + cid,
        "state_topic": f"{BASE}/{cid}",
        "unit_of_measurement": unit,
        "device_class": dclass,
        "state_class": sclass,
        "device": DEV,
    }
    pub(f"homeassistant/sensor/novatek_om310_10/{cid}/config", cfg)

for cid, title, dclass in binaries:
    cfg = {
        "name": title,
        "unique_id": "om310_10_" + cid,
        "state_topic": f"{BASE}/{cid}",
        "payload_on": "1",
        "payload_off": "0",
        "device_class": dclass,
        "device": DEV,
    }
    pub(f"homeassistant/binary_sensor/novatek_om310_10/{cid}/config", cfg)

for cid, title, mn, mx, st, unit in numbers:
    cfg = {
        "name": title,
        "unique_id": "om310_10_" + cid,
        "state_topic": f"{BASE}/{cid}",
        "command_topic": f"{BASE}/{cid}/on",
        "min": mn,
        "max": mx,
        "step": st,
        "mode": "box",
        "device": DEV,
    }
    if unit:
        cfg["unit_of_measurement"] = unit
    pub(f"homeassistant/number/novatek_om310_10/{cid}/config", cfg)

print("Устройство Ограничитель мощности Новатек ОМ-310 опубликовано в Home Assistant (MQTT).")
PYEOF

if [ -z "$SMB_PASS" ] && [ -r /dev/tty ]; then
    printf "3. Для копирования отдельного аддона на мини-ПК %s введите пароль Samba (или нажмите Enter, чтобы добавить через ссылку GitHub в Home Assistant): " "$HA_IP" > /dev/tty
    read -rs SMB_PASS < /dev/tty || true
    echo "" > /dev/tty
fi

if [ -n "$SMB_PASS" ]; then
    echo "Копирование аддона novatek_om310_panel на //$HA_IP/local_apps..."
    if ! command -v smbclient >/dev/null 2>&1; then
        apt-get update -qq && apt-get install -y -qq smbclient
    fi
    smbclient "//$HA_IP/local_apps" -U "${SMB_USER}%${SMB_PASS}" -c "mkdir novatek_om310_panel" >/dev/null 2>&1 || true
    smbclient "//$HA_IP/local_apps" -U "${SMB_USER}%${SMB_PASS}" -c "cd novatek_om310_panel; lcd $WORK_DIR/novatek_om310_panel; prompt OFF; recurse ON; mput *"
    echo "ГОТОВО: Аддон Панель управления ОМ-310 скопирован в local_apps на $HA_IP."
else
    echo "ГОТОВО: Датчики и уставки ОМ-310 уже добавлены в Home Assistant через MQTT."
    echo "Отдельное приложение также доступно в Home Assistant по ссылке репозитория: https://github.com/sauter75-droid/ha-novatek-om310"
fi

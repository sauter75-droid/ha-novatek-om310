# -*- coding: utf-8 -*-
"""HTTP-сервер и агрегатор состояния ограничителя мощности Новатек ОМ-310 и счетчика WB-MAP12E (после стабилизаторов)."""

from __future__ import annotations
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
import threading
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from .mqtt_client import PureMqttClient

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")

# Полное описание записываемых параметров ОМ-310: понятное название, простое пояснение и заводской термин из паспорта прибора
WRITABLE_SETTINGS_SPEC: Dict[str, Dict[str, Any]] = {
    "set_pnn_kw": {
        "reg": 153,
        "code": "Pnn",
        "title": "Выделенная мощность дома, кВт",
        "factory_name": "Номинальная активная мощность нагрузки",
        "min": 3,
        "max": 30,
        "hint": "Общий лимит мощности ввода со столба, от которого считаются проценты обеих ступеней (30 кВт).",
    },
    "set_rpn_mode": {
        "reg": 154,
        "code": "rPn",
        "title": "Как считать перегрузку по фазам",
        "factory_name": "Параметр расчета порогов срабатывания по мощности",
        "min": 0,
        "max": 2,
        "hint": "Режим 1 следит за общей мощностью 30 кВт и разрешает перекос одной фазы на 20%, чтобы не отключать линии зря.",
    },
    "set_rrs_mode": {
        "reg": 162,
        "code": "rrS",
        "title": "Назначение второго реле (контактор KM2 Кондиционеры)",
        "factory_name": "Режим работы функционального реле",
        "min": 0,
        "max": 4,
        "hint": "Чтобы контактор кондиционеров был включен и отключался только при перегрузке, должен стоять режим 2.",
    },
    "set_p1f_pct": {
        "reg": 155,
        "code": "P1F",
        "title": "Порог отключения 1-й ступени (KM1 Печь сауны), %",
        "factory_name": "Основной порог срабатывания по активной мощности",
        "min": 10,
        "max": 200,
        "hint": "При 95% от 30 кВт печь сауны временно отключится первой, когда нагрузка дома превысит 28,5 кВт.",
    },
    "set_t1n_sec": {
        "reg": 157,
        "code": "t1n",
        "title": "Задержка перед отключением сауны, сек",
        "factory_name": "Время до отключения реле нагрузки по основному порогу",
        "min": 1,
        "max": 300,
        "hint": "Сколько секунд перегрузка должна держаться подряд до отключения сауны (10 с пропускают пуск насосов).",
    },
    "set_t1f_min": {
        "reg": 158,
        "code": "t1F",
        "title": "Пауза до обратного включения сауны, мин",
        "factory_name": "Время отключенного состояния реле нагрузки по основному порогу",
        "min": 0,
        "max": 300,
        "hint": "Через сколько целых минут прибор снова подаст питание на печь сауны (рекомендуется 2 мин).",
    },
    "set_p2f_pct": {
        "reg": 156,
        "code": "P2F",
        "title": "Порог отключения 2-й ступени (KM2 Кондиционеры), %",
        "factory_name": "Дополнительный порог срабатывания по активной мощности",
        "min": 10,
        "max": 100,
        "hint": "При 100% (30,0 кВт) кондиционеры отключатся вторыми, только если отключения сауны не хватило.",
    },
    "set_t2n_sec": {
        "reg": 159,
        "code": "t2n",
        "title": "Задержка перед отключением кондиционеров, сек",
        "factory_name": "Время до отключения функционального реле по дополнительному порогу",
        "min": 1,
        "max": 300,
        "hint": "Ставится больше чем у сауны (20 с против 10 с), чтобы первой всегда успевала отключиться сауна.",
    },
    "set_t2f_min": {
        "reg": 160,
        "code": "t2F",
        "title": "Пауза до обратного включения кондиционеров, мин",
        "factory_name": "Время отключенного состояния функционального реле",
        "min": 0,
        "max": 300,
        "hint": "Пауза 3 минуты нужна компрессорам кондиционеров для выравнивания давления фреона перед повторным пуском.",
    },
    "set_p2n_pct": {
        "reg": 161,
        "code": "P2n",
        "title": "Снижение мощности для возврата кондиционеров, %",
        "factory_name": "Порог включения дополнительной нагрузки",
        "min": 10,
        "max": 100,
        "hint": "До какого уровня в процентах от 30 кВт должна упасть нагрузка дома для возврата по мощности (65% = 19,5 кВт).",
    },
    "set_r2r_mode": {
        "reg": 163,
        "code": "r2r",
        "title": "Условие обратного включения кондиционеров",
        "factory_name": "Режим включения функционального реле",
        "min": 0,
        "max": 2,
        "hint": "Режим 0 всегда выдерживает полную паузу 3 минуты для защиты компрессоров перед включением.",
    },
    "set_arr_enable": {
        "reg": 184,
        "code": "Arr",
        "title": "Автоматический возврат питания после перегрузки",
        "factory_name": "Разрешение автоматического повторного включения (АПВ)",
        "min": 0,
        "max": 1,
        "hint": "Когда включено (1), прибор сам возвращает сауну и кондиционеры в работу после спада нагрузки.",
    },
    "set_cci_mode": {
        "reg": 202,
        "code": "CCi",
        "title": "Проверка залипания контактора",
        "factory_name": "Контроль работоспособности пускателя (наличие токов при выключенном реле нагрузки)",
        "min": 0,
        "max": 2,
        "hint": "В этом щите реле отключает только сауну, а ток остального дома продолжает идти через прибор, поэтому проверка должна быть выключена (0).",
    },
    "set_dud_mode": {
        "reg": 201,
        "code": "dUd",
        "title": "Разрешение ручного отключения нагрузки по сети",
        "factory_name": "Дистанционное управление и отключение реле по интерфейсу",
        "min": 0,
        "max": 2,
        "hint": "В штатной работе выключено (0), чтобы никто случайно не погасил контактор удаленной командой.",
    },
    "cmd_load_enable": {
        "reg": 220,
        "code": "R_COMMAND",
        "title": "Ручная команда отключения или включения реле К1",
        "factory_name": "Регистр команд дистанционного управления нагрузкой",
        "min": 0,
        "max": 1,
        "hint": "Работает только если в соседнем поле включено разрешение ручного отключения по сети.",
    },
}

# Готовые выверенные профили уставок для ВРЩ (ввод 30 кВт)
PRESET_PROFILES: Dict[str, Dict[str, int]] = {
    "profile_30kw_standard": {
        "set_pnn_kw": 30,
        "set_rpn_mode": 1,
        "set_rrs_mode": 2,
        "set_p1f_pct": 95,
        "set_t1n_sec": 10,
        "set_t1f_min": 2,
        "set_p2f_pct": 100,
        "set_t2n_sec": 20,
        "set_t2f_min": 3,
        "set_p2n_pct": 65,
        "set_r2r_mode": 0,
        "set_arr_enable": 1,
        "set_cci_mode": 0,
    },
    "profile_30kw_sauna_priority": {
        "set_pnn_kw": 30,
        "set_rpn_mode": 1,
        "set_rrs_mode": 2,
        "set_p2f_pct": 95,
        "set_t2n_sec": 10,
        "set_t2f_min": 3,
        "set_p1f_pct": 100,
        "set_t1n_sec": 20,
        "set_t1f_min": 2,
        "set_p2n_pct": 65,
        "set_r2r_mode": 0,
        "set_arr_enable": 1,
        "set_cci_mode": 0,
    },
}


# Защитная коррекция 32-битных значений мощности, если на контроллере еще не перезапущен шаблон с little_endian
def _fix_om310_u32_power(val: Optional[float]) -> Optional[float]:
    if val is None:
        return None
    if val >= 655360.0:
        raw_units = int(round(val / 10.0))
        if (raw_units & 0xFFFF) == 0 and (raw_units >> 16) > 0:
            return float(((raw_units >> 16) & 0xFFFF) * 10)
    return val


# Защитная коррекция 32-битных счетчиков энергии ОМ-310 при перевернутом порядке слов
def _fix_om310_u32_energy(val: Optional[float]) -> Optional[float]:
    if val is None:
        return None
    if val >= 6553600.0:
        raw_tenths = int(round(val * 10.0))
        lo_word = (raw_tenths >> 16) & 0xFFFF
        hi_word = raw_tenths & 0xFFFF
        if hi_word < 50:
            fixed_tenths = (hi_word << 16) | lo_word
            return round(fixed_tenths * 0.1, 1)
    return val


# Расшифровка битовых масок регистров аварий 241 и 242 Новатек ОМ-310 на русском языке
def decode_fault_bits(f1: int, f2: int) -> List[str]:
    reasons: List[str] = []
    f1_map = {
        0: "Превышение основного порога активной мощности (P1F)",
        1: "Превышение дополнительного порога активной мощности (P2F)",
        2: "Превышение порога реактивной мощности",
        3: "Срабатывание максимальной токовой защиты",
        4: "Ток утечки (замыкание на землю)",
        5: "Пониженное линейное напряжение на вводе",
        6: "Повышенное линейное напряжение на вводе",
        7: "Перекос линейных напряжений",
        8: "Нарушение чередования или обрыв фаз",
    }
    f2_map = {
        0: "Дистанционное отключение нагрузки по команде интерфейса",
        1: "Отключение нагрузки кнопкой с лицевой панели",
        2: "Неисправность силового контактора (ток при разомкнутом реле)",
        3: "Потеря связи по интерфейсу RS-485",
    }
    for bit, text in f1_map.items():
        if f1 & (1 << bit):
            reasons.append(text)
    for bit, text in f2_map.items():
        if f2 & (1 << bit):
            reasons.append(text)
    return reasons


class Om310StateStore:
    """Хранилище живых показаний ОМ-310 (до стабилизаторов), счетчика WB-MAP12E (после стабилизаторов) и входов HVD-16."""

    def __init__(self, options: Dict[str, Any]) -> None:
        self._lock = threading.Lock()
        self.om_device_id: str = str(options.get("om_device_id") or "novatek_om310_10").strip()
        self.om_controls: Dict[str, str] = {}
        self.map75_norm: Dict[str, str] = {}
        self.map75_raw: Dict[str, str] = {}
        self.gpio_ext: Dict[str, str] = {}
        self.om_last_ts: int = 0
        self.map_last_ts: int = 0
        self.last_write_info: Dict[str, Any] = {}

        topics = [
            f"/devices/{self.om_device_id}/controls/+",
            "/devices/wb-map12e_75_energodom/controls/+",
            "/devices/wb-map12e_75/controls/+",
            "/devices/wb-gpio/controls/EXT4_IN13",
            "/devices/wb-gpio/controls/EXT4_IN14",
            "/devices/wb-gpio/controls/EXT4_IN15",
        ]
        self.mqtt = PureMqttClient(topics=topics, on_message=self._on_mqtt_message)
        self.mqtt.configure(
            host=str(options.get("mqtt_host") or "192.168.1.231"),
            port=int(options.get("mqtt_port") or 1883),
            username=str(options.get("mqtt_user") or ""),
            password=str(options.get("mqtt_password") or ""),
        )

    # Запуск фонового клиента MQTT
    def start(self) -> None:
        self.mqtt.start()

    # Остановка фонового клиента MQTT
    def stop(self) -> None:
        self.mqtt.stop()

    # Обработка входящих сообщений из MQTT-брокера контроллера Wiren Board
    def _on_mqtt_message(self, topic: str, value: str) -> None:
        parts = topic.strip("/").split("/")
        if len(parts) != 4 or parts[0] != "devices" or parts[2] != "controls":
            return
        dev_id, ctrl = parts[1], parts[3]
        now = int(time.time())
        with self._lock:
            if dev_id == self.om_device_id:
                self.om_controls[ctrl] = value
                self.om_last_ts = now
            elif dev_id == "wb-map12e_75_energodom":
                self.map75_norm[ctrl] = value
                self.map_last_ts = now
            elif dev_id == "wb-map12e_75":
                self.map75_raw[ctrl] = value
                self.map_last_ts = now
            elif dev_id == "wb-gpio" and ctrl in ("EXT4_IN13", "EXT4_IN14", "EXT4_IN15"):
                self.gpio_ext[ctrl] = value

    # Чтение числового значения из словаря контролов
    @staticmethod
    def _num(src: Dict[str, str], key: str) -> Optional[float]:
        raw = src.get(key)
        if raw is None or raw == "":
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    # Чтение целочисленного значения из словаря контролов
    @classmethod
    def _int(cls, src: Dict[str, str], key: str) -> Optional[int]:
        v = cls._num(src, key)
        return int(round(v)) if v is not None else None

    # Запись одной или нескольких уставок в ОМ-310 через топики /on драйвера wb-mqtt-serial
    def write_settings(self, values: Dict[str, Any]) -> Dict[str, Any]:
        if not values or not isinstance(values, dict):
            raise ValueError("Не переданы параметры для записи")

        validated: Dict[str, int] = {}
        for ctrl_name, raw_val in values.items():
            spec = WRITABLE_SETTINGS_SPEC.get(ctrl_name)
            if not spec:
                raise ValueError(f"Неизвестный параметр: {ctrl_name}")
            try:
                ival = int(round(float(raw_val)))
            except (TypeError, ValueError):
                raise ValueError(f"Некорректное число для {spec['code']}: {raw_val}")
            if ival < spec["min"] or ival > spec["max"]:
                raise ValueError(f"Значение {spec['code']} ({ival}) вне допустимого диапазона {spec['min']}..{spec['max']}")
            validated[ctrl_name] = ival

        # Проверяем, обновлен ли уже шаблон на контроллере (присутствуют ли каналы set_*)
        with self._lock:
            has_set_channels = any(k.startswith("set_") for k in self.om_controls)

        sent_count = 0
        for ctrl_name, ival in validated.items():
            topic = f"/devices/{self.om_device_id}/controls/{ctrl_name}/on"
            if self.mqtt.publish(topic, str(ival), retain=False, qos=1):
                sent_count += 1

        info = {
            "ts": int(time.time()),
            "sent_count": sent_count,
            "total_count": len(validated),
            "mqtt_connected": self.mqtt.connected,
            "template_ready": has_set_channels,
            "values": validated,
        }
        with self._lock:
            self.last_write_info = info
        return info

    # Применение готового профиля уставок под ВРЩ 30 кВт
    def apply_preset(self, preset_id: str) -> Dict[str, Any]:
        profile = PRESET_PROFILES.get(preset_id)
        if not profile:
            raise ValueError(f"Неизвестный профиль: {preset_id}")
        return self.write_settings(profile)

    # Сборка полного JSON-среза для веб-интерфейса панели
    def build_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            om = dict(self.om_controls)
            m_norm = dict(self.map75_norm)
            m_raw = dict(self.map75_raw)
            gpio = dict(self.gpio_ext)
            om_ts = self.om_last_ts
            map_ts = self.map_last_ts
            last_wr = dict(self.last_write_info)

        # Напряжения, токи и мощности ДО стабилизаторов (с ОМ-310)
        u_om = [self._num(om, f"voltage_l{i}_n") for i in (1, 2, 3)]
        u_line = [
            self._num(om, "voltage_l1_l2"),
            self._num(om, "voltage_l2_l3"),
            self._num(om, "voltage_l3_l1"),
        ]
        i_om = [self._num(om, f"current_l{i}") for i in (1, 2, 3)]
        pf_om = [self._num(om, f"power_factor_l{i}") for i in (1, 2, 3)]
        p_om_w = [_fix_om310_u32_power(self._num(om, f"active_power_l{i}")) for i in (1, 2, 3)]
        p_total_w = _fix_om310_u32_power(self._num(om, "active_power_total"))
        s_total_va = _fix_om310_u32_power(self._num(om, "apparent_power_total"))
        q_total_var = _fix_om310_u32_power(self._num(om, "reactive_power_total"))
        e_om_kwh = [_fix_om310_u32_energy(self._num(om, f"energy_l{i}")) for i in (1, 2, 3)]

        # Напряжения, токи и мощности ПОСЛЕ стабилизаторов (со счетчика WB-MAP12E, как в ЭнергоДом)
        m_src = m_norm if m_norm else m_raw
        u_after = [
            self._num(m_src, f"Urms L{i}") if self._num(m_src, f"Urms L{i}") is not None else self._num(m_raw, f"Urms L{i}")
            for i in (1, 2, 3)
        ]
        p_after_w = [
            self._num(m_src, f"Ch 1 P L{i}") if self._num(m_src, f"Ch 1 P L{i}") is not None else self._num(m_raw, f"Ch 1 P L{i}")
            for i in (1, 2, 3)
        ]
        i_after = [
            self._num(m_src, f"Ch 1 Irms L{i}") if self._num(m_src, f"Ch 1 Irms L{i}") is not None else self._num(m_raw, f"Ch 1 Irms L{i}")
            for i in (1, 2, 3)
        ]
        p_after_total_w = sum(x for x in p_after_w if x is not None) if any(x is not None for x in p_after_w) else None

        f1 = self._int(om, "fault_register_1") or 0
        f2 = self._int(om, "fault_register_2") or 0
        fault_present = bool(self._int(om, "fault_present"))
        load_relay = self._int(om, "load_relay_closed")
        extra_relay = self._int(om, "extra_relay_closed")
        rrs_status = self._int(om, "extra_relay_mode")
        rrs_setting = self._int(om, "set_rrs_mode")
        effective_rrs = rrs_setting if rrs_setting is not None else rrs_status

        pnn_kw = self._int(om, "set_pnn_kw") or 30
        p1f_pct = self._int(om, "set_p1f_pct")
        p2f_pct = self._int(om, "set_p2f_pct")

        current_settings: Dict[str, Optional[int]] = {
            k: self._int(om, k) for k in WRITABLE_SETTINGS_SPEC
        }
        template_has_settings = any(v is not None for v in current_settings.values())

        return {
            "server_ts": int(time.time()),
            "mqtt": self.mqtt.get_status(),
            "om_online": (om_ts > 0 and (int(time.time()) - om_ts) < 30),
            "om_last_ts": om_ts,
            "map_last_ts": map_ts,
            "template_has_settings": template_has_settings,
            "om": {
                "u_phase": u_om,
                "u_line": u_line,
                "i_phase": i_om,
                "i_zero": self._num(om, "zero_sequence_current"),
                "i_imbalance": self._num(om, "current_imbalance"),
                "pf_phase": pf_om,
                "p_phase_w": p_om_w,
                "p_total_w": p_total_w,
                "s_total_va": s_total_va,
                "q_total_var": q_total_var,
                "energy_kwh": e_om_kwh,
                "freq_hz": self._num(om, "frequency"),
                "time_to_trip_s": self._int(om, "time_to_trip"),
                "time_to_restart_s": self._int(om, "time_to_auto_restart"),
                "time_wait_min": self._int(om, "time_wait_after_overpower"),
                "status_raw": self._int(om, "om_status_raw"),
                "fault_present": fault_present,
                "fault_reg_1": f1,
                "fault_reg_2": f2,
                "fault_texts": decode_fault_bits(f1, f2),
                "load_relay_closed": load_relay,
                "extra_relay_closed": extra_relay,
                "auto_restart_expected": self._int(om, "auto_restart_expected"),
                "extra_relay_mode": effective_rrs,
                "fw_version": self._int(om, "fw_version"),
                "uptime_days": self._int(om, "uptime_days"),
                "pnn_kw": pnn_kw,
                "p1f_pct": p1f_pct,
                "p2f_pct": p2f_pct,
            },
            "after_stab": {
                "u_phase": u_after,
                "i_phase": i_after,
                "p_phase_w": p_after_w,
                "p_total_w": p_after_total_w,
                "freq_hz": self._num(m_src, "Frequency") or self._num(m_raw, "Frequency"),
            },
            "hvd_signals": {
                "km1_tripped_1": gpio.get("EXT4_IN13"),
                "km1_tripped_2": gpio.get("EXT4_IN14"),
                "km2_tripped": gpio.get("EXT4_IN15"),
            },
            "settings": current_settings,
            "settings_spec": WRITABLE_SETTINGS_SPEC,
            "last_write": last_wr,
        }


class PanelRequestHandler(BaseHTTPRequestHandler):
    """Обработчик HTTP-запросов веб-панели управления ОМ-310 (совместим с Home Assistant Ingress)."""

    store: Om310StateStore = None  # type: ignore

    # Отключение лишнего спама в журнал при каждом опросе страницы раз в 2 секунды
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    # Отправка JSON-ответа клиенту
    def _send_json(self, status: int, data: Dict[str, Any]) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    # Обработка GET-запросов (статика и API состояния)
    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        # Поддержка префикса Home Assistant Ingress (/api/hassio_ingress/<token>/...)
        if path.endswith("/api/state") or path == "/api/state":
            self._send_json(200, self.store.build_snapshot())
            return

        rel = "index.html"
        for name in ("styles.css", "app.js", "index.html"):
            if path.endswith("/" + name) or path == "/" + name:
                rel = name
                break

        file_path = os.path.join(STATIC_DIR, rel)
        if not os.path.isfile(file_path):
            self._send_json(404, {"ok": False, "error": "Файл не найден"})
            return

        ctype, _ = mimetypes.guess_type(file_path)
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript") or ctype.endswith("json"):
            ctype += "; charset=utf-8"

        with open(file_path, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    # Обработка POST-запросов записи уставок и применения профилей
    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"ok": False, "error": "Некорректный формат JSON"})
            return

        try:
            if path.endswith("/api/write") or path == "/api/write":
                vals = payload.get("values") or {}
                res = self.store.write_settings(vals)
                self._send_json(200, {"ok": True, "result": res})
                return
            if path.endswith("/api/preset") or path == "/api/preset":
                preset_id = str(payload.get("preset") or "")
                res = self.store.apply_preset(preset_id)
                self._send_json(200, {"ok": True, "result": res})
                return
            self._send_json(404, {"ok": False, "error": "Неизвестный адрес API"})
        except ValueError as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            self._send_json(500, {"ok": False, "error": f"Внутренняя ошибка: {exc}"})


# Запуск многопоточного веб-сервера панели управления ОМ-310
def run_panel_server(host: str, port: int, options: Dict[str, Any]) -> None:
    store = Om310StateStore(options)
    store.start()
    PanelRequestHandler.store = store
    httpd = ThreadingHTTPServer((host, port), PanelRequestHandler)
    print(
        f"[ОМ-310 Панель] Веб-интерфейс запущен на http://{host}:{port} "
        f"(MQTT: {options.get('mqtt_host')}:{options.get('mqtt_port')}, устройство: {store.om_device_id})",
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        store.stop()

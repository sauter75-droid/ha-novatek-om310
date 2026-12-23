# -*- coding: utf-8 -*-
"""Двусторонний клиент MQTT v3.1.1 на чистом Python без внешних библиотек для связи с Wiren Board."""

from __future__ import annotations
from collections import deque
import os
import socket
import struct
import threading
import time
from typing import Callable, Deque, Dict, Iterable, List, Optional, Tuple


# Кодирование длины пакета MQTT переменным числом байт
def _encode_varint(length: int) -> bytes:
    out = bytearray()
    while True:
        digit = length % 128
        length //= 128
        if length > 0:
            digit |= 0x80
        out.append(digit)
        if length == 0:
            break
    return bytes(out)


# Кодирование строки UTF-8 с двухбайтовым префиксом длины по стандарту MQTT
def _encode_utf8(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("!H", len(raw)) + raw


# Чтение ровно n байт из TCP-сокета с контролем обрыва соединения
def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("Соединение MQTT закрыто брокером")
        buf.extend(chunk)
    return bytes(buf)


# Чтение одного полного пакета MQTT (заголовок и полезная нагрузка)
def _read_packet(sock: socket.socket) -> Tuple[int, bytes]:
    first = _recv_exact(sock, 1)[0]
    multiplier = 1
    rem_len = 0
    while True:
        digit = _recv_exact(sock, 1)[0]
        rem_len += (digit & 127) * multiplier
        if (digit & 128) == 0:
            break
        multiplier *= 128
        if multiplier > 128 * 128 * 128:
            raise ValueError("Некорректное поле длины пакета MQTT")
    payload = _recv_exact(sock, rem_len) if rem_len > 0 else b""
    return first, payload


class PureMqttClient:
    """Потокобезопасный клиент MQTT 3.1.1 с подпиской на выбранные топики и публикацией команд записи."""

    def __init__(
        self,
        topics: List[str],
        on_message: Callable[[str, str], None],
        on_connect: Optional[Callable[[], None]] = None,
        client_id_prefix: str = "om310-panel",
    ) -> None:
        self.topics = list(topics)
        self.on_message = on_message
        self.on_connect = on_connect
        self.client_id = f"{client_id_prefix}-{os.getpid()}-{int(time.time()) % 10000}"

        self._stop_event = threading.Event()
        self._reconfig_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._send_lock = threading.Lock()
        self._sock: Optional[socket.socket] = None
        self._next_pkt_id: int = 10
        self._outbox: Deque[Tuple[str, str, bool, int]] = deque(maxlen=200)

        self.host: str = ""
        self.port: int = 1883
        self.username: str = ""
        self.password: str = ""
        self.enabled: bool = True
        self._anon_fallback: bool = False
        self._last_logged_error: str = ""

        self.connected: bool = False
        self.last_error: str = ""
        self.messages_received: int = 0
        self.messages_published: int = 0
        self.last_message_ts: int = 0
        self.connected_since_ts: int = 0

    # Настройка параметров подключения к брокеру контроллера Wiren Board
    def configure(
        self,
        host: str,
        port: int = 1883,
        username: str = "",
        password: str = "",
        extra_topics: Optional[Iterable[str]] = None,
    ) -> None:
        with self._lock:
            new_topics = list(self.topics)
            if extra_topics:
                for t in extra_topics:
                    if t and t not in new_topics:
                        new_topics.append(t)
            changed = (
                self.host != host.strip()
                or self.port != int(port)
                or self.username != username
                or self.password != password
                or new_topics != self.topics
            )
            self.host = host.strip()
            self.port = int(port)
            self.username = username
            self.password = password
            self.topics = new_topics
            if changed:
                self._anon_fallback = False
        if changed:
            self._reconfig_event.set()

    # Публикация нового значения уставки в топик /on контроллера Wiren Board
    def publish(self, topic: str, payload: str, retain: bool = False, qos: int = 1) -> bool:
        sock = self._sock
        if not self.connected or sock is None:
            with self._lock:
                self._outbox.append((topic, payload, retain, qos))
            return False
        try:
            pkt = self._build_publish_packet(topic, payload, retain=retain, qos=qos)
            with self._send_lock:
                sock.sendall(pkt)
            self.messages_published += 1
            return True
        except Exception:
            with self._lock:
                self._outbox.append((topic, payload, retain, qos))
            return False

    # Запуск фонового потока обмена с MQTT-брокером
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="om310-mqtt", daemon=True)
        self._thread.start()

    # Остановка фонового потока обмена
    def stop(self) -> None:
        self._stop_event.set()
        self._reconfig_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.5)

    # Текущий статус MQTT-подключения для отображения в верхней шапке панели
    def get_status(self) -> Dict[str, object]:
        return {
            "host": self.host,
            "port": self.port,
            "connected": self.connected,
            "last_error": self.last_error,
            "messages_received": self.messages_received,
            "messages_published": self.messages_published,
            "last_message_ts": self.last_message_ts,
        }

    # Генерация идентификатора пакета MQTT
    def _alloc_pkt_id(self) -> int:
        with self._lock:
            self._next_pkt_id = (self._next_pkt_id % 65000) + 1
            return self._next_pkt_id

    # Сборка пакета CONNECT
    def _build_connect_packet(self, keepalive: int = 25, force_anonymous: bool = False) -> bytes:
        var_header = _encode_utf8("MQTT") + bytes([0x04])
        flags = 0x02
        payload = _encode_utf8(self.client_id)
        if self.username and not force_anonymous:
            flags |= 0x80
            payload += _encode_utf8(self.username)
            if self.password:
                flags |= 0x40
                payload += _encode_utf8(self.password)
        var_header += bytes([flags]) + struct.pack("!H", keepalive)
        body = var_header + payload
        return bytes([0x10]) + _encode_varint(len(body)) + body

    # Сборка пакета SUBSCRIBE
    def _build_subscribe_packet(self, packet_id: int, topics: List[str]) -> bytes:
        body = struct.pack("!H", packet_id)
        for t in topics:
            body += _encode_utf8(t) + bytes([0x00])
        return bytes([0x82]) + _encode_varint(len(body)) + body

    # Сборка пакета PUBLISH
    def _build_publish_packet(self, topic: str, payload: str, retain: bool = False, qos: int = 0) -> bytes:
        flags = (0x01 if retain else 0x00) | ((qos & 0x03) << 1)
        first_byte = 0x30 | flags
        body = _encode_utf8(topic)
        if qos in (1, 2):
            body += struct.pack("!H", self._alloc_pkt_id())
        body += str(payload).encode("utf-8")
        return bytes([first_byte]) + _encode_varint(len(body)) + body

    # Отправка буферизованных команд после переподключения
    def _flush_outbox(self) -> None:
        while True:
            with self._lock:
                if not self._outbox or not self.connected or self._sock is None:
                    break
                topic, payload, retain, qos = self._outbox.popleft()
            self.publish(topic, payload, retain=retain, qos=qos)

    # Основной цикл чтения и поддержания связи с MQTT контроллера
    def _run_loop(self) -> None:
        backoff = 2.0
        while not self._stop_event.is_set():
            self._reconfig_event.clear()
            if not self.host:
                self.connected = False
                self.last_error = "Не задан IP-адрес контроллера Wiren Board"
                self._reconfig_event.wait(timeout=2.0)
                continue

            sock: Optional[socket.socket] = None
            try:
                keepalive = 25
                use_anon = self._anon_fallback or not bool(self.username)
                sock = socket.create_connection((self.host, self.port), timeout=4.0)
                sock.settimeout(2.0)
                with self._send_lock:
                    sock.sendall(self._build_connect_packet(keepalive=keepalive, force_anonymous=use_anon))

                hdr, connack = _read_packet(sock)
                if (hdr >> 4) != 2 or len(connack) < 2:
                    raise ConnectionError("Некорректный ответ CONNACK от MQTT")
                rc = connack[1]

                if rc in (4, 5) and self.username and not use_anon:
                    try:
                        sock.close()
                    except Exception:
                        pass
                    sock = socket.create_connection((self.host, self.port), timeout=4.0)
                    sock.settimeout(2.0)
                    with self._send_lock:
                        sock.sendall(self._build_connect_packet(keepalive=keepalive, force_anonymous=True))
                    hdr, connack = _read_packet(sock)
                    if (hdr >> 4) == 2 and len(connack) >= 2 and connack[1] == 0:
                        rc = 0
                        self._anon_fallback = True
                    elif (hdr >> 4) == 2 and len(connack) >= 2:
                        rc = connack[1]

                if rc != 0:
                    raise PermissionError(f"Брокер MQTT отклонил подключение (код {rc})")

                with self._lock:
                    sub_topics = list(self.topics)
                with self._send_lock:
                    sock.sendall(self._build_subscribe_packet(1, sub_topics))

                self._sock = sock
                self.connected = True
                self.connected_since_ts = int(time.time())
                self.last_error = ""
                self._last_logged_error = ""
                backoff = 2.0
                last_ping = time.time()
                print(f"[ОМ-310 Панель] MQTT подключен к {self.host}:{self.port}", flush=True)

                if self.on_connect:
                    try:
                        self.on_connect()
                    except Exception:
                        pass
                self._flush_outbox()

                while not self._stop_event.is_set() and not self._reconfig_event.is_set():
                    now = time.time()
                    if now - last_ping >= keepalive * 0.7:
                        with self._send_lock:
                            sock.sendall(b"\xC0\x00")
                        last_ping = now

                    try:
                        p_hdr, p_body = _read_packet(sock)
                    except socket.timeout:
                        continue

                    ptype = p_hdr >> 4
                    if ptype == 3:
                        qos = (p_hdr >> 1) & 0x03
                        if len(p_body) < 2:
                            continue
                        t_len = struct.unpack("!H", p_body[:2])[0]
                        idx = 2 + t_len
                        topic = p_body[2:idx].decode("utf-8", errors="replace")
                        pkt_id = None
                        if qos in (1, 2):
                            if len(p_body) < idx + 2:
                                continue
                            pkt_id = struct.unpack("!H", p_body[idx : idx + 2])[0]
                            idx += 2
                        value_str = p_body[idx:].decode("utf-8", errors="replace").strip()
                        if qos == 1 and pkt_id is not None:
                            with self._send_lock:
                                sock.sendall(b"\x40\x02" + struct.pack("!H", pkt_id))

                        self.messages_received += 1
                        self.last_message_ts = int(time.time())
                        try:
                            self.on_message(topic, value_str)
                        except Exception:
                            pass
            except Exception as exc:
                self.connected = False
                self._sock = None
                self.last_error = str(exc)
                if self.last_error != self._last_logged_error:
                    self._last_logged_error = self.last_error
                    print(f"[ОМ-310 Панель] Ошибка MQTT ({self.host}:{self.port}): {self.last_error}", flush=True)
                self._reconfig_event.wait(timeout=min(backoff, 15.0))
                backoff = min(backoff * 1.6, 15.0)
            finally:
                self.connected = False
                self._sock = None
                if sock is not None:
                    try:
                        with self._send_lock:
                            sock.sendall(b"\xE0\x00")
                    except Exception:
                        pass
                    try:
                        sock.close()
                    except Exception:
                        pass

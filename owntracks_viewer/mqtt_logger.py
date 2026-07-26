"""Tiny MQTT-over-TLS logger using only the Python standard library."""

from __future__ import annotations

import json
import os
import socket
import ssl
import struct
import time
from datetime import datetime, timezone

from . import config


def encode_remaining_length(length: int) -> bytes:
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


def encode_string(value: str) -> bytes:
    data = value.encode("utf-8")
    return struct.pack("!H", len(data)) + data


def read_exact(sock: ssl.SSLSocket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("Socket closed")
        data += chunk
    return data


def read_packet(sock: ssl.SSLSocket) -> tuple[int, bytes]:
    packet_type = read_exact(sock, 1)[0]
    multiplier = 1
    remaining_length = 0

    while True:
        digit = read_exact(sock, 1)[0]
        remaining_length += (digit & 127) * multiplier
        if (digit & 128) == 0:
            break
        multiplier *= 128

    return packet_type, read_exact(sock, remaining_length)


def send_connect(
    sock: ssl.SSLSocket,
    client_id: str,
    username: str,
    password: str,
    keepalive: int = 60,
) -> None:
    variable_header = (
        encode_string("MQTT")
        + bytes([4])
        + bytes([0xC2])
        + struct.pack("!H", keepalive)
    )
    payload = encode_string(client_id) + encode_string(username) + encode_string(password)
    packet_body = variable_header + payload
    sock.sendall(bytes([0x10]) + encode_remaining_length(len(packet_body)) + packet_body)

    packet_type, response = read_packet(sock)
    if packet_type != 0x20 or len(response) < 2:
        raise ConnectionError("Invalid CONNACK from broker")
    if response[1] != 0:
        raise ConnectionError(f"MQTT connect failed with return code {response[1]}")


def send_subscribe(sock: ssl.SSLSocket, topic: str, packet_id: int = 1) -> None:
    variable_header = struct.pack("!H", packet_id)
    payload = encode_string(topic) + bytes([0])
    packet_body = variable_header + payload
    sock.sendall(bytes([0x82]) + encode_remaining_length(len(packet_body)) + packet_body)

    packet_type, _response = read_packet(sock)
    if packet_type != 0x90:
        raise ConnectionError("Did not receive SUBACK")


def send_ping(sock: ssl.SSLSocket) -> None:
    sock.sendall(b"\xC0\x00")


def parse_publish(payload: bytes) -> tuple[str, bytes]:
    topic_length = struct.unpack("!H", payload[:2])[0]
    topic = payload[2 : 2 + topic_length].decode("utf-8", errors="replace")
    message = payload[2 + topic_length :]
    return topic, message


def log_message(topic: str, message: bytes, log_dir=None) -> None:
    log_dir = log_dir or config.LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    path = log_dir / now.strftime("%Y-%m-%d.jsonl")

    try:
        decoded_payload = message.decode("utf-8")
    except UnicodeDecodeError:
        decoded_payload = repr(message)

    record = {
        "received_at_utc": now.isoformat(),
        "topic": topic,
        "payload": decoded_payload,
    }

    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"[{record['received_at_utc']}] {topic} {decoded_payload}", flush=True)


def connect_and_loop(mqtt: config.MqttConfig, log_dir=None) -> None:
    raw_sock = socket.create_connection((mqtt.host, mqtt.port), timeout=30)

    context = ssl.create_default_context()
    sock = context.wrap_socket(raw_sock, server_hostname=mqtt.host)
    sock.settimeout(75)

    send_connect(
        sock,
        client_id=mqtt.client_id,
        username=mqtt.username,
        password=mqtt.password,
        keepalive=60,
    )
    send_subscribe(sock, mqtt.topic)
    print(f"Connected and subscribed to {mqtt.topic}", flush=True)

    last_packet_time = time.time()

    while True:
        try:
            packet_type, payload = read_packet(sock)
            last_packet_time = time.time()
            packet_kind = packet_type & 0xF0

            if packet_kind == 0x30:
                topic, message = parse_publish(payload)
                log_message(topic, message, log_dir)
            elif packet_kind == 0xD0:
                pass

        except socket.timeout:
            if time.time() - last_packet_time > 50:
                send_ping(sock)
                last_packet_time = time.time()


def main(settings: config.RuntimeSettings | None = None) -> None:
    settings = settings or config.legacy_runtime_settings()
    settings = config.ensure_runtime_dirs(settings)
    mqtt = config.load_mqtt_config()
    while True:
        try:
            connect_and_loop(mqtt, settings.paths.log_dir)
        except Exception as exc:
            print(f"Disconnected/error: {exc}. Reconnecting in 15 seconds...", flush=True)
            time.sleep(15)


if __name__ == "__main__":
    main()

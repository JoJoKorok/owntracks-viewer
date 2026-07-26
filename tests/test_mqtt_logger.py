"""Characterization tests for the dependency-free MQTT codec."""

from __future__ import annotations

import struct
import unittest

from owntracks_viewer import mqtt_logger


class FakeSocket:
    """Socket double that returns predetermined fragments."""

    def __init__(self, *chunks: bytes) -> None:
        self.chunks = list(chunks)
        self.requests: list[int] = []

    def recv(self, size: int) -> bytes:
        self.requests.append(size)
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if len(chunk) <= size:
            return chunk
        self.chunks.insert(0, chunk[size:])
        return chunk[:size]


class MqttEncodingTests(unittest.TestCase):
    def test_encodes_remaining_length_boundaries(self) -> None:
        cases = {
            0: b"\x00",
            127: b"\x7f",
            128: b"\x80\x01",
            16_383: b"\xff\x7f",
            16_384: b"\x80\x80\x01",
            2_097_151: b"\xff\xff\x7f",
        }

        for length, expected in cases.items():
            with self.subTest(length=length):
                self.assertEqual(mqtt_logger.encode_remaining_length(length), expected)

    def test_encodes_utf8_string_with_network_order_length(self) -> None:
        encoded = mqtt_logger.encode_string("café")

        self.assertEqual(encoded[:2], struct.pack("!H", 5))
        self.assertEqual(encoded[2:], "café".encode("utf-8"))


class MqttReadTests(unittest.TestCase):
    def test_read_exact_combines_fragmented_reads(self) -> None:
        sock = FakeSocket(b"a", b"bc", b"def")

        self.assertEqual(mqtt_logger.read_exact(sock, 6), b"abcdef")
        self.assertEqual(sock.requests, [6, 5, 3])

    def test_read_exact_raises_when_socket_closes(self) -> None:
        sock = FakeSocket(b"ab", b"")

        with self.assertRaisesRegex(ConnectionError, "Socket closed"):
            mqtt_logger.read_exact(sock, 3)

    def test_read_packet_decodes_multibyte_remaining_length(self) -> None:
        payload = b"x" * 130
        sock = FakeSocket(b"\x30", b"\x82", b"\x01", payload[:17], payload[17:])

        packet_type, decoded = mqtt_logger.read_packet(sock)

        self.assertEqual(packet_type, 0x30)
        self.assertEqual(decoded, payload)


class PublishParsingTests(unittest.TestCase):
    def test_extracts_topic_and_message(self) -> None:
        topic = "owntracks/alice/phone"
        message = b'{"_type":"location","lat":1,"lon":2}'
        payload = mqtt_logger.encode_string(topic) + message

        parsed_topic, parsed_message = mqtt_logger.parse_publish(payload)

        self.assertEqual(parsed_topic, topic)
        self.assertEqual(parsed_message, message)

    def test_replaces_invalid_utf8_in_topic(self) -> None:
        payload = struct.pack("!H", 2) + b"\xffx" + b"message"

        topic, message = mqtt_logger.parse_publish(payload)

        self.assertEqual(topic, "\ufffdx")
        self.assertEqual(message, b"message")

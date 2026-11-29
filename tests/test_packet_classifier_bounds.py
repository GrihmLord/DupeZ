"""Classifiers must not infer transport meaning from incomplete datagrams."""

from __future__ import annotations

import struct

import pytest

from app.firewall.extensions.godmode.classifier import (
    PacketClass,
    PacketClassifier as ExtensionClassifier,
)
from app.firewall.modules._packet_utils import PktClass, classify_packet
from app.firewall.packet_classifier import PacketCategory, PacketClassifier


def _udp_packet(*, options: bool = False) -> bytearray:
    ihl = 24 if options else 20
    packet = bytearray(ihl + 8 + 10)
    packet[0] = 0x40 | (ihl // 4)
    struct.pack_into("!H", packet, 2, len(packet))
    packet[9] = 17
    packet[12:20] = bytes((192, 0, 2, 10, 192, 0, 2, 20))
    struct.pack_into("!HHHH", packet, ihl, 2302, 50000, 18, 0)
    return packet


def _tcp_packet() -> bytearray:
    packet = bytearray(40)
    packet[0] = 0x45
    struct.pack_into("!H", packet, 2, len(packet))
    packet[9] = 6
    packet[32] = 0x50
    packet[33] = 0x02
    return packet


@pytest.fixture(params=("flow", "legacy", "extension"))
def classifier(request):
    if request.param == "flow":
        instance = PacketClassifier(enable_frequency=True, auto_calibrate=True)
        return instance.classify, PacketCategory.UNKNOWN, PacketCategory.KEEPALIVE
    if request.param == "legacy":
        return lambda packet: classify_packet(packet, is_target=True)[0], PktClass.OTHER, PktClass.KEEPALIVE
    return ExtensionClassifier().classify, PacketClass.UNKNOWN, PacketClass.KEEPALIVE_CANDIDATE


@pytest.mark.parametrize("case", (
    "ihl_below_minimum", "ihl_past_buffer", "total_below_header",
    "total_past_buffer", "first_fragment", "later_fragment",
    "udp_header_truncated", "udp_length_zero", "udp_length_below_header",
    "udp_length_past_datagram", "tcp_offset_below_header", "tcp_offset_past_datagram",
))
def test_incomplete_or_invalid_datagrams_have_no_transport_class(classifier, case):
    classify, unknown, _keepalive = classifier
    packet = _tcp_packet() if case.startswith("tcp_") else _udp_packet()
    if case == "ihl_below_minimum":
        packet[0] = 0x44
    elif case == "ihl_past_buffer":
        packet[0] = 0x4F
    elif case == "total_below_header":
        struct.pack_into("!H", packet, 2, 19)
    elif case == "total_past_buffer":
        struct.pack_into("!H", packet, 2, len(packet) + 1)
    elif case == "first_fragment":
        struct.pack_into("!H", packet, 6, 0x2000)
    elif case == "later_fragment":
        struct.pack_into("!H", packet, 6, 1)
    elif case == "udp_header_truncated":
        struct.pack_into("!H", packet, 2, 27)
    elif case == "udp_length_zero":
        struct.pack_into("!H", packet, 24, 0)
    elif case == "udp_length_below_header":
        struct.pack_into("!H", packet, 24, 7)
    elif case == "udp_length_past_datagram":
        struct.pack_into("!H", packet, 24, 19)
    elif case == "tcp_offset_below_header":
        packet[32] = 0x40
    elif case == "tcp_offset_past_datagram":
        packet[32] = 0xF0
    assert classify(packet) == unknown


@pytest.mark.parametrize("case", ("plain", "ip_options", "dont_fragment", "capture_trailer", "ip_padding"))
def test_valid_udp_payload_size_uses_declared_bounds(classifier, case):
    classify, _unknown, keepalive = classifier
    packet = _udp_packet(options=case == "ip_options")
    if case == "dont_fragment":
        struct.pack_into("!H", packet, 6, 0x4000)
    elif case in ("capture_trailer", "ip_padding"):
        packet.extend(bytes(1000))
        if case == "ip_padding":
            struct.pack_into("!H", packet, 2, len(packet))
    assert classify(packet) == keepalive


def test_invalid_udp_never_populates_flow_or_calibration_state():
    classifier = PacketClassifier(enable_frequency=True, auto_calibrate=True)
    packet = _udp_packet()
    struct.pack_into("!H", packet, 6, 1)
    assert classifier.classify(packet) is PacketCategory.UNKNOWN
    assert classifier.get_flow_count() == 0
    assert classifier._calibration_sizes == []
    assert classifier._port_flow_counts == {}

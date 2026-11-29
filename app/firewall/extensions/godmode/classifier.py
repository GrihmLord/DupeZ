"""Protocol-neutral packet classes used only for resilience cadence."""

from __future__ import annotations

from enum import Enum

from app.firewall.packet_headers import (
    ipv4_transport_bounds,
    tcp_header_length,
    udp_payload_length,
)

__all__ = ["PacketClass", "PacketClassifier"]


class PacketClass(str, Enum):
    CONTROL = "control"
    KEEPALIVE_CANDIDATE = "keepalive_candidate"
    DATA = "data"
    UNKNOWN = "unknown"


class PacketClassifier:
    """Classify by IPv4 protocol and payload size without game assumptions."""

    def classify(self, packet: bytearray) -> PacketClass:
        bounds = ipv4_transport_bounds(packet)
        if bounds is None:
            return PacketClass.UNKNOWN
        ihl, total_length = bounds
        protocol = packet[9]
        if protocol == 6:
            tcp_header = tcp_header_length(packet, ihl, total_length)
            if tcp_header is None:
                return PacketClass.UNKNOWN
            flags = packet[ihl + 13]
            payload_size = total_length - ihl - tcp_header
            # ACK-only packets and connection lifecycle flags are control.
            # TCP packets carrying application payload are data and must not
            # bypass the bounded phase merely because their protocol is TCP.
            if payload_size == 0 or flags & 0x07:  # FIN, SYN, or RST
                return PacketClass.CONTROL
            return PacketClass.DATA
        if protocol == 17:
            payload_size = udp_payload_length(packet, ihl, total_length)
            if payload_size is None:
                return PacketClass.UNKNOWN
            if payload_size <= 96:
                return PacketClass.KEEPALIVE_CANDIDATE
            return PacketClass.DATA
        return PacketClass.UNKNOWN

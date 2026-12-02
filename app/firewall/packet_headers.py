"""Read bounded transport headers for classification without changing packets.

These checks do not validate checksums, reassemble fragments, or decide whether
to forward traffic. Unsupported or incomplete datagrams have no classification
bounds; callers retain their existing UNKNOWN/OTHER policy.
"""

from __future__ import annotations

PacketBytes = bytes | bytearray | memoryview


def ipv4_transport_bounds(packet: PacketBytes) -> tuple[int, int] | None:
    """Return (IP header length, IP total length) for a complete IPv4 datagram.

    RFC 791 gives IHL in 32-bit words and total length in bytes. Both first
    fragments (MF set) and later fragments lack a complete transport datagram;
    neither is safe for payload-size classification without reassembly.
    Bytes after the declared IP length are outside this datagram.
    """
    if len(packet) < 20 or packet[0] >> 4 != 4:
        return None
    ihl = (packet[0] & 0x0F) * 4
    total_length = (packet[2] << 8) | packet[3]
    if ihl < 20 or total_length < ihl or total_length > len(packet):
        return None
    fragment = (packet[6] << 8) | packet[7]
    if fragment & 0x3FFF:  # MF or nonzero fragment offset; DF is allowed.
        return None
    return ihl, total_length


def udp_payload_length(packet: PacketBytes, ihl: int, total_length: int) -> int | None:
    """Read RFC 768's UDP length within validated IPv4 bounds."""
    if total_length < ihl + 8:
        return None
    udp_length = (packet[ihl + 4] << 8) | packet[ihl + 5]
    if udp_length < 8 or udp_length > total_length - ihl:
        return None
    return udp_length - 8


def tcp_header_length(packet: PacketBytes, ihl: int, total_length: int) -> int | None:
    """Read the TCP data offset within validated IPv4 bounds."""
    if total_length < ihl + 20:
        return None
    header_length = (packet[ihl + 12] >> 4) * 4
    if header_length < 20 or header_length > total_length - ihl:
        return None
    return header_length

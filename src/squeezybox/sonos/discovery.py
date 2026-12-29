"""Read-only Sonos discovery and topology.

Discovery never changes anything on the speakers: it uses SSDP multicast, optional
manually configured addresses, and a read-only network scan as a last resort.
"""

from __future__ import annotations

import logging

import soco
from soco import SoCo
from soco.discovery import scan_network

from .models import Room

log = logging.getLogger(__name__)


def discover_speakers(
    timeout: float, manual_ips: list[str], scan_timeout: float = 2.0
) -> list[SoCo]:
    """Find speakers. Blocking: call from a worker thread.

    ``manual_ips`` includes configured addresses and speakers remembered from earlier
    runs. The network scan is a fallback for networks where SSDP replies are blocked
    (for example by a host firewall); Wi-Fi needs a longer timeout than SoCo's default.
    """
    found: dict[str, SoCo] = {}
    try:
        for speaker in soco.discover(timeout=timeout) or set():
            found[speaker.ip_address] = speaker
        log.info("SSDP discovery found %d speaker(s)", len(found))
    except OSError as exc:
        log.warning("SSDP discovery failed: %s", exc)

    for ip in manual_ips:
        if ip in found:
            continue
        try:
            speaker = SoCo(ip)
            speaker.get_speaker_info(timeout=3)
            found[ip] = speaker
            log.info("Manual speaker %s responded", ip)
        except Exception as exc:  # unreachable or not a Sonos device
            log.warning("Manual speaker %s did not respond: %s", ip, exc)

    if not found:
        log.info("Nothing found by SSDP; trying a read-only network scan")
        try:
            speakers = scan_network(
                include_invisible=False, min_netmask=22, scan_timeout=scan_timeout
            )
            for speaker in speakers or []:
                found[speaker.ip_address] = speaker
        except Exception as exc:
            log.warning("Network scan failed: %s", exc)

    return list(found.values())


def read_topology(seed: SoCo) -> list[tuple[Room, SoCo]]:
    """Rooms and groups as one speaker sees them. Blocking: one network request."""
    rooms: list[tuple[Room, SoCo]] = []
    for group in seed.all_groups:
        coordinator = group.coordinator
        members = [m for m in group.members if m.is_visible]
        names = sorted(m.player_name for m in members)
        for member in members:
            room = Room(
                id=member.uid,
                name=member.player_name,
                ip=member.ip_address,
                group_id=group.uid,
                coordinator_id=coordinator.uid if coordinator else member.uid,
                group_names=names,
            )
            rooms.append((room, member))
    return rooms

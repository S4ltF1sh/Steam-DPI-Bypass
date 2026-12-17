"""DNS resolution (with DoH fallback) and TCP relay with TLS ClientHello splitting."""

import asyncio
import ipaddress
import json
import socket
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Optional, Tuple

# DNS-over-HTTPS JSON endpoints, addressed by IP so they never need the system
# resolver (which may be the poisoned one). Tried in order.
DOH_ENDPOINTS = (
    "https://1.1.1.1/dns-query",
    "https://1.0.0.1/dns-query",
    "https://8.8.8.8/resolve",
)
DOH_TIMEOUT_S = 5.0

_doh_cache: Dict[str, Tuple[str, float]] = {}


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _is_sinkhole(addr: str) -> bool:
    """True for answers a poisoned resolver returns instead of the real address."""
    ip = ipaddress.ip_address(addr.split("%", 1)[0])
    return ip.is_loopback or ip.is_unspecified


def _doh_lookup_ipv4(host: str) -> Optional[str]:
    """Resolve an A record over DNS-over-HTTPS (blocking; run in an executor)."""
    now = time.monotonic()
    cached = _doh_cache.get(host)
    if cached and cached[1] > now:
        return cached[0]

    query = urllib.parse.urlencode({"name": host, "type": "A"})
    for endpoint in DOH_ENDPOINTS:
        req = urllib.request.Request(
            f"{endpoint}?{query}", headers={"Accept": "application/dns-json"}
        )
        try:
            with urllib.request.urlopen(req, timeout=DOH_TIMEOUT_S) as resp:
                payload = json.load(resp)
        except Exception:
            continue
        for answer in payload.get("Answer", []):
            ip = str(answer.get("data", "")).strip()
            if answer.get("type") == 1 and _is_ip_literal(ip) and not _is_sinkhole(ip):
                ttl = max(30, min(int(answer.get("TTL", 60)), 300))
                _doh_cache[host] = (ip, now + ttl)
                return ip
    return None


async def resolve_ipv4_first(
    loop: asyncio.AbstractEventLoop, host: str, port: int
) -> Tuple[str, int]:
    """Resolve ``host`` to a connectable address, preferring IPv4.

    Answers that point at loopback/unspecified addresses (``127.0.0.1``, ``::1``,
    ``0.0.0.0``) are treated as DNS poisoning. If the system resolver returns only
    such answers, the A record is fetched over DNS-over-HTTPS instead, so users do
    not need to change their system DNS.

    Raises ``OSError`` when no usable address can be found.
    """
    if _is_ip_literal(host):
        return host, port

    candidates: List[str] = []
    try:
        infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        candidates = [info[4][0] for info in infos]
    except socket.gaierror:
        pass

    usable = [addr for addr in candidates if not _is_sinkhole(addr)]
    for addr in usable:
        if ":" not in addr:
            return addr, port
    if usable:
        return usable[0], port

    doh_ip = await loop.run_in_executor(None, _doh_lookup_ipv4, host)
    if doh_ip:
        return doh_ip, port

    raise OSError(
        f"cannot resolve {host}: system DNS returned {candidates or 'nothing'}"
    )


async def pipe(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    split_first_tls: bool = False,
    split_offset: int = 2,
    split_delay: float = 0.02,
) -> None:
    """Relay data from reader to writer.

    When ``split_first_tls`` is set, the first TLS ClientHello record is sent as
    two TCP segments so that stateless DPI cannot read the SNI.
    """
    first_chunk = True
    try:
        while True:
            data = await reader.read(65536)
            if not data:
                break
            if (
                first_chunk
                and split_first_tls
                and split_offset > 0
                and len(data) > split_offset
                and data[0] == 0x16
            ):
                writer.write(data[:split_offset])
                await writer.drain()
                if split_delay > 0:
                    await asyncio.sleep(split_delay)
                writer.write(data[split_offset:])
                await writer.drain()
            else:
                writer.write(data)
                await writer.drain()
            first_chunk = False
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError, OSError):
        pass
    finally:
        try:
            if writer.can_write_eof():
                writer.write_eof()
        except Exception:
            pass
        try:
            writer.close()
        except Exception:
            pass

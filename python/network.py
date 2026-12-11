"""DNS resolution and TCP stream relay with TLS ClientHello splitting."""

import asyncio
import socket
from typing import Tuple


async def resolve_ipv4_first(
    loop: asyncio.AbstractEventLoop, host: str, port: int
) -> Tuple[str, int]:
    """Resolve hostname preferring IPv4 and skipping loopback sinkholes like ::1."""
    try:
        infos = await loop.getaddrinfo(
            host, port, family=socket.AF_INET, type=socket.SOCK_STREAM
        )
        if infos:
            return infos[0][4][0], infos[0][4][1]
    except socket.gaierror:
        pass

    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for info in infos:
        addr = info[4][0]
        if addr not in ("::1", "127.0.0.1"):
            return addr, info[4][1]
    return host, port


async def pipe(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    split_first_tls: bool = False,
    split_offset: int = 2,
    split_delay: float = 0.002,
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
                and len(data) > split_offset
                and data[0] == 0x16
            ):
                writer.write(data[:split_offset])
                await writer.drain()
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
            writer.close()
        except Exception:
            pass

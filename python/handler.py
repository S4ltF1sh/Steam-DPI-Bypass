"""Client request handler for PAC, HTTPS CONNECT, and plain HTTP."""

import asyncio
import socket
import sys

from network import pipe, resolve_ipv4_first


async def handle_client(
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    split_offset: int,
    split_delay: float,
    pac_bytes: bytes,
    verbose: bool,
) -> None:
    """Handle PAC requests, HTTP CONNECT tunnels, and plain HTTP forwarding."""
    try:
        header_data = await asyncio.wait_for(
            client_reader.readuntil(b"\r\n\r\n"), timeout=10.0
        )
    except Exception:
        client_writer.close()
        return

    lines = header_data.split(b"\r\n")
    if not lines:
        client_writer.close()
        return

    parts = lines[0].decode("latin-1", errors="replace").split()
    if len(parts) < 3:
        client_writer.close()
        return

    method, target = parts[0].upper(), parts[1]
    loop = asyncio.get_running_loop()

    if method in ("GET", "HEAD") and target in ("/proxy.pac", "/wpad.dat"):
        resp = (
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/x-ns-proxy-autoconfig\r\n"
            b"Cache-Control: no-cache\r\n"
            + f"Content-Length: {len(pac_bytes)}\r\n".encode("ascii")
            + b"Connection: close\r\n\r\n"
            + (pac_bytes if method == "GET" else b"")
        )
        client_writer.write(resp)
        await client_writer.drain()
        client_writer.close()
        return

    if method == "CONNECT":
        if ":" in target:
            host, port_str = target.rsplit(":", 1)
            port = int(port_str)
        else:
            host, port = target, 443

        try:
            ip, port = await resolve_ipv4_first(loop, host, port)
            remote_reader, remote_writer = await asyncio.wait_for(
                asyncio.open_connection(ip, port), timeout=10.0
            )
            sock = remote_writer.get_extra_info("socket")
            if sock is not None:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception as exc:
            if verbose:
                print(f"[ERR] CONNECT {host}:{port} -> {exc}", file=sys.stderr)
            client_writer.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
            await client_writer.drain()
            client_writer.close()
            return

        if verbose:
            print(f"[CONNECT] {host}:{port} ({ip})")

        client_writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await client_writer.drain()

        t1 = asyncio.create_task(
            pipe(
                client_reader,
                remote_writer,
                split_first_tls=True,
                split_offset=split_offset,
                split_delay=split_delay,
            )
        )
        t2 = asyncio.create_task(pipe(remote_reader, client_writer))
        await asyncio.gather(t1, t2, return_exceptions=True)
        return

    if not target.startswith("http://"):
        client_writer.write(b"HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n")
        await client_writer.drain()
        client_writer.close()
        return

    rest = target[7:]
    host_port, _, path = rest.partition("/")
    path = "/" + path
    if ":" in host_port:
        host, port_str = host_port.rsplit(":", 1)
        port = int(port_str)
    else:
        host, port = host_port, 80

    remote_writer = None
    try:
        ip, port = await resolve_ipv4_first(loop, host, port)
        remote_reader, remote_writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port), timeout=10.0
        )
        rebuilt = f"{method} {path} HTTP/1.1\r\n".encode("latin-1") + b"\r\n".join(
            lines[1:]
        )
        remote_writer.write(rebuilt)
        await remote_writer.drain()
    except Exception:
        if remote_writer is not None:
            remote_writer.close()
        client_writer.write(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        await client_writer.drain()
        client_writer.close()
        return

    t1 = asyncio.create_task(pipe(client_reader, remote_writer))
    t2 = asyncio.create_task(pipe(remote_reader, client_writer))
    await asyncio.gather(t1, t2, return_exceptions=True)

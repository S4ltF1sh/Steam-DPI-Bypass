#!/usr/bin/env python3
"""Entry point for the Python DPI Bypass Proxy."""

import asyncio
import signal

from config import ProxyConfig, build_pac_script, load_domains, parse_args
from handler import handle_client


async def run_server(cfg: ProxyConfig, pac_bytes: bytes) -> None:
    """Start the proxy server and serve until SIGINT/SIGTERM."""
    server = await asyncio.start_server(
        lambda r, w: handle_client(
            r, w, cfg.split_offset, cfg.split_delay, pac_bytes, cfg.verbose
        ),
        host=cfg.host,
        port=cfg.port,
        backlog=256,
    )
    base_url = f"http://{cfg.host}:{cfg.port}"
    print(
        f"DPI Bypass Proxy listening on {base_url} "
        f"(PAC: {base_url}/proxy.pac, "
        f"split={cfg.split_offset}B, "
        f"delay={cfg.split_delay * 1000:.1f}ms)"
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    async with server:
        await stop_event.wait()


def main() -> None:
    """Parse CLI options, build the PAC script, and run the server."""
    cfg = parse_args()
    domains = load_domains(cfg.domains_path)
    pac_bytes = build_pac_script(f"{cfg.host}:{cfg.port}", domains, cfg.pac_all)
    try:
        asyncio.run(run_server(cfg, pac_bytes))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

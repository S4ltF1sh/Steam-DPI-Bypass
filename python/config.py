"""Configuration, domain loading, and PAC script generation."""

import argparse
import json
import os
from dataclasses import dataclass
from typing import List

DEFAULT_DOMAINS = [
    "steampowered.com",
    "steamcommunity.com",
    "steamstatic.com",
    "steamcontent.com",
    "steam-api.com",
    "steamgames.com",
    "valvesoftware.com",
    "akamaihd.net",
]


@dataclass(frozen=True)
class ProxyConfig:
    host: str
    port: int
    split_offset: int
    split_delay: float
    domains_path: str
    pac_all: bool
    verbose: bool


def default_domains_path() -> str:
    """Resolve domains.txt in current dir or parent project root."""
    script_dir = os.path.dirname(os.path.abspath(__file__))
    local_path = os.path.join(script_dir, "domains.txt")
    if os.path.isfile(local_path):
        return local_path
    return os.path.join(os.path.dirname(script_dir), "domains.txt")


def load_domains(domains_file: str) -> List[str]:
    """Load domain suffixes from domains_file, falling back to DEFAULT_DOMAINS."""
    if not os.path.isfile(domains_file):
        return list(DEFAULT_DOMAINS)
    domains: List[str] = []
    with open(domains_file, encoding="utf-8") as f:
        for line in f:
            line = line.strip().lower()
            if line and not line.startswith("#"):
                domains.append(line.lstrip("."))
    return domains or list(DEFAULT_DOMAINS)


def build_pac_script(proxy_addr: str, domains: List[str], pac_all: bool) -> bytes:
    """Generate a Proxy Auto-Config (PAC) script."""
    if pac_all:
        pac = f"""function FindProxyForURL(url, host) {{
  if (isPlainHostName(host) ||
      shExpMatch(host, "*.local") ||
      isInNet(dnsResolve(host), "10.0.0.0", "255.0.0.0") ||
      isInNet(dnsResolve(host), "172.16.0.0", "255.240.0.0") ||
      isInNet(dnsResolve(host), "192.168.0.0", "255.255.0.0") ||
      isInNet(dnsResolve(host), "127.0.0.0", "255.0.0.0")) {{
    return "DIRECT";
  }}
  return "PROXY {proxy_addr}; DIRECT";
}}
"""
        return pac.encode("utf-8")

    domains_json = json.dumps(domains)
    pac = f"""var DPI_DOMAINS = {domains_json};

function FindProxyForURL(url, host) {{
  host = host.toLowerCase();
  for (var i = 0; i < DPI_DOMAINS.length; i++) {{
    var d = DPI_DOMAINS[i];
    if (host === d || dnsDomainIs(host, "." + d)) {{
      return "PROXY {proxy_addr}; DIRECT";
    }}
  }}
  return "DIRECT";
}}
"""
    return pac.encode("utf-8")


def parse_args() -> ProxyConfig:
    """Parse CLI arguments into ProxyConfig."""
    parser = argparse.ArgumentParser(
        description=(
            "Local HTTP/HTTPS proxy + PAC server to bypass SNI-based DPI without a VPN."
        )
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8899, help="Bind port (default: 8899)"
    )
    parser.add_argument(
        "--split-offset",
        type=int,
        default=2,
        help="TLS ClientHello split byte offset (default: 2)",
    )
    parser.add_argument(
        "--split-delay",
        type=float,
        default=0.002,
        help="Delay in seconds between split segments (default: 0.002)",
    )
    parser.add_argument(
        "--domains", default=default_domains_path(), help="Path to domains.txt for PAC"
    )
    parser.add_argument(
        "--pac-all",
        action="store_true",
        help=(
            "Route all non-local traffic through proxy in PAC "
            "(default: only domains in domains.txt)"
        ),
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Log connections")
    args = parser.parse_args()
    return ProxyConfig(
        host=args.host,
        port=args.port,
        split_offset=args.split_offset,
        split_delay=args.split_delay,
        domains_path=args.domains,
        pac_all=args.pac_all,
        verbose=args.verbose,
    )

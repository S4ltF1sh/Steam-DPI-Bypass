# Steam DPI Bypass

![Python](https://img.shields.io/badge/Python-3.8%2B-3776AB?logo=python&logoColor=white)
![Kotlin](https://img.shields.io/badge/Kotlin-Script-7F52FF?logo=kotlin&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
![Platforms](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)

**Local, system-wide SNI-DPI bypass for Steam: no VPN, no admin rights, no kernel driver.**

A lightweight, zero-dependency local **HTTP/HTTPS `CONNECT` proxy + PAC server**, available in
both **Python** and **Kotlin Script (`.main.kts`)**. It defeats SNI-based Deep Packet Inspection
by splitting the first `TLS ClientHello` into two TCP segments (`2 bytes` + the rest, with
`TCP_NODELAY`). When the ISP's DNS sinkholes Steam domains, it resolves them over
DNS-over-HTTPS instead. A PAC file routes only Steam domains through it; everything else stays
direct.

> [!NOTE]
> **Verified on FPT Telecom (Vietnam):** `https://store.steampowered.com/` and
> `https://steamcommunity.com/` return `HTTP/1.1 200 OK` without a VPN or kernel drivers, and
> with the router's default DNS: **no need to change your DNS servers.**

## Table of Contents

- [Quick Start with an AI Assistant](#quick-start-with-an-ai-assistant)
- [Installation](#installation)
  - [Requirements](#requirements)
  - [Windows](#windows)
  - [macOS](#macos)
  - [Linux](#linux)
  - [Verify the Installation](#verify-the-installation)
- [Run Without Installing](#run-without-installing)
- [CLI Options](#cli-options)
- [Customizing Domains](#customizing-domains)
- [How It Works](#how-it-works)

---

## Quick Start with an AI Assistant

Open this repository in your AI coding assistant (Claude Code, Cursor, Antigravity, etc.) and
paste:

> Set up `steam-dpi-bypass` as an always-on background startup service for my OS using the
> scripts in `scripts/`, configure the system proxy PAC, and verify that
> `http://127.0.0.1:8899/proxy.pac` and `https://store.steampowered.com/` return `HTTP 200`.

The assistant will detect your OS (`windows`, `mac` or `linux`), check whether Python or Kotlin
is available, run the matching installer once, and verify connectivity.

---

## Installation

> [!IMPORTANT]
> The installers register a **persistent background service that starts automatically on every
> login/reboot** (Windows Scheduled Task, macOS `launchd` LaunchAgent, or Linux
> `systemd --user` service with auto-restart). **Run the installer once**; you do not need to
> start the proxy manually each time you use Steam or your browser.

### Requirements

One of the following runtimes:

| Engine           | Requirement                                     | Installer flag                       |
| ---------------- | ----------------------------------------------- | ------------------------------------ |
| Python (default) | Python 3.8+ (stdlib only)                       | -                                    |
| Kotlin           | `kotlin` or `kotlinc` on `PATH` (no build step) | `-Engine kotlin` / `--engine kotlin` |

### Windows

PowerShell, no Admin required:

```powershell
# Install startup task + System Proxy PAC
powershell -ExecutionPolicy Bypass -File .\scripts\windows\install-windows.ps1

# Uninstall startup task and remove System Proxy PAC
powershell -ExecutionPolicy Bypass -File .\scripts\windows\uninstall-windows.ps1
```

| Parameter     | Default  | Description                                             |
| ------------- | -------- | ------------------------------------------------------- |
| `-Port`       | `8899`   | Proxy / PAC port                                        |
| `-Engine`     | `python` | `python` or `kotlin`                                    |
| `-AllTraffic` | off      | Route all non-local traffic through the proxy           |
| `-NoStartup`  | off      | Start the proxy now without registering a startup task  |

### macOS

Uses a `launchd` LaunchAgent and the system Auto Proxy PAC:

```bash
chmod +x scripts/mac/*.sh

# Install LaunchAgent + Auto Proxy PAC
./scripts/mac/install-macos.sh

# Uninstall LaunchAgent and disable Auto Proxy PAC
./scripts/mac/uninstall-macos.sh
```

Logs are written to `/tmp/steam-dpi-bypass.log` and `/tmp/steam-dpi-bypass.err.log`.

### Linux

Uses a `systemd --user` service:

```bash
chmod +x scripts/linux/*.sh

# Install systemd user service
./scripts/linux/install-linux.sh

# Uninstall service
./scripts/linux/uninstall-linux.sh
```

Linux has no system-wide PAC switch, so point your browser/desktop proxy settings at
`http://127.0.0.1:8899/proxy.pac`, or export the proxy for CLI apps:

```bash
export http_proxy=http://127.0.0.1:8899 https_proxy=http://127.0.0.1:8899
```

The macOS and Linux installers accept the same options:

| Option          | Default  | Description                                   |
| --------------- | -------- | --------------------------------------------- |
| `--port`        | `8899`   | Proxy / PAC port                              |
| `--engine`      | `python` | `python` or `kotlin`                          |
| `--all-traffic` | off      | Route all non-local traffic through the proxy |

### Verify the Installation

Check both the PAC endpoint and Steam Store access (use `curl.exe` in Windows PowerShell):

```bash
curl -sI -m 5 http://127.0.0.1:8899/proxy.pac
curl -sI -m 10 --proxy http://127.0.0.1:8899 https://store.steampowered.com/
```

Expected output:

```text
# http://127.0.0.1:8899/proxy.pac
HTTP/1.1 200 OK
Content-Type: application/x-ns-proxy-autoconfig
...

# https://store.steampowered.com/ via proxy
HTTP/1.1 200 Connection Established

HTTP/1.1 200 OK
Server: nginx
Content-Type: text/html; charset=UTF-8
...
```

---

## Run Without Installing

To run the proxy only for the current terminal session:

```bash
# Python
python3 python/dpi_proxy.py

# Kotlin
kotlin kotlin/dpi_proxy.main.kts
# or
kotlinc -script kotlin/dpi_proxy.main.kts
```

> [!TIP]
> With `kotlinc -script`, pass options after `--`:
> `kotlinc -script kotlin/dpi_proxy.main.kts -- --port 8899 -v`

> [!WARNING]
> Kotlin caches compiled scripts and does not notice changes in imported `.main.kts` files. After
> updating this repository, **re-run the installer** (it clears the cache), or delete
> `main.kts.compiled.cache` (`%LOCALAPPDATA%` on Windows, `~/Library/Caches` on macOS,
> `~/.cache` on Linux) before running the script by hand.

## CLI Options

| Option            | Default                              | Description                                 |
| ----------------- | ------------------------------------ | ------------------------------------------- |
| `--host`          | `127.0.0.1`                          | Bind address                                |
| `--port`          | `8899`                               | Bind port                                   |
| `--split-offset`  | `2`                                  | Byte offset at which `ClientHello` is split |
| `--split-delay`   | `0.002`                              | Delay in seconds between the two segments   |
| `--domains`       | `./domains.txt` or `../domains.txt`  | Path to the domain list used by the PAC     |
| `--pac-all`       | off                                  | Route all non-local traffic in `/proxy.pac` |
| `-v`, `--verbose` | off                                  | Log active `CONNECT` requests               |

## Customizing Domains

Edit [`domains.txt`](domains.txt): one root domain per line (all subdomains match), `#` starts a
comment. Restart the background service afterwards.

```text
steampowered.com
steamcommunity.com
steamstatic.com
...
```

If the file is missing or empty, a built-in list of Steam/Valve/Akamai domains is used.

## How It Works

### Why Steam Is Blocked on FPT

#### 1. DNS sinkhole

The default DNS on FPT routers (`192.168.1.1`) answers Steam domains with loopback addresses:
`127.0.0.1` for `A` and `::1` for `AAAA`. Clients then try to connect to themselves and fail
immediately with `Connection refused`. Public resolvers such as Cloudflare return the real CDN
address.

```bash
dig +short @192.168.1.1 A store.steampowered.com     # Windows: nslookup store.steampowered.com 192.168.1.1
dig +short @192.168.1.1 AAAA store.steampowered.com
dig +short @1.1.1.1 A store.steampowered.com
```

```text
127.0.0.1        # Router/ISP DNS: sinkholed A record
::1              # Router/ISP DNS: sinkholed AAAA record
23.41.38.92      # Cloudflare 1.1.1.1: real Akamai CDN address
```

#### 2. Stateless SNI DPI (`TCP RST`)

Even with the real address (e.g. after switching DNS to `1.1.1.1`), the TCP handshake succeeds. The client then sends an unencrypted
`TLS ClientHello` containing the plaintext **Server Name Indication** (`store.steampowered.com`).
The ISP's DPI inspects this first payload and injects a forged `TCP RST`
(`Connection reset by peer`).

```bash
curl -vI -m 5 https://store.steampowered.com/
```

```text
*   Trying ::1:443...
* connect to ::1 port 443 failed: Connection refused
*   Trying 23.41.38.92:443...
* Connected to store.steampowered.com (23.41.38.92) port 443 (#0)
* TLSv1.3 (OUT), TLS handshake, Client hello (1):
* OpenSSL SSL_connect: Connection reset by peer in connection to store.steampowered.com:443
curl: (35) OpenSSL SSL_connect: Connection reset by peer in connection to store.steampowered.com:443
```

### How `dpi_proxy` Gets Around It

1. **Sinkhole-aware DNS with DoH fallback.** The proxy (not the browser or Steam) resolves target
   hosts, preferring IPv4 and ignoring sinkhole answers (`127.0.0.1`, `::1`, `0.0.0.0`). If the
   system DNS returns nothing else, it asks Cloudflare/Google over **DNS-over-HTTPS**
   (`https://1.1.1.1/dns-query`, `https://1.0.0.1/dns-query`, `https://8.8.8.8/resolve`),
   addressed by IP so the poisoned resolver is never involved. Answers are cached for their TTL.
2. **2-byte `ClientHello` split.** On HTTPS `CONNECT`, the proxy enables `TCP_NODELAY` and sends
   the first TLS record (`0x16`) as two segments: **2 bytes**, a **2 ms** pause (so the OS does
   not coalesce them), then the rest.
   - Stateless DPI only sees `16 03` in the first segment, cannot extract the SNI, and lets the
     connection through.
   - Steam/Akamai's normal TCP stack reassembles both segments into a valid `ClientHello` and
     completes the TLS handshake.
3. **Scoped routing via PAC.** `http://127.0.0.1:8899/proxy.pac` sends only the domains in
   `domains.txt` through the proxy; everything else goes `DIRECT`. If the proxy stops, clients
   fall back to `DIRECT` and internet access keeps working.
4. **Pure user space.** Only standard TCP sockets are used: no `WinDivert` (GoodbyeDPI) or
   fake-TTL packet injection, so there are no conflicts with anti-cheat, antivirus or NIC offload
   (TSO/LSO).

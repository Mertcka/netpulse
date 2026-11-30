"""Bounded ICMP and TCP checks for explicitly registered local addresses."""
from dataclasses import dataclass
from ipaddress import ip_address, ip_network
import os
import platform
import re
import socket
import subprocess
import time

NETWORKS = tuple(ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "fc00::/7", "::1/128"
))

def validate_address(value: str) -> str:
    if "%" in value:
        raise ValueError("Scoped addresses are not supported.")
    try:
        address = ip_address(value.strip())
    except ValueError as exc:
        raise ValueError("Enter a literal IPv4 or IPv6 address, not a hostname.") from exc
    if not any(address in network for network in NETWORKS):
        raise ValueError("Only private LAN and loopback addresses are allowed.")
    return str(address)

@dataclass(frozen=True)
class Result:
    status: str
    latency_ms: float | None
    detail: str

def ping(address: str) -> Result:
    validate_address(address)
    system = platform.system().lower()
    args = ["ping", "-n", "1", "-w", "1500", address] if system == "windows" else ["ping", "-c", "1", address]
    try:
        process = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=3,
                                 env={**os.environ, "LC_ALL": "C"}, check=False)
    except FileNotFoundError:
        return Result("error", None, "The operating system ping command is unavailable.")
    except subprocess.TimeoutExpired:
        return Result("down", None, "ICMP request timed out.")
    except OSError as exc:
        return Result("error", None, f"Unable to start ping: {type(exc).__name__}.")
    output = process.stdout + process.stderr
    # Windows can report success even for a destination-unreachable response.
    if re.search(r"unreachable|nicht erreichbar|request timed out|zeitüberschreitung|100% packet loss", output, re.I):
        return Result("down", None, "No ICMP reply.")
    if re.search(r"permission denied|operation not permitted|access denied", output, re.I):
        return Result("error", None, "ICMP permissions are unavailable.")
    if process.returncode != 0:
        # Unix ping exit status 1 commonly means no reply, 2 indicates a local error.
        return Result("down" if process.returncode == 1 else "error", None,
                      "No ICMP reply." if process.returncode == 1 else "Ping command failed.")
    match = re.search(r"(?:time|zeit)\s*([=<])\s*(\d+(?:[.,]\d+)?)\s*ms", output, re.I)
    latency = None
    if match:
        value = float(match.group(2).replace(",", "."))
        # Less-than measurements have no exact observed value.
        latency = value if match.group(1) == "=" else None
    return Result("up", latency, "ICMP reply received." if latency is not None else "ICMP reply; exact latency unavailable.")

def tcp(address: str, port: int) -> Result:
    validate_address(address)
    start = time.perf_counter()
    try:
        with socket.create_connection((address, port), timeout=2):
            elapsed = (time.perf_counter() - start) * 1000
            return Result("up", round(elapsed, 2), "TCP connection accepted.")
    except (TimeoutError, ConnectionRefusedError, ConnectionResetError) as exc:
        return Result("down", None, type(exc).__name__ + ".")
    except OSError as exc:
        return Result("down", None, f"TCP connection failed: {type(exc).__name__}.")

def check(device: dict) -> Result:
    return ping(device["address"]) if device["method"] == "icmp" else tcp(device["address"], device["port"])

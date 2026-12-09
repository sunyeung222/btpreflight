"""Axon endpoint probing: TCP connect + HTTP latency percentiles.

Miners publish an axon (ip:port) that validators query. A dead or slow
axon silently earns zero incentive; this probe catches that before the
epoch does. Works against any host:port, including localhost test axons.
"""
from __future__ import annotations

import socket
import time
import urllib.request


def probe_tcp(host: str, port: int, samples: int = 5,
              timeout: float = 3.0) -> dict:
    times, errors = [], []
    for _ in range(samples):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout):
                times.append((time.perf_counter() - t0) * 1000)
        except OSError as e:
            errors.append(str(e))
    return _summarize(f"tcp://{host}:{port}", times, errors, samples)


def probe_http(url: str, samples: int = 5, timeout: float = 5.0) -> dict:
    times, errors, statuses = [], [], []
    for _ in range(samples):
        t0 = time.perf_counter()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "btpreflight/0.1"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp.read(1024)
                statuses.append(resp.status)
            times.append((time.perf_counter() - t0) * 1000)
        except Exception as e:  # HTTPError still proves the axon answers
            code = getattr(e, "code", None)
            if code:
                statuses.append(code)
                times.append((time.perf_counter() - t0) * 1000)
            else:
                errors.append(str(e))
    out = _summarize(url, times, errors, samples)
    out["statuses"] = statuses
    return out


def _summarize(target: str, times: list, errors: list, samples: int) -> dict:
    times = sorted(times)
    def pct(p):
        return round(times[min(int(len(times) * p), len(times) - 1)], 1) if times else None
    verdict = "down"
    if times and not errors:
        verdict = "ok" if pct(0.95) < 1000 else "slow"
    elif times:
        verdict = "flaky"
    return {"target": target, "samples": samples, "ok": len(times),
            "errors": errors[:3], "p50_ms": pct(0.5), "p95_ms": pct(0.95),
            "verdict": verdict}

"""Data sources: live Subtensor JSON-RPC, taostats API, offline fixtures.

Read-only. Never creates a wallet, never signs, never submits a transaction.
"""
from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

from .model import Neuron, SubnetSnapshot

FINNEY_RPC = "https://entrypoint-finney.opentensor.ai"
TESTNET_RPC = "https://test.finney.opentensor.ai"
TAOSTATS_BASE = "https://api.taostats.io"


def _post_json(url: str, payload: dict, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "btpreflight/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def _get_json(url: str, headers: dict | None = None, timeout: float = 20.0) -> dict:
    req = urllib.request.Request(
        url, headers={"User-Agent": "btpreflight/0.1", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def rpc_call(method: str, params: list, endpoint: str = FINNEY_RPC):
    out = _post_json(endpoint, {"jsonrpc": "2.0", "id": 1,
                                "method": method, "params": params})
    if "error" in out:
        raise RuntimeError(f"RPC {method} error: {out['error']}")
    return out.get("result")


def chain_head(endpoint: str = FINNEY_RPC) -> dict:
    """Latest block header + finalization lag via public JSON-RPC."""
    header = rpc_call("chain_getHeader", [], endpoint)
    finalized_hash = rpc_call("chain_getFinalizedHead", [], endpoint)
    finalized = rpc_call("chain_getHeader", [finalized_hash], endpoint)
    head_num = int(header["number"], 16)
    fin_num = int(finalized["number"], 16)
    return {"head_block": head_num, "finalized_block": fin_num,
            "finalization_lag": head_num - fin_num,
            "parent_hash": header.get("parentHash", "")}


def rpc_latency(endpoint: str = FINNEY_RPC, samples: int = 5) -> dict:
    """Latency probe of a Subtensor RPC endpoint (system_health)."""
    times, errors = [], 0
    for _ in range(samples):
        t0 = time.perf_counter()
        try:
            rpc_call("system_health", [], endpoint)
            times.append((time.perf_counter() - t0) * 1000)
        except Exception:
            errors += 1
    times.sort()
    def pct(p):
        return round(times[min(int(len(times) * p), len(times) - 1)], 1) if times else None
    return {"endpoint": endpoint, "samples": samples, "errors": errors,
            "p50_ms": pct(0.5), "p95_ms": pct(0.95)}


def taostats_snapshot(netuid: int, api_key: str) -> SubnetSnapshot:
    """Metagraph snapshot from the taostats API (free key required).

    Endpoint per official docs: GET /api/metagraph/latest/v1?netuid=N
    (key in Authorization header, no Bearer prefix).
    """
    rows, page = [], 1
    while True:
        url = (f"{TAOSTATS_BASE}/api/metagraph/latest/v1"
               f"?netuid={netuid}&limit=200&page={page}")
        out = _get_json(url, headers={"Authorization": api_key})
        data = out.get("data", [])
        rows += data
        pag = out.get("pagination") or {}
        if not data or page >= int(pag.get("total_pages", 1)):
            break
        page += 1
    neurons = []
    for r in rows:
        neurons.append(Neuron(
            uid=int(r["uid"]),
            hotkey=(r.get("hotkey") or {}).get("ss58", ""),
            stake=float(r.get("total_alpha_stake") or 0),
            rank=float(r.get("rank") or 0), trust=float(r.get("trust") or 0),
            consensus=float(r.get("consensus") or 0),
            incentive=float(r.get("incentive") or 0),
            dividends=float(r.get("dividends") or 0),
            emission=float(r.get("emission") or 0),
            validator_permit=bool(r.get("validator_permit")),
            active=bool(r.get("active", True)),
            last_update_block=int(r.get("last_update") or 0),
            registered_block=int(r.get("registered_at_block") or 0),
        ))
    block = max((n.last_update_block for n in neurons), default=0)
    return SubnetSnapshot(netuid=netuid, block=block, neurons=neurons,
                          source="taostats",
                          fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


def fixture_snapshot(path: str | Path) -> SubnetSnapshot:
    """Load a clearly-labelled offline fixture (demo / CI use)."""
    raw = json.loads(Path(path).read_text())
    neurons = [Neuron(**n) for n in raw.pop("neurons", [])]
    snap = SubnetSnapshot(neurons=neurons, **raw)
    snap.source = "fixture"
    return snap


def snapshot_to_json(snap: SubnetSnapshot) -> dict:
    return {
        "netuid": snap.netuid, "block": snap.block, "tempo": snap.tempo,
        "immunity_period": snap.immunity_period, "max_uids": snap.max_uids,
        "source": snap.source, "fetched_at": snap.fetched_at,
        "neurons": [vars(n) for n in snap.neurons],
    }

"""Alert rules over snapshot diffs + optional webhook delivery."""
from __future__ import annotations

import json
import urllib.request

from .model import Finding, SubnetSnapshot, check_neuron, check_subnet


def diff_snapshots(old: SubnetSnapshot, new: SubnetSnapshot) -> list[Finding]:
    """Operator alerts between two snapshots of the same subnet."""
    out: list[Finding] = []
    old_by_uid = {n.uid: n for n in old.neurons}
    for n in new.neurons:
        o = old_by_uid.get(n.uid)
        if o is None:
            out.append(Finding("warn", "new-uid",
                               f"uid {n.uid} newly registered "
                               f"(hotkey {n.hotkey[:12]}…)", n.uid))
            continue
        if o.hotkey != n.hotkey:
            out.append(Finding("fail", "uid-replaced",
                               f"uid {n.uid} hotkey changed — previous neuron "
                               "was deregistered/pruned", n.uid))
        if o.emission > 0 and n.emission == 0:
            out.append(Finding("fail", "emission-lost",
                               f"uid {n.uid} emission dropped to zero", n.uid))
        elif o.emission > 0 and n.emission < o.emission * 0.5:
            out.append(Finding("warn", "emission-halved",
                               f"uid {n.uid} emission {o.emission:.4f} -> "
                               f"{n.emission:.4f} (>50% drop)", n.uid))
        if o.validator_permit and not n.validator_permit:
            out.append(Finding("fail", "permit-lost",
                               f"uid {n.uid} lost validator permit", n.uid))
        if o.axon_port and not n.axon_port:
            out.append(Finding("warn", "axon-gone",
                               f"uid {n.uid} axon endpoint disappeared", n.uid))
    for uid in old_by_uid:
        if uid not in {n.uid for n in new.neurons}:
            out.append(Finding("fail", "uid-gone",
                               f"uid {uid} no longer on subnet", uid))
    if not out:
        out.append(Finding("ok", "no-change", "no alert-worthy changes"))
    return out


def collect_alerts(snap: SubnetSnapshot, watch_uids: list[int] | None = None,
                   ) -> list[Finding]:
    findings = check_subnet(snap)
    targets = snap.neurons if watch_uids is None else \
        [n for n in snap.neurons if n.uid in watch_uids]
    for n in targets:
        findings += check_neuron(snap, n)
    return [f for f in findings if f.severity != "ok"] or \
        [Finding("ok", "healthy", "all checks pass")]


def send_webhook(url: str, findings: list[Finding], netuid: int) -> int:
    """POST findings as JSON (Slack/Discord-compatible 'text' field)."""
    lines = [f"[btpreflight] subnet {netuid}"]
    lines += [f"{f.severity.upper()} {f.code}: {f.message}" for f in findings]
    payload = {"text": "\n".join(lines),
               "findings": [vars(f) for f in findings], "netuid": netuid}
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json",
                 "User-Agent": "btpreflight/0.1"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status

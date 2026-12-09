"""Core data model + health scoring. Pure stdlib, no I/O."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Neuron:
    uid: int
    hotkey: str
    stake: float = 0.0            # alpha stake
    rank: float = 0.0
    trust: float = 0.0
    consensus: float = 0.0
    incentive: float = 0.0
    dividends: float = 0.0
    emission: float = 0.0         # alpha per epoch
    validator_permit: bool = False
    active: bool = True
    last_update_block: int = 0
    axon_ip: str = ""
    axon_port: int = 0
    registered_block: int = 0

    @property
    def role(self) -> str:
        return "validator" if self.validator_permit else "miner"


@dataclass
class SubnetSnapshot:
    netuid: int
    block: int
    tempo: int = 360              # blocks per epoch (subnet hyperparameter)
    immunity_period: int = 4096   # blocks (subnet hyperparameter)
    max_uids: int = 256
    neurons: list = field(default_factory=list)
    source: str = "fixture"       # "live-rpc" | "taostats" | "fixture"
    fetched_at: str = ""

    def validators(self):
        return [n for n in self.neurons if n.validator_permit]

    def miners(self):
        return [n for n in self.neurons if not n.validator_permit]


@dataclass
class Finding:
    severity: str   # "ok" | "warn" | "fail"
    code: str
    message: str
    uid: int | None = None


def immunity_remaining(snap: SubnetSnapshot, n: Neuron) -> int:
    """Blocks of immunity left; <=0 means deregistration-eligible."""
    return snap.immunity_period - (snap.block - n.registered_block)


def deregistration_risk(snap: SubnetSnapshot, n: Neuron) -> str:
    """Heuristic risk band for a miner being pruned.

    Bittensor prunes the lowest-incentive neuron past immunity when a new
    registration arrives on a full subnet. We rank miners by incentive and
    flag the bottom decile once immunity has expired.
    """
    if n.validator_permit:
        return "n/a (validator)"
    if immunity_remaining(snap, n) > 0:
        return "immune"
    miners = sorted(snap.miners(), key=lambda m: m.incentive)
    if not miners:
        return "unknown"
    rank_from_bottom = [m.uid for m in miners].index(n.uid)
    frac = rank_from_bottom / max(len(miners) - 1, 1)
    if len(snap.neurons) < snap.max_uids:
        return "low (subnet not full)"
    if frac <= 0.05:
        return "critical (bottom 5% incentive, subnet full)"
    if frac <= 0.15:
        return "high (bottom 15% incentive, subnet full)"
    if frac <= 0.35:
        return "medium"
    return "low"


def stale_epochs(snap: SubnetSnapshot, n: Neuron) -> float:
    """Epochs since the neuron last set weights / was updated."""
    if snap.tempo <= 0:
        return 0.0
    return max(snap.block - n.last_update_block, 0) / snap.tempo


def check_neuron(snap: SubnetSnapshot, n: Neuron) -> list[Finding]:
    out: list[Finding] = []
    if not n.active:
        out.append(Finding("fail", "inactive",
                           f"uid {n.uid} is marked inactive", n.uid))
    if n.axon_port == 0 or not n.axon_ip:
        sev = "fail" if not n.validator_permit else "warn"
        out.append(Finding(sev, "no-axon",
                           f"uid {n.uid} ({n.role}) publishes no axon endpoint; "
                           "validators cannot query it", n.uid))
    stale = stale_epochs(snap, n)
    if n.validator_permit and stale > 2:
        out.append(Finding("warn", "stale-weights",
                           f"validator uid {n.uid} last updated {stale:.1f} epochs ago; "
                           "weight-setting may be stalled", n.uid))
    imm = immunity_remaining(snap, n)
    if 0 < imm < snap.tempo:
        out.append(Finding("warn", "immunity-ending",
                           f"uid {n.uid} immunity ends in {imm} blocks "
                           f"(<1 epoch); deregistration risk starts then", n.uid))
    risk = deregistration_risk(snap, n)
    if risk.startswith("critical"):
        out.append(Finding("fail", "dereg-risk",
                           f"miner uid {n.uid}: {risk}", n.uid))
    elif risk.startswith("high"):
        out.append(Finding("warn", "dereg-risk",
                           f"miner uid {n.uid}: {risk}", n.uid))
    if n.emission == 0 and imm <= 0 and not n.validator_permit:
        out.append(Finding("warn", "zero-emission",
                           f"miner uid {n.uid} earns zero emission past immunity", n.uid))
    if not out:
        out.append(Finding("ok", "healthy", f"uid {n.uid} ({n.role}) passes checks", n.uid))
    return out


def check_subnet(snap: SubnetSnapshot) -> list[Finding]:
    out: list[Finding] = []
    vals = snap.validators()
    if len(vals) < 3:
        out.append(Finding("fail", "few-validators",
                           f"only {len(vals)} validators with permits; "
                           "consensus is fragile"))
    total_stake = sum(v.stake for v in vals)
    if total_stake > 0 and vals:
        top = max(vals, key=lambda v: v.stake)
        share = top.stake / total_stake
        if share > 0.5:
            out.append(Finding("warn", "stake-concentration",
                               f"validator uid {top.uid} holds {share:.0%} of "
                               "validator stake; single point of failure"))
    no_axon = [m for m in snap.miners() if m.axon_port == 0]
    if snap.miners() and len(no_axon) / len(snap.miners()) > 0.3:
        out.append(Finding("warn", "axon-coverage",
                           f"{len(no_axon)}/{len(snap.miners())} miners publish "
                           "no axon endpoint"))
    if len(snap.neurons) >= snap.max_uids:
        out.append(Finding("warn", "subnet-full",
                           f"subnet full ({len(snap.neurons)}/{snap.max_uids} uids); "
                           "new registrations prune the weakest miner"))
    if not out:
        out.append(Finding("ok", "healthy", "subnet-level checks pass"))
    return out


def health_score(snap: SubnetSnapshot) -> int:
    """0-100 operator-facing score from findings severity mix."""
    findings = check_subnet(snap)
    for n in snap.neurons:
        findings += [f for f in check_neuron(snap, n) if f.severity != "ok"]
    score = 100
    for f in findings:
        score -= {"fail": 12, "warn": 4}.get(f.severity, 0)
    return max(score, 0)

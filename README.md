# btpreflight — preflight checks for Bittensor subnet operators

Miners silently earn zero when their axon is down, their immunity expires
on a full subnet, or their incentive sits in the pruning zone. Validators
silently lose dividends when weight-setting stalls. **btpreflight** catches
those failure modes *before* the epoch does — a read-only, zero-dependency
Python CLI for subnet operators.

Built for the **2026 Bittensor Global Hackathon — Developer Tools &
Infrastructure track**.

## Safety model

Read-only by design: no wallet creation, no private keys, no signed
transactions. It only calls public read endpoints (Subtensor JSON-RPC,
taostats API) or local fixture files.

## Quickstart (offline demo, no keys, no network)

```bash
git clone <repo> && cd btpreflight
python3 -m btpreflight demo
python3 -m unittest discover -s tests   # 11 tests
```

The demo runs health checks on a clearly-labelled synthetic fixture,
probes a local test axon, and diffs two snapshots into alerts.

## Live usage

```bash
# Chain head + finalization lag from the public Finney RPC
python3 -m btpreflight chain

# Latency of the public Finney / testnet RPC endpoints
python3 -m btpreflight rpc-latency

# Health-check a subnet (free taostats API key: https://taostats.io)
export TAOSTATS_KEY=<your key>
python3 -m btpreflight check --netuid 1
python3 -m btpreflight watch --netuid 1 --uid 42 --webhook https://hooks.slack.com/...

# Snapshot now, diff later (cron-friendly; exit 1 on FAIL findings)
python3 -m btpreflight snapshot --netuid 1 --out snap-$(date +%F).json
python3 -m btpreflight diff snap-old.json snap-new.json --webhook <url>

# Probe your miner axon before validators do
python3 -m btpreflight probe 203.0.113.10:8091
python3 -m btpreflight probe http://203.0.113.10:8091/
```

## What it checks

| Check | Why it matters |
|---|---|
| `no-axon` | Miner publishes no axon endpoint → validators can't query it → zero incentive |
| `dereg-risk` | Bottom-incentive miner past immunity on a full subnet → next registration prunes it |
| `immunity-ending` | Immunity expires within one epoch |
| `zero-emission` | Earning nothing past immunity |
| `stale-weights` | Validator hasn't updated in >2 epochs → stalled weight-setting |
| `stake-concentration` | One validator holds >50% of validator stake |
| `few-validators`, `axon-coverage`, `subnet-full` | Subnet-level fragility |
| diff: `emission-lost/halved`, `permit-lost`, `uid-replaced`, `axon-gone` | Change alerts between snapshots |

Findings carry `ok/warn/fail` severities, a 0–100 health score, JSON
output (`--json`), webhook delivery (Slack/Discord-compatible), and
CI-friendly exit codes (0 ok, 1 FAIL findings, 2 network/usage error).

## Data sources

- **Subtensor JSON-RPC** (`entrypoint-finney.opentensor.ai`,
  `test.finney.opentensor.ai`): `chain_getHeader`, `chain_getFinalizedHead`,
  `system_health` — no key needed.
- **taostats API** (`api.taostats.io`, official explorer API):
  `GET /api/metagraph/latest/v1?netuid=N`, key in `Authorization` header.
- **Fixtures**: `fixtures/subnet1.json` is synthetic, labelled data for
  offline demo/CI only — never presented as live chain state.

## Layout

```
btpreflight/
  model.py    # neuron/subnet model, dereg-risk + health scoring (pure)
  sources.py  # RPC + taostats adapters, fixture loader
  probe.py    # axon TCP/HTTP latency probing (p50/p95, verdicts)
  alerts.py   # snapshot diffing, webhook delivery
  cli.py      # argparse CLI (chain/rpc-latency/check/watch/snapshot/diff/probe/demo)
tests/        # 11 unit tests, stdlib unittest
fixtures/     # labelled synthetic subnet snapshot
```

Python 3.10+, standard library only. MIT license.

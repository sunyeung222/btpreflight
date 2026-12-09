"""btpreflight CLI.

Examples:
  python -m btpreflight chain                 # live Finney head + lag
  python -m btpreflight rpc-latency           # probe public RPC endpoints
  python -m btpreflight check --fixture fixtures/subnet1.json
  python -m btpreflight check --netuid 1 --taostats-key $TAOSTATS_KEY
  python -m btpreflight watch --fixture fixtures/subnet1.json --uid 7
  python -m btpreflight probe 127.0.0.1 8091  # axon TCP probe
  python -m btpreflight diff old.json new.json
  python -m btpreflight demo                  # offline end-to-end demo
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .alerts import collect_alerts, diff_snapshots, send_webhook
from .model import health_score
from .probe import probe_http, probe_tcp
from .sources import (FINNEY_RPC, TESTNET_RPC, chain_head, fixture_snapshot,
                      rpc_latency, snapshot_to_json, taostats_snapshot)

ROOT = Path(__file__).resolve().parent.parent
ICON = {"ok": "OK  ", "warn": "WARN", "fail": "FAIL"}


def _load_snapshot(args):
    if getattr(args, "fixture", None):
        return fixture_snapshot(args.fixture)
    key = getattr(args, "taostats_key", None) or os.environ.get("TAOSTATS_KEY")
    if not key:
        sys.exit("need --fixture FILE or a taostats key "
                 "(--taostats-key / TAOSTATS_KEY env); free key at taostats.io")
    return taostats_snapshot(args.netuid, key)


def _print_findings(findings):
    for f in findings:
        print(f"[{ICON[f.severity]}] {f.code}: {f.message}")


def cmd_chain(args):
    print(json.dumps(chain_head(args.endpoint), indent=2))


def cmd_rpc_latency(args):
    for ep in (FINNEY_RPC, TESTNET_RPC):
        print(json.dumps(rpc_latency(ep, args.samples)))


def cmd_check(args):
    snap = _load_snapshot(args)
    print(f"subnet {snap.netuid} @ block {snap.block} "
          f"({len(snap.neurons)} neurons, {len(snap.validators())} validators, "
          f"source={snap.source})")
    print(f"health score: {health_score(snap)}/100")
    findings = collect_alerts(snap, args.uid)
    _print_findings(findings)
    if args.webhook:
        print("webhook status:", send_webhook(args.webhook, findings, snap.netuid))
    if args.json:
        print(json.dumps([vars(f) for f in findings], indent=2))
    return 1 if any(f.severity == "fail" for f in findings) else 0


def cmd_snapshot(args):
    snap = _load_snapshot(args)
    Path(args.out).write_text(json.dumps(snapshot_to_json(snap), indent=2))
    print(f"wrote {args.out} ({len(snap.neurons)} neurons, source={snap.source})")


def cmd_diff(args):
    old, new = fixture_snapshot(args.old), fixture_snapshot(args.new)
    findings = diff_snapshots(old, new)
    _print_findings(findings)
    if args.webhook:
        print("webhook status:", send_webhook(args.webhook, findings, new.netuid))
    return 1 if any(f.severity == "fail" for f in findings) else 0


def cmd_probe(args):
    if args.target.startswith("http"):
        print(json.dumps(probe_http(args.target, args.samples), indent=2))
    else:
        host, _, port = args.target.partition(":")
        print(json.dumps(probe_tcp(host, int(port or 8091), args.samples),
                         indent=2))


def cmd_demo(args):
    """Offline demo on the bundled fixture — no network, no keys."""
    fixture = ROOT / "fixtures" / "subnet1.json"
    snap = fixture_snapshot(fixture)
    print("== btpreflight offline demo (labelled fixture data) ==")
    print(f"subnet {snap.netuid} @ block {snap.block}, "
          f"{len(snap.neurons)} neurons, health {health_score(snap)}/100")
    _print_findings(collect_alerts(snap))
    print("\n-- axon probe against a local test server --")
    import http.server
    import threading
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0),
                                          http.server.SimpleHTTPRequestHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(json.dumps(probe_http(f"http://127.0.0.1:{srv.server_port}/", 5),
                     indent=2))
    srv.shutdown()
    print("\n-- snapshot diff alerts (fixture vs mutated copy) --")
    import copy
    mutated = copy.deepcopy(snap)
    mutated.neurons[3].emission = 0.0
    mutated.neurons[3].axon_port = 0
    _print_findings(diff_snapshots(snap, mutated))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="btpreflight",
                                description="Preflight checks for Bittensor "
                                            "subnet operators (read-only)")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("chain", help="live chain head + finalization lag")
    s.add_argument("--endpoint", default=FINNEY_RPC)
    s.set_defaults(fn=cmd_chain)

    s = sub.add_parser("rpc-latency", help="probe public RPC endpoints")
    s.add_argument("--samples", type=int, default=5)
    s.set_defaults(fn=cmd_rpc_latency)

    for name, fn, help_ in (("check", cmd_check, "health-check a subnet"),
                            ("watch", cmd_check, "check specific uids"),
                            ("snapshot", cmd_snapshot, "save a snapshot JSON")):
        s = sub.add_parser(name, help=help_)
        s.add_argument("--netuid", type=int, default=1)
        s.add_argument("--fixture", help="offline fixture JSON instead of live data")
        s.add_argument("--taostats-key")
        if name in ("check", "watch"):
            s.add_argument("--uid", type=int, action="append",
                           help="only check this uid (repeatable)")
            s.add_argument("--webhook", help="POST findings to this webhook URL")
            s.add_argument("--json", action="store_true")
        else:
            s.add_argument("--out", required=True)
        s.set_defaults(fn=fn)

    s = sub.add_parser("diff", help="alert diff between two snapshots")
    s.add_argument("old"); s.add_argument("new")
    s.add_argument("--webhook")
    s.set_defaults(fn=cmd_diff)

    s = sub.add_parser("probe", help="probe an axon host:port or http(s) URL")
    s.add_argument("target")
    s.add_argument("--samples", type=int, default=5)
    s.set_defaults(fn=cmd_probe)

    s = sub.add_parser("demo", help="offline end-to-end demo")
    s.set_defaults(fn=cmd_demo)

    args = p.parse_args(argv)
    try:
        return args.fn(args) or 0
    except (OSError, RuntimeError) as e:
        print(f"error: {e}\n(hint: live endpoints need network access; "
              "try `demo` or `--fixture` offline)", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

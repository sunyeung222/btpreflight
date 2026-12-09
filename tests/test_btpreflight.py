import copy
import http.server
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from btpreflight.alerts import collect_alerts, diff_snapshots
from btpreflight.model import (Neuron, SubnetSnapshot, check_neuron,
                               deregistration_risk, health_score,
                               immunity_remaining)
from btpreflight.probe import probe_http, probe_tcp
from btpreflight.sources import fixture_snapshot

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "subnet1.json"


def snap_with(neurons, **kw):
    base = dict(netuid=1, block=100_000, tempo=360, immunity_period=4096,
                max_uids=256)
    base.update(kw)
    return SubnetSnapshot(neurons=neurons, **base)


class TestModel(unittest.TestCase):
    def test_immunity(self):
        n = Neuron(uid=1, hotkey="h", registered_block=100_000 - 1000)
        self.assertEqual(immunity_remaining(snap_with([n]), n), 3096)

    def test_no_axon_miner_fails(self):
        n = Neuron(uid=1, hotkey="h", registered_block=0)
        codes = {(f.severity, f.code) for f in check_neuron(snap_with([n]), n)}
        self.assertIn(("fail", "no-axon"), codes)

    def test_healthy_validator_ok(self):
        n = Neuron(uid=1, hotkey="h", validator_permit=True,
                   axon_ip="203.0.113.1", axon_port=8091,
                   last_update_block=100_000, registered_block=0, emission=1)
        findings = check_neuron(snap_with([n]), n)
        self.assertEqual([f.severity for f in findings], ["ok"])

    def test_dereg_risk_bottom_miner_full_subnet(self):
        miners = [Neuron(uid=i, hotkey=f"h{i}", incentive=i / 100,
                         axon_ip="198.51.100.1", axon_port=8091,
                         registered_block=0, emission=1) for i in range(20)]
        snap = snap_with(miners, max_uids=20)
        self.assertTrue(deregistration_risk(snap, miners[0]).startswith("critical"))
        self.assertEqual(deregistration_risk(snap, miners[-1]), "low")

    def test_dereg_risk_immune(self):
        n = Neuron(uid=1, hotkey="h", registered_block=99_999)
        self.assertEqual(deregistration_risk(snap_with([n]), n), "immune")

    def test_health_score_bounds(self):
        snap = fixture_snapshot(FIXTURE)
        self.assertTrue(0 <= health_score(snap) <= 100)


class TestAlerts(unittest.TestCase):
    def test_fixture_findings(self):
        snap = fixture_snapshot(FIXTURE)
        codes = {f.code for f in collect_alerts(snap)}
        self.assertTrue({"no-axon", "stale-weights", "immunity-ending",
                         "dereg-risk", "subnet-full"} <= codes)

    def test_diff_emission_lost_and_replaced(self):
        snap = fixture_snapshot(FIXTURE)
        mutated = copy.deepcopy(snap)
        mutated.neurons[3].emission = 0.0
        mutated.neurons[4].hotkey = "5Fsomeoneelse"
        codes = {f.code for f in diff_snapshots(snap, mutated)}
        self.assertIn("emission-lost", codes)
        self.assertIn("uid-replaced", codes)

    def test_diff_no_change(self):
        snap = fixture_snapshot(FIXTURE)
        findings = diff_snapshots(snap, copy.deepcopy(snap))
        self.assertEqual(findings[0].code, "no-change")


class TestProbe(unittest.TestCase):
    def test_http_probe_local(self):
        srv = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), http.server.SimpleHTTPRequestHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            out = probe_http(f"http://127.0.0.1:{srv.server_port}/", 3)
            self.assertEqual(out["verdict"], "ok")
            self.assertEqual(out["ok"], 3)
        finally:
            srv.shutdown()

    def test_tcp_probe_down(self):
        out = probe_tcp("127.0.0.1", 1, samples=2, timeout=0.5)
        self.assertEqual(out["verdict"], "down")


if __name__ == "__main__":
    unittest.main()

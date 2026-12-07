"""Regression (testing strategy §4.8): metrics of a few fixed runs must not change silently.

tests/regression/baseline.json stores, for each fixed scenario and strategy, the number of passengers and the
average total time of a run with the real C++ allocator host. This test re-runs them and fails if the average total
time moves by more than the agreed tolerance (1 %, docs/00_decisions.md). Needs the built host (skipped otherwise,
same lookup as test_cpp_allocator.py: ALLOCATOR_HOST or allocator/build/).

An intentional change (to the car rules, the cost, the generator...) updates the baseline in the same PR:

    python -m simulator.tests.test_regression        (with the host built; rewrites baseline.json)

and the PR description says why the numbers moved.
"""
from __future__ import annotations

import json
import sys

import pytest

from simulator.config import REPO_ROOT, ConfigLoader
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.metrics import MetricsAnalyzer
from simulator.output import OutputWriter
from simulator.simulation import Simulation
from simulator.tests.test_cpp_allocator import HOST, _launch

BASELINE = REPO_ROOT / "tests" / "regression" / "baseline.json"
EXAMPLE = REPO_ROOT / "config" / "example.config.json"
TOLERANCE = 0.01          # 1 % of the average total time (docs/00_decisions.md, testing strategy §4.11)

# Fixed scenarios: example config (seed 42), 10 simulated minutes each.
SCENARIOS = {
    "up_peak-6": TrafficParams(600, 6, TrafficProfile.UP_PEAK),
    "down_peak-10": TrafficParams(600, 10, TrafficProfile.DOWN_PEAK),
    "mixed-6-groups": TrafficParams(600, 6, TrafficProfile.MIXED, group_prob=0.3),
}
STRATEGIES = ("nearest", "marginal")


def measure(scenario: str, strategy: str) -> dict:
    config = ConfigLoader().load(EXAMPLE)
    requests = RequestGenerator(config, SCENARIOS[scenario]).generate()
    out = OutputWriter()
    with _launch(strategy) as client:
        Simulation(config, requests, client, out).run()
    m = MetricsAnalyzer.from_events(out.events, out.links).metrics()
    return {"n": m.n, "avg_total": round(m.avg_total, 3)}


def _baseline() -> dict:
    return json.loads(BASELINE.read_text(encoding="utf-8"))["runs"]


@pytest.mark.skipif(HOST is None, reason="C++ allocator_host not built (set ALLOCATOR_HOST)")
@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("scenario", list(SCENARIOS))
def test_metrics_match_the_baseline(scenario, strategy):
    expected = _baseline()[scenario][strategy]
    got = measure(scenario, strategy)
    assert got["n"] == expected["n"]
    assert got["avg_total"] == pytest.approx(expected["avg_total"], rel=TOLERANCE), \
        "average total time changed; if this is intended, update the baseline (see this file's docstring)"


def test_baseline_covers_every_scenario_and_strategy():
    runs = _baseline()
    assert set(runs) == set(SCENARIOS)
    assert all(set(runs[s]) == set(STRATEGIES) for s in runs)


def main() -> int:
    if HOST is None:
        print("build the C++ host first (allocator/build/allocator_host) or set ALLOCATOR_HOST", file=sys.stderr)
        return 1
    runs = {s: {k: measure(s, k) for k in STRATEGIES} for s in SCENARIOS}
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "description": "Regression baseline (testing strategy 4.8): passengers and average total time of fixed "
                       "runs with the C++ allocator host. Checked by simulator/tests/test_regression.py within 1 %. "
                       "Regenerate with: python -m simulator.tests.test_regression",
        "config": "config/example.config.json",
        "runs": runs,
    }
    BASELINE.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(runs, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""End to end: the Python simulator against the real C++ allocator host (allocator/pc_host).

Skipped unless the host is built. Its path is taken from the environment variable ALLOCATOR_HOST, else
allocator/build/allocator_host(.exe). The CI C++ job builds the host and runs this file.
"""
import json
import os
import socket
from pathlib import Path

import pytest

from simulator.allocator_client import AllocatorError, TcpAllocatorClient
from simulator.checker import check_run
from simulator.config import REPO_ROOT, ConfigLoader
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.metrics import MetricsAnalyzer
from simulator.output import OutputWriter
from simulator.requests_io import Request
from simulator.simulation import Simulation

EXAMPLE = REPO_ROOT / "config" / "example.config.json"


def _host_path() -> Path | None:
    env = os.environ.get("ALLOCATOR_HOST")
    candidates = [Path(env)] if env else [REPO_ROOT / "allocator" / "build" / n
                                          for n in ("allocator_host.exe", "allocator_host")]
    return next((p for p in candidates if p.is_file()), None)


HOST = _host_path()
pytestmark = pytest.mark.skipif(HOST is None, reason="C++ allocator_host not built (set ALLOCATOR_HOST)")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _launch(strategy: str) -> TcpAllocatorClient:
    return TcpAllocatorClient.launch_local(HOST, port=_free_port(), strategy=strategy, validate=True)


def _run(strategy: str, requests: list[Request]):
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    config = ConfigLoader().from_dict(raw)
    out = OutputWriter()
    with _launch(strategy) as client:
        result = Simulation(config, requests, client, out).run()
    return config, result, out


def _requests(profile: str, duration_s: float = 1200, rate: float = 6) -> list[Request]:
    config = ConfigLoader().load(EXAMPLE)
    return RequestGenerator(config, TrafficParams(duration_s, rate, TrafficProfile(profile))).generate()


def test_protocol_round_trip_and_errors():
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    with _launch("marginal") as client:
        client.configure(raw)
        client.report_state({"elevator_id": "E1", "time_s": 0.0, "floor": 0, "queue": [], "persons": 0, "load_kg": 0})
        assert client.request(Request(0.0, "R1", 0, 15)) == "E1"          # E2 does not serve 15
        assert client.request(Request(0.0, "R2", 10, 20)) in {"E1", "E2"}
        with pytest.raises(AllocatorError):
            client.report_state({"elevator_id": "E9", "time_s": 0.0, "floor": 0, "queue": []})


@pytest.mark.parametrize("strategy", ["nearest", "marginal"])
@pytest.mark.parametrize("profile", ["up_peak", "mixed"])
def test_whole_run_passes_checker(strategy, profile):
    requests = _requests(profile, duration_s=900)
    config, result, out = _run(strategy, requests)
    report = check_run(config, requests, out.events, out.links)
    assert report.ok, report.summary()
    assert result.completed


def test_marginal_cost_is_not_worse_than_nearest_car():
    """Sanity test of docs/05_allocation_method.md §5.10 on a medium up-peak run."""
    requests = _requests("up_peak", duration_s=1800)
    avg = {}
    for strategy in ("nearest", "marginal"):
        _, _, out = _run(strategy, requests)
        avg[strategy] = MetricsAnalyzer.from_events(out.events, out.links).metrics().avg_total
    assert avg["marginal"] <= avg["nearest"], avg


def test_same_input_gives_identical_output():
    """Testing strategy §4.8: same config + requests + strategy -> the same events, run after run."""
    requests = _requests("mixed", duration_s=600)
    runs = [_run("marginal", requests)[2].events for _ in range(2)]
    assert runs[0] == runs[1]

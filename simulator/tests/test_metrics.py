import json
import math

import pytest

from simulator.__main__ import main
from simulator.allocator_client import FirstFitAllocator
from simulator.charts import plot_comparison_bars, plot_total_time_hist
from simulator.config import REPO_ROOT, ConfigLoader
from simulator.events import Event, EventKind, write_links_csv, write_output_csv
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.metrics import MetricsAnalyzer, percentile
from simulator.output import OutputWriter
from simulator.requests_io import Request
from simulator.simulation import Simulation

EXAMPLE = REPO_ROOT / "config" / "example.config.json"
A, P, D = EventKind.ASSIGN, EventKind.PICKUP, EventKind.DROPOFF


def ev(rid, t, kind, car="E1", src=0, dst=5):
    return Event(rid, t, src, dst, car, kind, src if kind is not D else dst)


# R1: wait 4, ride 10. R2: did not fit (R2-2), wait 2 → 20 = 18, ride 6. R3: never delivered.
EVENTS = sorted([
    ev("R1", 0.0, A), ev("R1", 4.0, P), ev("R1", 14.0, D),
    ev("R2", 2.0, A), ev("R2-2", 15.0, A, car="E2"), ev("R2-2", 20.0, P, car="E2"), ev("R2-2", 26.0, D, car="E2"),
    ev("R3", 3.0, A),
], key=lambda e: e.time_s)
LINKS = {"R2-2": "R2"}
R1_ONLY = [e for e in EVENTS if e.request_id == "R1"]


def test_passenger_times_follow_re_requests():
    times = {p.original_id: p for p in MetricsAnalyzer.from_events(EVENTS, LINKS).passenger_times()}
    assert set(times) == {"R1", "R2"}
    assert (times["R1"].wait, times["R1"].ride, times["R1"].total, times["R1"].rerequests) == (4, 10, 14, 0)
    assert (times["R2"].wait, times["R2"].ride, times["R2"].total, times["R2"].rerequests) == (18, 6, 24, 1)


def test_metrics_summary():
    m = MetricsAnalyzer.from_events(EVENTS, LINKS).metrics()
    assert (m.n, m.n_undelivered, m.n_full_car) == (2, 1, 1)
    assert m.avg_wait == 11 and m.avg_ride == 8 and m.avg_total == 19
    assert m.avg_total == pytest.approx(m.avg_wait + m.avg_ride)
    assert m.max_wait == 18 and m.p95_total == 24 and m.max_total == 24
    assert m.stops_per_car == {"E1": 2, "E2": 2}


def test_without_links_a_re_request_is_its_own_request_without_assign_of_original():
    # links missing: R2-2 looks like a separate request, R2 like an undelivered one
    m = MetricsAnalyzer.from_events(EVENTS).metrics()
    assert m.n == 2 and m.n_undelivered == 2 and m.n_full_car == 0


def test_percentile_nearest_rank():
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([7], 95) == 7
    assert math.isnan(percentile([], 95))


def test_empty_run():
    m = MetricsAnalyzer.from_events([]).metrics()
    assert m.n == 0 and math.isnan(m.avg_total)


def test_reads_files_and_compare(tmp_path):
    write_output_csv(tmp_path / "a.csv", EVENTS)
    write_links_csv(tmp_path / "a.links.csv", LINKS)
    from_files = MetricsAnalyzer(tmp_path / "a.csv", tmp_path / "a.links.csv")
    assert from_files.metrics() == MetricsAnalyzer.from_events(EVENTS, LINKS).metrics()
    rows = MetricsAnalyzer.compare({"a": from_files, "b": MetricsAnalyzer.from_events(R1_ONLY)})
    assert [r["run"] for r in rows] == ["a", "b"]
    assert rows[0]["stops"] == 4 and rows[1]["n"] == 1 and "stops_per_car" not in rows[0]


def test_metrics_match_the_simulation_passengers():
    raw = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    raw["building"]["elevators"][0]["max_persons"] = 3       # force some re-requests
    config = ConfigLoader().from_dict(raw)
    reqs = RequestGenerator(config, TrafficParams(duration_s=600, rate_per_min=8,
                                                  profile=TrafficProfile.UP_PEAK, group_prob=0.3)).generate()
    out = OutputWriter()
    result = Simulation(config, reqs, FirstFitAllocator(), out).run()
    m = MetricsAnalyzer.from_events(out.events, out.links)
    finals = [p for p in result.passengers if p.dropoff_time is not None]
    expected = sum(p.dropoff_time - p.first_request_time for p in finals) / len(finals)
    assert m.metrics().n == len(reqs) and m.metrics().n_full_car > 0
    assert m.metrics().avg_total == pytest.approx(expected, abs=0.01)     # files keep 2 decimals


def test_charts_write_png(tmp_path):
    runs = {"first": MetricsAnalyzer.from_events(EVENTS, LINKS), "second": MetricsAnalyzer.from_events(R1_ONLY)}
    plot_total_time_hist(runs, tmp_path / "h.png")
    plot_comparison_bars(runs, tmp_path / "b.png")
    for name in ("h.png", "b.png"):
        assert (tmp_path / name).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_cli_analyze(tmp_path, capsys):
    write_output_csv(tmp_path / "run1.csv", EVENTS)
    write_links_csv(tmp_path / "run1.links.csv", LINKS)
    assert main(["analyze", str(tmp_path / "run1.csv"), "--charts", str(tmp_path / "charts")]) == 0
    printed = capsys.readouterr().out
    assert "run1" in printed and "19.0" in printed          # avg total
    assert (tmp_path / "charts" / "total_time_hist.png").exists()
    assert (tmp_path / "charts" / "comparison_bars.png").exists()

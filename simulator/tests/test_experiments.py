import json

import pytest

from simulator.__main__ import main
from simulator.allocator_client import AllocatorError, FirstFitAllocator
from simulator.charts import plot_experiment_grid, plot_improvement
from simulator.config import REPO_ROOT
from simulator.experiments import (
    ExperimentPlan,
    RunRow,
    Scenario,
    paired_improvement,
    read_runs_csv,
    run_plan,
    summarize,
    summary_markdown,
    write_outputs,
)

EXAMPLE = REPO_ROOT / "config" / "example.config.json"
PLAN = REPO_ROOT / "config" / "experiments.json"


class LastFitAllocator(FirstFitAllocator):
    """A second, different fake strategy: the LAST car (config order) that serves src and dst."""

    def request(self, request):
        for e in reversed(self.building.elevators):
            if e.serves(request.src) and e.serves(request.dst):
                return e.id
        raise AllocatorError("no car")


FAKES = {"first": FirstFitAllocator, "last": LastFitAllocator}


@pytest.fixture
def raw():
    return json.loads(EXAMPLE.read_text(encoding="utf-8"))


def tiny_plan(**kw):
    return ExperimentPlan(duration_s=kw.get("duration_s", 120), seeds=(1, 2), strategies=("first", "last"),
                          scenarios=(Scenario("up_peak-medium", "up_peak", 6), Scenario("uniform-low", "uniform", 3)))


# ---------- the plan file ----------

def test_repo_plan_matches_testing_strategy():
    plan = ExperimentPlan.load(PLAN)
    names = [s.name for s in plan.scenarios]
    for profile in ("uniform", "up_peak", "down_peak", "lunch", "mixed"):
        for level in ("low", "medium", "high"):
            assert f"{profile}-{level}" in names
    assert len(plan.seeds) >= 5 and set(plan.strategies) == {"nearest", "marginal"}
    quick = plan.quick()
    assert len(quick.seeds) == 2 and quick.duration_s <= 600
    assert not any(s.name.endswith(("-low", "-high")) for s in quick.scenarios)


@pytest.mark.parametrize("bad, msg", [
    ({"extra_scenarios": [{"name": "a", "profile": "up_peak", "rate_per_min": 1, "speed": 2}]}, "unknown keys"),
    ({"extra_scenarios": [{"name": "a", "profile": "rush", "rate_per_min": 1}]}, "rush"),
    ({"extra_scenarios": [{"name": "a", "profile": "uniform", "rate_per_min": 1}] * 2}, "unique"),
])
def test_plan_errors(bad, msg):
    with pytest.raises(ValueError, match=msg):
        ExperimentPlan.from_dict({"duration_s": 60, "seeds": [1], "strategies": ["x"], **bad})


# ---------- running ----------

def test_run_plan_is_paired_and_checked(raw, tmp_path):
    rows = run_plan(tiny_plan(), raw, lambda s: FAKES[s](), tmp_path, progress=lambda _: None)
    assert len(rows) == 2 * 2 * 2
    assert all(r.violations == 0 for r in rows)
    # one requests.csv per scenario × seed, shared by both strategies
    run_dir = tmp_path / "runs" / "up_peak-medium" / "seed1"
    assert {p.name for p in run_dir.iterdir()} >= {"requests.csv", "config.json", "first.csv", "last.csv"}
    assert json.loads((run_dir / "config.json").read_text())["seed"] == 1
    by = {(r.scenario, r.seed, r.strategy): r for r in rows}
    assert by[("up_peak-medium", 1, "first")].n == by[("up_peak-medium", 1, "last")].n
    # different seeds give different traffic
    assert by[("up_peak-medium", 1, "first")].avg_total != by[("up_peak-medium", 2, "first")].avg_total


def test_outputs_round_trip_and_markdown(raw, tmp_path):
    rows = run_plan(tiny_plan(), raw, lambda s: FAKES[s](), tmp_path, progress=lambda _: None)
    write_outputs(rows, tmp_path)
    assert read_runs_csv(tmp_path / "runs.csv") == [
        RunRow(**{**r.__dict__, **{k: round(v, 3) for k, v in r.__dict__.items() if isinstance(v, float)}})
        for r in rows]
    md = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| up_peak-medium |" in md and "all runs pass" in md
    plot_experiment_grid(summarize(rows), tmp_path / "grid.png")
    plot_improvement(paired_improvement(rows, baseline="first", method="last"), tmp_path / "gain.png")
    assert (tmp_path / "grid.png").read_bytes()[:4] == b"\x89PNG"
    assert (tmp_path / "gain.png").read_bytes()[:4] == b"\x89PNG"


# ---------- statistics on hand-made rows ----------

def _row(scenario, seed, strategy, avg_total):
    return RunRow(scenario, "up_peak", 6, seed, strategy, 10, avg_total, 0, 0, 0, 0, 0, 0, 0)


def test_summarize_mean_and_sample_std():
    rows = [_row("s", 1, "nearest", 100), _row("s", 2, "nearest", 120), _row("s", 3, "nearest", 110)]
    (s,) = summarize(rows)
    assert s["avg_total_mean"] == 110 and s["avg_total_std"] == pytest.approx(10)    # sample std (n − 1)
    assert s["seeds"] == 3


def test_paired_improvement():
    rows = [_row("s", 1, "nearest", 100), _row("s", 1, "marginal", 80),      # 20 % better
            _row("s", 2, "nearest", 200), _row("s", 2, "marginal", 220)]     # 10 % worse
    (g,) = paired_improvement(rows)
    assert g["pairs"] == 2 and g["method_better"] == 1
    assert g["improvement_pct_mean"] == pytest.approx(5.0)
    assert "+5.0 %" in summary_markdown(rows) and "1/2" in summary_markdown(rows)


# ---------- CLI ----------

def test_cli_experiment_quick_with_fake(tmp_path, capsys, raw):
    plan = {"duration_s": 120, "seeds": [1, 2, 3], "strategies": ["nearest", "marginal"],
            "grid": {"profiles": ["up_peak"], "rates_per_min": {"low": 2, "medium": 4, "high": 8}}}
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    code = main(["experiment", "--config", str(EXAMPLE), "--plan", str(tmp_path / "plan.json"),
                 "--out", str(tmp_path / "out"), "--allocator", "first-fit", "--quick"])
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert "1 scenarios x 2 seeds x 2 strategies = 4 runs" in printed
    for name in ("runs.csv", "summary.csv", "summary.md", "avg_total_by_profile.png", "improvement.png"):
        assert (tmp_path / "out" / name).exists(), name


def test_cli_experiment_needs_an_allocator(tmp_path, capsys):
    assert main(["experiment", "--config", str(EXAMPLE), "--out", str(tmp_path)]) == 1
    assert "--launch" in capsys.readouterr().err

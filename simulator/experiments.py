"""Quality experiments: compare allocation strategies on many scenarios and seeds (testing strategy §4.9).

    python -m simulator experiment --config config/example.config.json --plan config/experiments.json \
        --launch allocator/build/allocator_host.exe --out results/experiments

For every scenario × seed the requests are generated once and given to every strategy (a paired comparison:
the strategies see exactly the same passengers). One allocator process per strategy is reused for all runs;
`configure` resets it before each run. Every run must pass the invariant checker.

Outputs in --out:
    runs.csv       one row per (scenario, seed, strategy) with the metrics of that run
    summary.csv    one row per (scenario, strategy): mean and std over seeds
    summary.md     the main comparison as a Markdown table, ready for the report
    runs/          requests.csv, output.csv and links.csv of every run (git-ignored, regenerated on demand)
"""
from __future__ import annotations

import copy
import csv
import json
import math
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Callable, Iterable

from simulator.allocator_client import AllocatorClient
from simulator.checker import check_run
from simulator.config import ConfigLoader
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.metrics import MetricsAnalyzer
from simulator.output import OutputWriter
from simulator.requests_io import write_requests_csv
from simulator.simulation import Simulation

METRICS = ["avg_total", "avg_wait", "avg_ride", "p95_total", "max_wait", "n_full_car", "stops"]


@dataclass(frozen=True)
class Scenario:
    name: str
    profile: str
    rate_per_min: float
    lobby_share: float = 0.8
    parking_share: float = 0.3
    group_prob: float = 0.0


@dataclass(frozen=True)
class ExperimentPlan:
    duration_s: float
    seeds: tuple[int, ...]
    strategies: tuple[str, ...]
    scenarios: tuple[Scenario, ...]

    @classmethod
    def load(cls, path: Path | str) -> "ExperimentPlan":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: dict) -> "ExperimentPlan":
        scenarios = []
        grid = data.get("grid")
        if grid:
            for profile in grid["profiles"]:
                for level, rate in grid["rates_per_min"].items():
                    scenarios.append(Scenario(f"{profile}-{level}", profile, rate))
        known = {f.name for f in fields(Scenario)}
        for extra in data.get("extra_scenarios", []):
            unknown = set(extra) - known
            if unknown:
                raise ValueError(f"scenario {extra.get('name')!r}: unknown keys {sorted(unknown)}")
            scenarios.append(Scenario(**extra))
        names = [s.name for s in scenarios]
        if len(names) != len(set(names)):
            raise ValueError("scenario names must be unique")
        for s in scenarios:
            TrafficProfile(s.profile)                       # raises on a typo
        return cls(float(data["duration_s"]), tuple(data["seeds"]), tuple(data["strategies"]), tuple(scenarios))

    def quick(self) -> "ExperimentPlan":
        """A small version for a smoke test: 2 seeds, 10 minutes, medium load only (plus the extras)."""
        keep = tuple(s for s in self.scenarios if not s.name.endswith(("-low", "-high")))
        return ExperimentPlan(min(self.duration_s, 600), self.seeds[:2], self.strategies, keep)


@dataclass(frozen=True)
class RunRow:
    scenario: str
    profile: str
    rate_per_min: float
    seed: int
    strategy: str
    n: int
    avg_total: float
    avg_wait: float
    avg_ride: float
    p95_total: float
    max_wait: float
    n_full_car: int
    stops: int
    violations: int


def run_plan(plan: ExperimentPlan, raw_config: dict, make_allocator: Callable[[str], AllocatorClient],
             out_dir: Path | str, progress: Callable[[str], None] = print) -> list[RunRow]:
    """Run every (strategy, scenario, seed). `make_allocator(strategy)` returns a fresh client for one strategy."""
    out_dir = Path(out_dir)
    total = len(plan.strategies) * len(plan.scenarios) * len(plan.seeds)
    rows: list[RunRow] = []
    requests_cache: dict[tuple[str, int], tuple] = {}
    for strategy in plan.strategies:
        with make_allocator(strategy) as allocator:
            for scenario in plan.scenarios:
                for seed in plan.seeds:
                    key = (scenario.name, seed)
                    if key not in requests_cache:
                        requests_cache[key] = _requests(plan, scenario, seed, raw_config, out_dir)
                    config, requests = requests_cache[key]
                    run_dir = out_dir / "runs" / scenario.name / f"seed{seed}"
                    out = OutputWriter(run_dir / f"{strategy}.csv", run_dir / f"{strategy}.links.csv")
                    with out:
                        Simulation(config, requests, allocator, out).run()
                    report = check_run(config, requests, out.events, out.links)
                    m = MetricsAnalyzer.compare({"run": MetricsAnalyzer.from_events(out.events, out.links)})[0]
                    rows.append(RunRow(scenario.name, scenario.profile, scenario.rate_per_min, seed, strategy,
                                       m["n"], m["avg_total"], m["avg_wait"], m["avg_ride"], m["p95_total"],
                                       m["max_wait"], m["n_full_car"], m["stops"], len(report.violations)))
                    progress(f"[{len(rows):>3}/{total}] {scenario.name:<28} seed {seed}  {strategy:<9} "
                             f"avg total {m['avg_total']:7.1f} s" + ("" if report.ok else "  CHECKER FAILED"))
    return rows


def _requests(plan: ExperimentPlan, scenario: Scenario, seed: int, raw_config: dict, out_dir: Path):
    raw = copy.deepcopy(raw_config)
    raw["seed"] = seed
    config = ConfigLoader().from_dict(raw)
    params = TrafficParams(duration_s=plan.duration_s, rate_per_min=scenario.rate_per_min,
                           profile=TrafficProfile(scenario.profile), lobby_share=scenario.lobby_share,
                           parking_share=scenario.parking_share, group_prob=scenario.group_prob)
    requests = RequestGenerator(config, params).generate()
    run_dir = out_dir / "runs" / scenario.name / f"seed{seed}"
    run_dir.mkdir(parents=True, exist_ok=True)
    write_requests_csv(run_dir / "requests.csv", requests)
    (run_dir / "config.json").write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return config, requests


# ---------- summaries ----------

def summarize(rows: Iterable[RunRow]) -> list[dict]:
    """Mean and sample std over seeds, per (scenario, strategy), in first-seen order."""
    groups: dict[tuple[str, str], list[RunRow]] = {}
    for r in rows:
        groups.setdefault((r.scenario, r.strategy), []).append(r)
    out = []
    for (scenario, strategy), rs in groups.items():
        row = {"scenario": scenario, "strategy": strategy, "seeds": len(rs),
               "violations": sum(r.violations for r in rs)}
        for m in METRICS:
            values = [getattr(r, m) for r in rs]
            row[f"{m}_mean"] = _mean(values)
            row[f"{m}_std"] = _std(values)
        out.append(row)
    return out


def paired_improvement(rows: Iterable[RunRow], baseline: str = "nearest", method: str = "marginal") -> list[dict]:
    """Per scenario: how much `method` lowers the average total time vs `baseline`, on the same requests."""
    by_key = {(r.scenario, r.seed, r.strategy): r for r in rows}
    scenarios = list(dict.fromkeys(r.scenario for r in by_key.values()))
    out = []
    for s in scenarios:
        pairs = [(by_key[(s, seed, baseline)], by_key[(s, seed, method)])
                 for (sc, seed, st) in by_key if sc == s and st == baseline and (s, seed, method) in by_key]
        if not pairs:
            continue
        gains = [100 * (b.avg_total - m.avg_total) / b.avg_total for b, m in pairs]
        out.append({"scenario": s, "pairs": len(pairs), "improvement_pct_mean": _mean(gains),
                    "improvement_pct_std": _std(gains), "method_better": sum(g > 0 for g in gains)})
    return out


def write_outputs(rows: list[RunRow], out_dir: Path | str) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "runs.csv", [asdict(r) for r in rows])
    summary = summarize(rows)
    _write_csv(out_dir / "summary.csv", summary)
    (out_dir / "summary.md").write_text(summary_markdown(rows), encoding="utf-8")


def summary_markdown(rows: list[RunRow]) -> str:
    summary = {(r["scenario"], r["strategy"]): r for r in summarize(rows)}
    gains = {g["scenario"]: g for g in paired_improvement(rows)}
    scenarios = list(dict.fromkeys(r.scenario for r in rows))
    strategies = list(dict.fromkeys(r.strategy for r in rows))
    seeds = len({r.seed for r in rows})
    lines = [f"Average total time per passenger in seconds, mean ± std over {seeds} seeds "
             f"(same requests for every strategy).", ""]
    head = ["scenario"] + [f"{s} avg total" for s in strategies] + [f"{s} p95" for s in strategies]
    if gains:
        head += ["improvement", "seeds better"]
    lines += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for sc in scenarios:
        cells = [sc]
        cells += [_pm(summary[(sc, st)], "avg_total") if (sc, st) in summary else "–" for st in strategies]
        cells += [_pm(summary[(sc, st)], "p95_total") if (sc, st) in summary else "–" for st in strategies]
        if gains:
            g = gains.get(sc)
            cells += [f"{g['improvement_pct_mean']:+.1f} %" if g else "–",
                      f"{g['method_better']}/{g['pairs']}" if g else "–"]
        lines.append("| " + " | ".join(cells) + " |")
    broken = sum(r.violations for r in rows)
    lines += ["", f"Invariant checker: {'all runs pass' if broken == 0 else f'{broken} violations — see runs.csv'}."]
    return "\n".join(lines) + "\n"


def read_runs_csv(path: Path | str) -> list[RunRow]:
    types = {f.name: f.type for f in fields(RunRow)}
    conv = {"int": int, "float": float, "str": str}
    with open(path, encoding="utf-8", newline="") as f:
        return [RunRow(**{k: conv[types[k]](v) for k, v in row.items()}) for row in csv.DictReader(f)]


def _write_csv(path: Path, rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else [], lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: (f"{v:.3f}" if isinstance(v, float) else v) for k, v in r.items()})


def _pm(summary_row: dict, metric: str) -> str:
    return f"{summary_row[f'{metric}_mean']:.1f} ± {summary_row[f'{metric}_std']:.1f}"


def _mean(values: list[float]) -> float:
    values = [v for v in values if not math.isnan(v)]
    return sum(values) / len(values) if values else math.nan


def _std(values: list[float]) -> float:
    values = [v for v in values if not math.isnan(v)]
    if len(values) < 2:
        return 0.0
    m = sum(values) / len(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))

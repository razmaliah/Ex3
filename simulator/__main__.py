"""Command line: python -m simulator <command> ...  (low-level design §3.2.11)."""
from __future__ import annotations

import argparse
import os
import shlex
import sys
from pathlib import Path

from simulator.checker import check_run
from simulator.config import ConfigError, ConfigLoader
from simulator.events import OutputError, read_links_csv, read_output_csv
from simulator.generator import RequestGenerator, TrafficParams, TrafficProfile
from simulator.requests_io import read_requests_csv, write_requests_csv


def _generate(args: argparse.Namespace) -> int:
    config = ConfigLoader().load(args.config)
    params = TrafficParams(
        duration_s=args.duration,
        rate_per_min=args.rate,
        profile=TrafficProfile(args.profile),
        lobby_share=args.lobby_share,
        parking_share=args.parking_share,
        group_prob=args.group_prob,
        max_group_size=args.max_group,
    )
    requests = RequestGenerator(config, params).generate()
    write_requests_csv(args.out, requests)
    print(f"wrote {len(requests)} requests to {args.out}")
    return 0


def _check(args: argparse.Namespace) -> int:
    config = ConfigLoader().load(args.config)
    requests = read_requests_csv(args.requests, config.building)
    events = read_output_csv(args.output)
    links_path = args.links
    if links_path is None:                       # the file `run` writes next to the output, if it is there
        default = args.output.with_suffix(".links.csv")
        if default.exists():
            links_path = default
            print(f"using links {links_path}")
    links = read_links_csv(links_path) if links_path else {}
    report = check_run(config, requests, events, links, tolerance_s=args.tolerance)
    print(report.summary())
    return 0 if report.ok else 1


def _make_allocator(args: argparse.Namespace):
    from simulator.allocator_client import FirstFitAllocator, TcpAllocatorClient
    if args.launch:
        return TcpAllocatorClient.launch_local(shlex.split(args.launch, posix=(os.name != "nt")),
                                               port=args.port, strategy=args.strategy)
    if args.allocator == "first-fit":
        return FirstFitAllocator()
    host, _, port = args.allocator.rpartition(":")
    return TcpAllocatorClient(host or "127.0.0.1", int(port))


def _allocator_label(args: argparse.Namespace) -> str:
    """Which allocator a run uses, for the GUI header."""
    if args.launch:
        names = {"marginal": "MarginalCost", "nearest": "NearestCar"}
        return f"{names.get(args.strategy, args.strategy)} (C++ host)"
    if args.allocator == "first-fit":
        return "first-fit (Python fake)"
    return f"allocator at {args.allocator}"


def _run(args: argparse.Namespace) -> int:
    from simulator.allocator_client import AllocatorError
    from simulator.output import OutputWriter
    from simulator.simulation import Simulation
    config = ConfigLoader().load(args.config)
    requests = read_requests_csv(args.requests, config.building)
    links_path = args.links or args.out.with_suffix(".links.csv")
    view = None
    if args.gui:
        from simulator.gui import SimulationView
        view = SimulationView(config.building, speed=args.speed, allocator=_allocator_label(args))
    try:
        with _make_allocator(args) as allocator, OutputWriter(args.out, links_path) as out:
            result = Simulation(config, requests, allocator, out, dt=args.dt, max_time_s=args.max_time,
                                observer=view).run()
    except AllocatorError as e:
        print(f"allocator: {e}", file=sys.stderr)
        return 1
    finally:
        if view is not None:
            view.close()
    delivered = sum(p.dropoff_time is not None for p in result.passengers)
    print(f"simulated {len(requests)} requests ({len(result.rerequest_links)} re-requests) "
          f"until t={result.end_time:.1f}s; wrote {args.out} and {links_path}")
    if not result.completed:
        why = "the window was closed" if view is not None and view.closed else "--max-time"
        print(f"stopped early ({why}): {delivered} of {len(result.passengers)} trips delivered; checker skipped")
        return 0
    if args.no_check:
        return 0
    report = check_run(config, requests, read_output_csv(args.out), read_links_csv(links_path),
                       tolerance_s=args.dt)
    print(report.summary())
    return 0 if report.ok else 1


_TABLE_COLUMNS = [("run", "run", "{}"), ("n", "n", "{}"), ("avg_total", "avg total", "{:.1f}"),
                  ("avg_wait", "avg wait", "{:.1f}"), ("avg_ride", "avg ride", "{:.1f}"),
                  ("p95_total", "p95 total", "{:.1f}"), ("max_wait", "max wait", "{:.1f}"),
                  ("n_full_car", "re-requested", "{}"), ("n_undelivered", "undelivered", "{}"),
                  ("stops", "stops", "{}")]


def _analyze(args: argparse.Namespace) -> int:
    from simulator.metrics import MetricsAnalyzer
    runs = {}
    for out in args.outputs:
        links = out.with_suffix(".links.csv")
        name = out.stem if out.stem not in runs else f"{out.parent.name}/{out.stem}"
        runs[name] = MetricsAnalyzer(out, links if links.exists() else None)
    rows = MetricsAnalyzer.compare(runs)
    cells = [[fmt.format(r[key]) for key, _, fmt in _TABLE_COLUMNS] for r in rows]
    widths = [max(len(title), *(len(c[i]) for c in cells)) for i, (_, title, _) in enumerate(_TABLE_COLUMNS)]
    print("  ".join(t.rjust(w) for (_, t, _), w in zip(_TABLE_COLUMNS, widths)))
    for c in cells:
        print("  ".join(v.rjust(w) for v, w in zip(c, widths)))
    print("times in seconds, counted from each passenger's first request")
    if args.charts:
        from simulator.charts import plot_comparison_bars, plot_total_time_hist
        args.charts.mkdir(parents=True, exist_ok=True)
        plot_total_time_hist(runs, args.charts / "total_time_hist.png")
        plot_comparison_bars(runs, args.charts / "comparison_bars.png")
        print(f"charts written to {args.charts}")
    return 0


def _free_port() -> int:
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _experiment(args: argparse.Namespace) -> int:
    import json
    from simulator import experiments as ex
    from simulator.allocator_client import FirstFitAllocator, TcpAllocatorClient
    from simulator.charts import plot_experiment_grid, plot_improvement
    plan = ex.ExperimentPlan.load(args.plan)
    if args.quick:
        plan = plan.quick()
    raw = json.loads(args.config.read_text(encoding="utf-8"))
    ConfigLoader().from_dict(raw)                                   # fail early on a bad config
    if args.launch:
        command = shlex.split(args.launch, posix=(os.name != "nt"))
        make = lambda strategy: TcpAllocatorClient.launch_local(command, port=_free_port(), strategy=strategy)  # noqa: E731
    elif args.allocator == "first-fit":
        print("note: --allocator first-fit ignores the strategy (all strategies give the same result)")
        make = lambda strategy: FirstFitAllocator()                 # noqa: E731
    else:
        print("give --launch <allocator host command> (or --allocator first-fit for a dry run)", file=sys.stderr)
        return 1
    n = len(plan.strategies) * len(plan.scenarios) * len(plan.seeds)
    print(f"{len(plan.scenarios)} scenarios x {len(plan.seeds)} seeds x {len(plan.strategies)} strategies "
          f"= {n} runs of {plan.duration_s:g} s each")
    rows = ex.run_plan(plan, raw, make, args.out)
    ex.write_outputs(rows, args.out)
    summary = ex.summarize(rows)
    gains = ex.paired_improvement(rows)
    plot_experiment_grid(summary, args.out / "avg_total_by_profile.png")
    if gains:
        plot_improvement(gains, args.out / "improvement.png")
    print()
    print((args.out / "summary.md").read_text(encoding="utf-8"))
    print(f"wrote runs.csv, summary.csv, summary.md and charts to {args.out}")
    return 0 if all(r.violations == 0 for r in rows) else 1


def _fake_allocator(args: argparse.Namespace) -> int:
    from simulator.fake_allocator_host import FakeAllocatorHost
    host = FakeAllocatorHost(args.host, args.port)
    print(f"fake allocator (first fit) listening on {args.host}:{host.port}; Ctrl+C to stop", flush=True)
    try:
        host.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        host.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m simulator")
    sub = parser.add_subparsers(dest="command", required=True)

    g = sub.add_parser("generate", help="create requests.csv from a config")
    g.add_argument("--config", type=Path, required=True)
    g.add_argument("--out", type=Path, default=Path("requests.csv"))
    g.add_argument("--duration", type=float, default=3600, help="seconds (default 3600)")
    g.add_argument("--rate", type=float, default=6, help="arrivals per minute (default 6)")
    g.add_argument("--profile", choices=[p.value for p in TrafficProfile], default="uniform")
    g.add_argument("--lobby-share", type=float, default=0.8,
                   help="peak profiles: fraction of trips from/to an entrance (default 0.8)")
    g.add_argument("--parking-share", type=float, default=0.3,
                   help="of the entrance trips: fraction via parking floors (default 0.3)")
    g.add_argument("--group-prob", type=float, default=0.0)
    g.add_argument("--max-group", type=int, default=4)
    g.set_defaults(func=_generate)

    c = sub.add_parser("check", help="check that a run (output.csv) is valid and physically possible")
    c.add_argument("--config", type=Path, required=True)
    c.add_argument("--requests", type=Path, required=True)
    c.add_argument("--output", type=Path, required=True)
    c.add_argument("--links", type=Path,
                   help="links.csv (re-requests → original request); default: <output>.links.csv if it exists")
    c.add_argument("--tolerance", type=float, default=0.1, help="time slack in seconds (default 0.1 = dt)")
    c.set_defaults(func=_check)

    r = sub.add_parser("run", help="simulate requests.csv against an allocator, write output.csv")
    r.add_argument("--config", type=Path, required=True)
    r.add_argument("--requests", type=Path, required=True)
    r.add_argument("--out", type=Path, default=Path("output.csv"))
    r.add_argument("--links", type=Path, help="re-request links file (default: <out>.links.csv)")
    r.add_argument("--allocator", default="127.0.0.1:5555",
                   help="HOST:PORT of a running allocator, or 'first-fit' (in-process fake). Default 127.0.0.1:5555")
    r.add_argument("--launch", help='start the allocator host first, e.g. "allocator_host.exe" '
                                    'or "python -m simulator fake-allocator"')
    r.add_argument("--port", type=int, default=5555, help="port for --launch (default 5555)")
    r.add_argument("--strategy", default="marginal", help="strategy for --launch: marginal | nearest")
    r.add_argument("--dt", type=float, default=0.1, help="time step in seconds (default 0.1)")
    r.add_argument("--max-time", type=float, help="stop the simulation at this time (seconds)")
    r.add_argument("--no-check", action="store_true", help="skip the invariant checker at the end")
    r.add_argument("--gui", action="store_true", help="show the run live in a pygame window")
    r.add_argument("--speed", type=float, default=10,
                   help="with --gui: simulation seconds per real second (default 10; 0 = as fast as possible)")
    r.set_defaults(func=_run)

    a = sub.add_parser("analyze", help="metrics of one or more runs (output.csv), optional charts")
    a.add_argument("outputs", type=Path, nargs="+", help="output.csv files; <name>.links.csv is used if present")
    a.add_argument("--charts", type=Path, help="directory to write PNG charts into")
    a.set_defaults(func=_analyze)

    x = sub.add_parser("experiment", help="compare strategies over many scenarios and seeds (testing strategy 4.9)")
    x.add_argument("--config", type=Path, required=True)
    x.add_argument("--plan", type=Path, default=Path("config/experiments.json"))
    x.add_argument("--out", type=Path, default=Path("results/experiments"))
    x.add_argument("--launch", help='allocator host command, e.g. "allocator\\build\\allocator_host.exe"; '
                                    'started once per strategy')
    x.add_argument("--allocator", choices=["first-fit"], help="use the in-process fake instead of --launch")
    x.add_argument("--quick", action="store_true", help="smoke test: 2 seeds, 10 minutes, medium load only")
    x.set_defaults(func=_experiment)

    f = sub.add_parser("fake-allocator", help="Python stand-in for the C++ allocator host (first fit)")
    f.add_argument("--host", default="127.0.0.1")
    f.add_argument("--port", type=int, default=5555)
    f.add_argument("--strategy", default="first_fit", help="ignored; accepted like the real host")
    f.set_defaults(func=_fake_allocator)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, OutputError, ValueError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

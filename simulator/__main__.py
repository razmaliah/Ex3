"""Command line: python -m simulator <command> ...  (low-level design §3.2.11)."""
from __future__ import annotations

import argparse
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
    links = read_links_csv(args.links) if args.links else {}
    report = check_run(config, requests, events, links, tolerance_s=args.tolerance)
    print(report.summary())
    return 0 if report.ok else 1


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
    c.add_argument("--links", type=Path, help="links.csv (re-requests → original request)")
    c.add_argument("--tolerance", type=float, default=0.1, help="time slack in seconds (default 0.1 = dt)")
    c.set_defaults(func=_check)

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

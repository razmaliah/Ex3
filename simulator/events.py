"""Simulator events and the `output.csv` / `links.csv` files (CONTRACT.md §12, decisions doc)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

OUTPUT_HEADER = ["request_id", "time_s", "src", "dst", "elevator_id", "event", "floor"]
LINKS_HEADER = ["request_id", "original_request_id"]


class OutputError(ValueError):
    """output.csv or links.csv is missing or malformed."""


class EventKind(str, Enum):
    ASSIGN = "ASSIGN"
    PICKUP = "PICKUP"
    DROPOFF = "DROPOFF"


@dataclass(frozen=True)
class Event:
    request_id: str
    time_s: float
    src: int
    dst: int
    elevator_id: str
    kind: EventKind
    floor: int

    def to_row(self) -> list[str]:
        return [self.request_id, f"{self.time_s:.2f}", str(self.src), str(self.dst),
                self.elevator_id, self.kind.value, str(self.floor)]


def write_output_csv(path: Path | str, events: list[Event]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)      # e.g. results/ on a fresh checkout
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(OUTPUT_HEADER)
        w.writerows(e.to_row() for e in events)


def read_output_csv(path: Path | str) -> list[Event]:
    rows = _read_rows(path, OUTPUT_HEADER)
    events, errors = [], []
    for line_no, row in rows:
        try:
            events.append(Event(row[0], float(row[1]), int(row[2]), int(row[3]),
                                row[4], EventKind(row[5]), int(row[6])))
        except ValueError as e:
            errors.append(f"line {line_no}: {e}")
    if errors:
        raise OutputError(f"{path}:\n" + "\n".join(f"  - {e}" for e in errors[:20]))
    return events


def write_links_csv(path: Path | str, links: dict[str, str]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)      # e.g. results/ on a fresh checkout
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(LINKS_HEADER)
        w.writerows([new, orig] for new, orig in links.items())


def read_links_csv(path: Path | str) -> dict[str, str]:
    """new request_id → original request_id (the passenger's first request)."""
    return {row[0]: row[1] for _, row in _read_rows(path, LINKS_HEADER)}


def _read_rows(path: Path | str, header: list[str]) -> list[tuple[int, list[str]]]:
    try:
        f = open(path, encoding="utf-8", newline="")
    except FileNotFoundError:
        raise OutputError(f"file not found: {path}") from None
    with f:
        reader = csv.reader(f)
        got = next(reader, None)
        if got != header:
            raise OutputError(f"{path}: header must be exactly {','.join(header)!r}, got {got!r}")
        out = []
        for line_no, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != len(header):
                raise OutputError(f"{path} line {line_no}: expected {len(header)} columns, got {len(row)}")
            out.append((line_no, row))
        return out

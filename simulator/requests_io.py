"""`Request` and the `requests.csv` file (CONTRACT.md §9, §11, §13.6)."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from simulator.config import BuildingSpec

HEADER = ["request_id", "time_s", "src", "dst"]
TIME_DECIMALS = 2
_MAX_REPORTED_ERRORS = 20


class RequestsError(ValueError):
    """requests.csv is missing, malformed, or breaks the contract."""

    def __init__(self, errors: list[str] | str):
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        shown = self.errors[:_MAX_REPORTED_ERRORS]
        more = len(self.errors) - len(shown)
        text = "\n".join(f"  - {e}" for e in shown) + (f"\n  ... and {more} more" if more else "")
        super().__init__("Invalid requests:\n" + text)


@dataclass(frozen=True, order=True)
class Request:
    # field order = sort order: by time, then by request_id (contract §11)
    time_s: float
    request_id: str
    src: int
    dst: int

    def to_message(self) -> dict:
        """Contract `Request` object, keys in contract order."""
        return {"request_id": self.request_id, "time_s": self.time_s, "src": self.src, "dst": self.dst}


def write_requests_csv(path: Path | str, requests: Iterable[Request]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)      # e.g. results/ on a fresh checkout
    rows = sorted(requests)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(HEADER)
        for r in rows:
            w.writerow([r.request_id, f"{r.time_s:.{TIME_DECIMALS}f}", r.src, r.dst])


def read_requests_csv(path: Path | str, building: BuildingSpec | None = None) -> list[Request]:
    """Read and validate a requests file. With `building`, also check floors are servable."""
    path = Path(path)
    try:
        f = open(path, encoding="utf-8", newline="")
    except FileNotFoundError:
        raise RequestsError(f"file not found: {path}") from None

    requests: list[Request] = []
    errors: list[str] = []
    with f:
        reader = csv.reader(f)
        header = next(reader, None)
        if header != HEADER:
            raise RequestsError(f"header must be exactly {','.join(HEADER)!r}, got {header!r}")
        for line_no, row in enumerate(reader, start=2):
            if not row:
                continue
            if len(row) != len(HEADER):
                errors.append(f"line {line_no}: expected {len(HEADER)} columns, got {len(row)}")
                continue
            try:
                requests.append(Request(request_id=row[0], time_s=float(row[1]),
                                        src=int(row[2]), dst=int(row[3])))
            except ValueError as e:
                errors.append(f"line {line_no}: {e}")
    if errors:
        raise RequestsError(errors)

    validate_requests(requests, building)
    return requests


def validate_requests(requests: list[Request], building: BuildingSpec | None = None) -> None:
    """Contract §11 (sorted, unique ids) and §13.6 (src ≠ dst, some car serves both)."""
    errors: list[str] = []
    seen: set[str] = set()
    for i, r in enumerate(requests):
        if not r.request_id:
            errors.append(f"row {i + 1}: empty request_id")
        if r.request_id in seen:
            errors.append(f"{r.request_id}: duplicate request_id")
        seen.add(r.request_id)
        if r.time_s < 0:
            errors.append(f"{r.request_id}: negative time_s {r.time_s}")
        if r.src == r.dst:
            errors.append(f"{r.request_id}: src == dst ({r.src})")
        elif building is not None and not building.can_serve(r.src, r.dst):
            errors.append(f"{r.request_id}: no elevator serves both {r.src} and {r.dst}")
        if i > 0 and r < requests[i - 1]:
            errors.append(f"{r.request_id}: not sorted by (time_s, request_id)")
    if errors:
        raise RequestsError(errors)

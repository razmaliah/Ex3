"""Collects the events of a run and writes output.csv / links.csv (low-level design §3.2.8).

Why the events are buffered and sorted, not streamed: an ASSIGN row carries the *request* time (contract),
but the simulation dispatches a request at the first tick at or after that time, after the cars already
reported events up to that tick. So rows are produced slightly out of time order. Sorting is stable, so rows
with equal times keep the order they were produced (ASSIGN before the PICKUP that follows it).
"""
from __future__ import annotations

from pathlib import Path

from simulator.events import Event, write_links_csv, write_output_csv


class OutputWriter:
    def __init__(self, path: Path | str | None = None, links_path: Path | str | None = None):
        """`path=None` keeps everything in memory (tests, experiments)."""
        self.path = Path(path) if path is not None else None
        self.links_path = Path(links_path) if links_path is not None else None
        self._events: list[Event] = []
        self._links: dict[str, str] = {}
        self._closed = False

    def write(self, event: Event) -> None:
        self._events.append(event)

    def write_link(self, new_id: str, original_id: str) -> None:
        """Re-request `new_id` belongs to the passenger whose first request was `original_id`."""
        self._links[new_id] = original_id

    @property
    def events(self) -> list[Event]:
        """All events so far, sorted by time (stable)."""
        return sorted(self._events, key=lambda e: e.time_s)

    @property
    def links(self) -> dict[str, str]:
        return dict(self._links)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self.path is not None:
            write_output_csv(self.path, self.events)
        if self.links_path is not None:
            write_links_csv(self.links_path, self._links)

    def __enter__(self) -> "OutputWriter":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

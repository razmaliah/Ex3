"""Live view of a running simulation with pygame (low-level design §3.2.10).

    python -m simulator run --config CFG --requests requests.csv --allocator first-fit --gui --speed 20

What is drawn: one shaft per car (floors the car does not serve are shaded), the car at its exact position with
doors that slide open, persons / max inside, and next to each shaft the passengers waiting for THAT car on each
floor (count + arrow = direction). The header shows the clock and running results.
Keys: space = pause, ↑ / ↓ = speed ×2 / ÷2, Esc or closing the window = stop (outputs so far are still written).

The view only observes: it never changes the simulation, so a run with --gui gives the same output.csv.
`Layout` (pure geometry) is separate from drawing so it can be tested without a window.
"""
from __future__ import annotations

import os
import time
from collections import Counter, deque
from pathlib import Path

from simulator.car import CarPhase
from simulator.config import BuildingSpec
from simulator.events import Event, EventKind
from simulator.palette import AXIS, GRID, INK, INK_2, PLANE, SERIES, SURFACE, mix, rgb

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402  (after the env var that silences pygame's banner)


class Layout:
    """Where things go on screen. Floors are drawn bottom-up; y grows downwards."""

    HEADER = 70
    FOOTER = 96
    MARGIN = 16
    LABEL_W = 44          # floor numbers
    WAIT_W = 46           # waiting passengers, left of each shaft
    SHAFT_W = 66
    GAP = 46            # room for the load label right of each shaft

    def __init__(self, building: BuildingSpec, max_height: int = 900):
        self.building = building
        self.floors = list(building.floors)
        n = len(self.floors)
        self.floor_h = max(16, min(40, (max_height - self.HEADER - self.FOOTER - 2 * self.MARGIN) // n))
        self.width = max(560, self.MARGIN * 2 + self.LABEL_W
                         + len(building.elevators) * (self.WAIT_W + self.SHAFT_W + self.GAP))
        self.height = self.HEADER + self.MARGIN + n * self.floor_h + self.MARGIN + self.FOOTER
        self._bottom = self.HEADER + self.MARGIN + n * self.floor_h      # y of the lowest floor's bottom line

    def floor_bottom_y(self, floor: float) -> float:
        """y of the bottom line of a floor; fractional floors (a moving car) are interpolated."""
        return self._bottom - (floor - self.floors[0]) * self.floor_h

    def floor_top_y(self, floor: float) -> float:
        return self.floor_bottom_y(floor) - self.floor_h

    def shaft_x(self, car_index: int) -> int:
        return self.MARGIN + self.LABEL_W + car_index * (self.WAIT_W + self.SHAFT_W + self.GAP) + self.WAIT_W

    def waiting_x(self, car_index: int) -> int:
        return self.shaft_x(car_index) - self.WAIT_W


class SimulationView:
    def __init__(self, building: BuildingSpec, speed: float = 10.0, fps: int = 30, max_height: int = 900):
        """`speed` = simulation seconds per wall-clock second; <= 0 means as fast as possible."""
        self.layout = Layout(building, max_height)
        self.speed = speed
        self.fps = fps
        self.closed = False
        self.paused = False
        self._recent: deque[Event] = deque(maxlen=4)
        self._wall0: float | None = None
        self._sim0 = 0.0
        self._last_draw = 0.0
        pygame.init()
        pygame.display.set_caption(f"Elevators – {building.name}")
        self.screen = pygame.display.set_mode((self.layout.width, self.layout.height))
        self.font = pygame.font.SysFont("segoeui,arial,dejavusans", 15)
        self.small = pygame.font.SysFont("segoeui,arial,dejavusans", 12)
        self.bold = pygame.font.SysFont("segoeui,arial,dejavusans", 17, bold=True)

    # ---------- SimulationObserver ----------

    def on_event(self, event: Event) -> None:
        if event.kind is not EventKind.ASSIGN:
            self._recent.append(event)

    def on_tick(self, sim) -> None:
        self._handle_input(sim)
        while self.paused and not self.closed:
            self._draw(sim)
            pygame.time.wait(1000 // self.fps)
            self._handle_input(sim)
        if self.closed:
            return
        now_wall = time.perf_counter()
        if now_wall - self._last_draw >= 1 / self.fps:
            self._draw(sim)
            self._last_draw = now_wall
        self._pace(sim.now)

    def should_stop(self) -> bool:
        return self.closed

    def close(self) -> None:
        pygame.quit()

    def save_screenshot(self, sim, path: Path | str) -> None:
        self._draw(sim)
        pygame.image.save(self.screen, str(path))

    # ---------- input and pacing ----------

    def _handle_input(self, sim) -> None:
        for e in pygame.event.get():
            if e.type == pygame.QUIT or (e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE):
                self.closed = True
                self.paused = False
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE:
                self.paused = not self.paused
                self._wall0 = None                      # restart pacing after a pause
            elif e.type == pygame.KEYDOWN and e.key in (pygame.K_UP, pygame.K_DOWN) and self.speed > 0:
                self.speed = self.speed * 2 if e.key == pygame.K_UP else max(0.25, self.speed / 2)
                self._wall0 = None

    def _pace(self, sim_now: float) -> None:
        """Keep simulation time at `speed` × wall time; if we fall behind, don't try to catch up."""
        if self.speed <= 0:
            return
        if self._wall0 is None:
            self._wall0, self._sim0 = time.perf_counter(), sim_now
            return
        delay = self._wall0 + (sim_now - self._sim0) / self.speed - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        elif delay < -0.5:
            self._wall0, self._sim0 = time.perf_counter(), sim_now

    # ---------- drawing ----------

    def _text(self, text: str, pos, color=INK, font=None, anchor: str = "topleft") -> None:
        surf = (font or self.font).render(text, True, rgb(color) if isinstance(color, str) else color)
        rect = surf.get_rect(**{anchor: pos})
        self.screen.blit(surf, rect)

    def _draw(self, sim) -> None:
        L = self.layout
        self.screen.fill(rgb(PLANE))
        self._draw_header(sim)
        self._draw_floors()
        for i, car in enumerate(sim.cars):
            self._draw_shaft(i, car)
            self._draw_waiting(i, car)
            self._draw_car(i, car, sim.now)
        self._draw_footer()
        pygame.display.flip()

    def _draw_header(self, sim) -> None:
        L = self.layout
        pygame.draw.rect(self.screen, rgb(SURFACE), (0, 0, L.width, L.HEADER))
        pygame.draw.line(self.screen, rgb(GRID), (0, L.HEADER - 1), (L.width, L.HEADER - 1))
        delivered = [p for p in sim.passengers if p.dropoff_time is not None]
        riding = sum(c.persons for c in sim.cars)
        waiting = sum(len(c.waiting) for c in sim.cars)
        avg = (sum(p.dropoff_time - p.first_request_time for p in delivered) / len(delivered)) if delivered else None
        speed = "max" if self.speed <= 0 else f"×{self.speed:g}"
        state = "  PAUSED" if self.paused else ""
        self._text(f"t = {sim.now:7.1f} s   speed {speed}{state}", (L.MARGIN, 10), font=self.bold)
        stats = (f"delivered {len(delivered)}   riding {riding}   waiting {waiting}   "
                 f"avg total {avg:.1f} s" if avg is not None else
                 f"delivered 0   riding {riding}   waiting {waiting}")
        self._text(stats, (L.MARGIN, 38), color=INK_2)
        self._text("space pause · ↑↓ speed · Esc stop", (L.width - L.MARGIN, 14), color=INK_2,
                   font=self.small, anchor="topright")

    def _draw_floors(self) -> None:
        L = self.layout
        lobby = L.building.lobby_floor
        right = L.width - L.MARGIN
        for f in L.floors:
            y = L.floor_bottom_y(f)
            pygame.draw.line(self.screen, rgb(GRID), (L.MARGIN, y), (right, y))
            label = f"{f}" + (" L" if f == lobby else "")
            self._text(label, (L.MARGIN + L.LABEL_W - 8, y - L.floor_h / 2), color=INK if f == lobby else INK_2,
                       font=self.small, anchor="midright")

    def _draw_shaft(self, i: int, car) -> None:
        L = self.layout
        x = L.shaft_x(i)
        top, bottom = L.floor_top_y(L.floors[-1]), L.floor_bottom_y(L.floors[0])
        pygame.draw.rect(self.screen, rgb(SURFACE), (x, top, L.SHAFT_W, bottom - top))
        for f in L.floors:
            if not car.spec.serves(f):                    # floor this car skips: shaded
                pygame.draw.rect(self.screen, rgb(GRID), (x, L.floor_top_y(f) + 1, L.SHAFT_W, L.floor_h - 1))
        pygame.draw.rect(self.screen, rgb(AXIS), (x, top, L.SHAFT_W, bottom - top), width=1)
        self._text(car.id, (x + L.SHAFT_W / 2, top - 4), font=self.small, color=INK_2, anchor="midbottom")

    def _draw_waiting(self, i: int, car) -> None:
        L = self.layout
        color = SERIES[i % len(SERIES)]
        groups = Counter((p.src, p.direction) for p in car.waiting)
        per_floor: dict[int, list[tuple[int, int]]] = {}
        for (src, d), n in groups.items():
            per_floor.setdefault(src, []).append((d, n))
        for floor, items in per_floor.items():
            text = " ".join(f"{n}{'▲' if d > 0 else '▼'}" for d, n in sorted(items, reverse=True))
            y = L.floor_bottom_y(floor) - L.floor_h / 2
            pygame.draw.circle(self.screen, rgb(color), (L.waiting_x(i) + 7, y), 4)
            self._text(text, (L.waiting_x(i) + 14, y), font=self.small, anchor="midleft")

    def _draw_car(self, i: int, car, now: float) -> None:
        L = self.layout
        color = SERIES[i % len(SERIES)]
        pad = 4
        x = L.shaft_x(i) + pad
        w = L.SHAFT_W - 2 * pad
        y = L.floor_top_y(car.position(now)) + 2
        h = L.floor_h - 3
        pygame.draw.rect(self.screen, rgb(color), (x, y, w, h), border_radius=4)
        opening = car.doors_open_fraction(now)
        if opening > 0:                                   # inner cabin visible between the sliding doors
            gap = (w - 8) * opening
            pygame.draw.rect(self.screen, mix(color, SURFACE, 0.75), (x + w / 2 - gap / 2, y + 3, gap, h - 6))
        load = f"{car.persons}/{car.spec.max_persons}"      # beside the shaft: readable whatever the doors do
        self._text(load, (L.shaft_x(i) + L.SHAFT_W + 5, y + h / 2), font=self.small, anchor="midleft")
        if car.phase is CarPhase.MOVING and car.target is not None:   # where it is heading (R7)
            ty = L.floor_bottom_y(car.target) - L.floor_h / 2
            pygame.draw.circle(self.screen, rgb(color), (L.shaft_x(i) + L.SHAFT_W - 6, ty), 3)

    def _draw_footer(self) -> None:
        L = self.layout
        y0 = L.height - L.FOOTER + 8
        pygame.draw.line(self.screen, rgb(GRID), (0, y0 - 8), (L.width, y0 - 8))
        self._text("recent stops", (L.MARGIN, y0), color=INK_2, font=self.small)
        for k, e in enumerate(reversed(self._recent)):
            verb = "picked up" if e.kind is EventKind.PICKUP else "dropped off"
            self._text(f"{e.time_s:7.1f} s  {e.elevator_id} {verb} {e.request_id} at floor {e.floor}",
                       (L.MARGIN, y0 + 18 + 17 * k), font=self.small)

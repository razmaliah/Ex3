"""Result charts for the report (low-level design §3.2.9). Static PNGs, light theme.

Uses matplotlib's object API (`Figure`), not pyplot: no GUI backend, no global state, safe in tests and CI.
Style: categorical colors in a fixed order (a run keeps its color in every chart), thin marks,
hairline grid, text in neutral inks, a legend plus a few direct labels.
"""
from __future__ import annotations

from pathlib import Path

from functools import wraps

from matplotlib import font_manager, rc_context
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator

from simulator.metrics import MetricsAnalyzer

# categorical slots, fixed order (validated colorblind-safe for adjacent series); runs are colored by position
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"
SURFACE = "#ffffff"
FONT_CHOICES = ["Segoe UI", "Helvetica", "Arial", "DejaVu Sans"]   # system sans first; DejaVu ships with matplotlib


def _font() -> str:
    installed = {f.name for f in font_manager.fontManager.ttflist}
    return next((name for name in FONT_CHOICES if name in installed), "DejaVu Sans")


def _styled(plot):
    """Run a plot function with one available sans font for all text (no per-glyph fallback warnings)."""
    @wraps(plot)
    def wrapper(*args, **kwargs):
        with rc_context({"font.family": _font()}):
            return plot(*args, **kwargs)
    return wrapper


def _color(i: int) -> str:
    if i >= len(SERIES):
        raise ValueError(f"at most {len(SERIES)} runs per chart; fold the rest or use several charts")
    return SERIES[i]


def _new_figure(width: float, height: float) -> tuple[Figure, object]:
    fig = Figure(figsize=(width, height), dpi=150, facecolor=SURFACE)
    ax = fig.add_subplot()
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=8, length=0, pad=4)
    ax.set_axisbelow(True)
    return fig, ax


def _header(fig, title: str, subtitle: str) -> None:
    """Title and subtitle in the figure's top band, left-aligned, above the legend row."""
    fig.text(0.01, 0.985, title, fontsize=11, color=INK, fontweight="bold", va="top")
    fig.text(0.01, 0.985 - 0.30 / fig.get_figheight(), subtitle, fontsize=8, color=INK_2, va="top")


@_styled
def plot_total_time_hist(runs: dict[str, MetricsAnalyzer], out: Path | str, bins: int = 30) -> None:
    """Distribution of total time per passenger: one outline per run, dashed line at its mean."""
    data = {name: [p.total for p in a.passenger_times()] for name, a in runs.items()}
    values = [v for vs in data.values() for v in vs]
    if not values:
        raise ValueError("no delivered passengers to plot")
    lo, hi = 0.0, max(values)
    edges = [lo + (hi - lo) * i / bins for i in range(bins + 1)]

    fig, ax = _new_figure(7.5, 4.4)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    for i, (name, vs) in enumerate(data.items()):
        label = f"{name}  (avg {sum(vs) / len(vs):.1f} s)" if vs else f"{name}  (none delivered)"
        ax.hist(vs, bins=edges, histtype="step", linewidth=2, color=_color(i), label=label)
        if vs:
            ax.axvline(sum(vs) / len(vs), color=_color(i), linewidth=1.2, linestyle=(0, (4, 3)))
    ax.set_xlim(lo, hi * 1.02)
    ax.set_xlabel("total time per passenger (s)  =  DROPOFF − first ASSIGN", color=INK_2, fontsize=8)
    ax.set_ylabel("passengers", color=INK_2, fontsize=8)
    ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    ax.legend(frameon=False, fontsize=8, labelcolor=INK, loc="lower left", bbox_to_anchor=(0, 1.0),
              ncol=len(data), borderaxespad=0.2, handlelength=1.5)
    n = ", ".join(f"{name} n={len(vs)}" for name, vs in data.items())
    _header(fig, "Total time per passenger", f"Dashed line = the run's mean.  {n}")
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.55 / fig.get_figheight()))
    fig.savefig(out)


@_styled
def plot_comparison_bars(runs: dict[str, MetricsAnalyzer], out: Path | str) -> None:
    """Average total time per run, split into waiting + riding (total = wait + ride exactly)."""
    rows = MetricsAnalyzer.compare(runs)
    if not rows:
        raise ValueError("no runs to plot")
    names = [r["run"] for r in rows]
    waits = [r["avg_wait"] for r in rows]
    rides = [r["avg_ride"] for r in rows]
    y = list(range(len(rows)))[::-1]                     # first run on top

    fig, ax = _new_figure(7.5, 1.4 + 0.55 * len(rows))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    bar = dict(height=0.55, edgecolor=SURFACE, linewidth=2)   # 2px surface gap between segments
    ax.barh(y, waits, color=SERIES[0], label="waiting (ASSIGN → PICKUP)", **bar)
    ax.barh(y, rides, left=waits, color=SERIES[1], label="riding (PICKUP → DROPOFF)", **bar)
    right = max(w + r for w, r in zip(waits, rides))
    for yi, w, r in zip(y, waits, rides):
        ax.text(w + r + right * 0.01, yi, f"{w + r:.1f} s", va="center", fontsize=8, color=INK)
    ax.set_yticks(y, names)
    ax.tick_params(axis="y", labelsize=9, labelcolor=INK)
    ax.set_xlim(0, right * 1.12)
    ax.set_xlabel("average time per passenger (s)", color=INK_2, fontsize=8)
    ax.legend(frameon=False, fontsize=8, labelcolor=INK, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2,
              borderaxespad=0.2)
    fig.suptitle("Average total time = waiting + riding", x=0.01, ha="left", fontsize=11, color=INK,
                 fontweight="bold")
    fig.tight_layout()
    fig.savefig(out)

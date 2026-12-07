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

from simulator.palette import AXIS, GRID, INK, INK_2, SERIES, SURFACE   # runs are colored by position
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


def _style_axes(ax) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=8, length=0, pad=4)
    ax.set_axisbelow(True)


@_styled
def plot_experiment_grid(summary: list[dict], out: Path | str, metric: str = "avg_total") -> None:
    """Small multiples: one panel per traffic profile, load on x, one bar per strategy (mean, error bar = std).

    `summary` rows come from experiments.summarize(); only grid scenarios named "<profile>-<level>" are drawn.
    """
    levels = ["low", "medium", "high"]
    cells = {}
    for r in summary:
        profile, _, level = r["scenario"].rpartition("-")
        if level in levels and profile:
            cells[(profile, level, r["strategy"])] = (r[f"{metric}_mean"], r[f"{metric}_std"])
    profiles = list(dict.fromkeys(p for p, _, _ in cells))
    strategies = list(dict.fromkeys(s for _, _, s in cells))
    if not profiles:
        raise ValueError("no grid scenarios (<profile>-low|medium|high) in the summary")
    top = max(m + s for m, s in cells.values()) * 1.08

    fig = Figure(figsize=(2.2 * len(profiles) + 0.6, 3.6), dpi=150, facecolor=SURFACE)
    axes = fig.subplots(1, len(profiles), sharey=True, squeeze=False)[0]
    width = 0.8 / len(strategies)
    for ax, profile in zip(axes, profiles):
        _style_axes(ax)
        ax.grid(axis="y", color=GRID, linewidth=0.8)
        for k, strategy in enumerate(strategies):
            xs, ys, es = [], [], []
            for i, level in enumerate(levels):
                if (profile, level, strategy) in cells:
                    m, s = cells[(profile, level, strategy)]
                    xs.append(i - 0.4 + width * (k + 0.5)); ys.append(m); es.append(s)
            ax.bar(xs, ys, width=width, color=_color(k), edgecolor=SURFACE, linewidth=2,
                   label=strategy if ax is axes[0] else None)
            ax.errorbar(xs, ys, yerr=es, fmt="none", ecolor=INK_2, elinewidth=1, capsize=2)
        ax.set_xticks(range(len(levels)), levels)
        ax.set_title(profile, fontsize=9, color=INK, loc="left")
        ax.set_ylim(0, top)
    axes[0].set_ylabel(f"{metric.replace('_', ' ')} (s)", color=INK_2, fontsize=8)
    fig.legend(frameon=False, fontsize=8, labelcolor=INK, loc="upper right", ncol=len(strategies),
               bbox_to_anchor=(0.99, 0.99))
    _header(fig, "Average total time by traffic profile and load",
            "Mean over seeds; error bar = std. Same passengers for every strategy.")
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.55 / fig.get_figheight()))
    fig.savefig(out)


@_styled
def plot_improvement(gains: list[dict], out: Path | str, method: str = "marginal", baseline: str = "nearest") -> None:
    """One horizontal bar per scenario: % lower average total time of `method` vs `baseline` (paired by seed)."""
    if not gains:
        raise ValueError("nothing to plot")
    names = [g["scenario"] for g in gains][::-1]
    values = [g["improvement_pct_mean"] for g in gains][::-1]
    errors = [g["improvement_pct_std"] for g in gains][::-1]
    fig, ax = _new_figure(7.5, 1.2 + 0.26 * len(gains))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    colors = [SERIES[0] if v >= 0 else SERIES[7] for v in values]
    ax.barh(range(len(names)), values, height=0.6, color=colors, edgecolor=SURFACE, linewidth=1)
    ax.errorbar(values, range(len(names)), xerr=errors, fmt="none", ecolor=INK_2, elinewidth=1, capsize=2)
    ax.axvline(0, color=AXIS, linewidth=1)
    ax.set_yticks(range(len(names)), names)
    ax.tick_params(axis="y", labelsize=8, labelcolor=INK)
    span = max(1.0, max(abs(v) + e for v, e in zip(values, errors)) * 1.25)   # ≥ 1 % even if all are 0
    ax.set_xlim(min(0, min(v - e for v, e in zip(values, errors)) * 1.25), span)
    for y, v in enumerate(values):
        ax.text(v + (span * 0.01 if v >= 0 else -span * 0.01), y + 0.32, f"{v:+.1f}%", fontsize=7, color=INK,
                ha="left" if v >= 0 else "right", va="center")
    ax.set_xlabel(f"lower average total time with {method} vs {baseline} (%)", color=INK_2, fontsize=8)
    _header(fig, f"How much {method} improves on {baseline}",
            "Positive = passengers arrive sooner. Mean over seeds; error bar = std.")
    fig.tight_layout(rect=(0, 0, 1, 1 - 0.55 / fig.get_figheight()))
    fig.savefig(out)
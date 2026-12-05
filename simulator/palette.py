"""Colors shared by the charts and the GUI, so a run / a car keeps one color everywhere.

SERIES is a categorical palette in a fixed order, validated to stay distinguishable for adjacent series under
common color-vision deficiencies. Assign it by position, never cycle it.
"""
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK = "#191919"          # primary text
INK_2 = "#666666"        # secondary text, axis titles
GRID = "#e7e7e7"         # hairlines
AXIS = "#c2c2c2"         # baselines
SURFACE = "#ffffff"
PLANE = "#f9f9f9"        # background behind surfaces


def rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(hex_color: str, other: str, t: float) -> tuple[int, int, int]:
    """Blend two colors: t = 0 → hex_color, t = 1 → other."""
    a, b = rgb(hex_color), rgb(other)
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))

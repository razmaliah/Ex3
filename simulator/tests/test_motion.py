import math

import pytest

from simulator.motion import position_at, travel_time

V, A = 0.8, 0.3          # E1 in config/example.config.json → reaches v_max after v²/a ≈ 2.13 floors


def test_zero_distance():
    assert travel_time(0, V, A) == 0.0


def test_short_trip_is_triangular():
    # 1 floor < v²/a: never reaches max speed
    assert travel_time(1, V, A) == pytest.approx(2 * math.sqrt(1 / A))


def test_long_trip_is_trapezoidal():
    assert travel_time(10, V, A) == pytest.approx(10 / V + V / A)


def test_formulas_meet_at_the_threshold():
    threshold = V * V / A
    assert travel_time(threshold, V, A) == pytest.approx(2 * math.sqrt(threshold / A))


def test_direction_does_not_matter():
    assert travel_time(-7, V, A) == travel_time(7, V, A)


@pytest.mark.parametrize("start,end", [(0, 10), (10, 0), (0, 1), (5, -2)])
def test_position_endpoints_and_symmetry(start, end):
    total = travel_time(end - start, V, A)
    assert position_at(0, start, end, V, A) == start
    assert position_at(total, start, end, V, A) == end
    assert position_at(total + 5, start, end, V, A) == end
    # symmetric profile → halfway in time is halfway in distance
    assert position_at(total / 2, start, end, V, A) == pytest.approx((start + end) / 2)


def test_position_is_monotonic():
    total = travel_time(10, V, A)
    points = [position_at(total * i / 50, 0, 10, V, A) for i in range(51)]
    assert points == sorted(points)

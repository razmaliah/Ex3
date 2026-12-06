#include <doctest.h>

#include <cmath>

#include "alloc/motion.h"
#include "test_util.h"

using alloc::travelTime;

TEST_CASE("travel time: zero distance") { CHECK(travelTime(0, 1, 0.5) == 0.0); }

TEST_CASE("travel time: reaches max speed (trapezoid)") {
    // v^2/a = 2: for d >= 2, t = d/v + v/a = d + 2
    CHECK(travelTime(2, 1, 0.5) == doctest::Approx(4.0));
    CHECK(travelTime(9, 1, 0.5) == doctest::Approx(11.0));
}

TEST_CASE("travel time: short hop (triangle)") {
    CHECK(travelTime(1, 1, 0.5) == doctest::Approx(2 * std::sqrt(2.0)));   // 2.83
}

TEST_CASE("travel time: direction does not matter") { CHECK(travelTime(-5, 1, 0.5) == travelTime(5, 1, 0.5)); }

TEST_CASE("travel time: continuous at the switch point") {
    CHECK(travelTime(2 - 1e-9, 1, 0.5) == doctest::Approx(travelTime(2, 1, 0.5)).epsilon(1e-6));
}

TEST_CASE("shared motion cases (tests/shared/motion_cases.json)") {
    const JsonDocument doc = testutil::loadRepoJson("tests/shared/motion_cases.json");
    JsonArrayConst cases = doc["cases"].as<JsonArrayConst>();
    REQUIRE(cases.size() > 0);
    for (JsonObjectConst c : cases) {
        const double d = c["distance"], v = c["v_max"], a = c["accel"], expected = c["expected"];
        CAPTURE(d);
        CAPTURE(v);
        CAPTURE(a);
        CHECK(std::fabs(travelTime(d, v, a) - expected) <= 1e-9);
    }
}

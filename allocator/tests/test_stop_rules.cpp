// tests/shared/stop_order_cases.json: the same file the Python tests read (simulator/tests/test_stop_rules.py).
#include <doctest.h>

#include "alloc/stop_rules.h"
#include "test_util.h"

using namespace alloc;

TEST_CASE("shared stop-order cases") {
    const JsonDocument doc = testutil::loadRepoJson("tests/shared/stop_order_cases.json");
    JsonArrayConst cases = doc["cases"].as<JsonArrayConst>();
    REQUIRE(cases.size() > 0);
    for (JsonObjectConst c : cases) {
        const std::string name = c["name"].as<const char*>();
        CAPTURE(name);
        std::vector<int> riders;
        for (int f : c["riders"].as<JsonArrayConst>()) riders.push_back(f);
        std::vector<Call> waiting;
        for (JsonArrayConst p : c["waiting"].as<JsonArrayConst>()) waiting.push_back({p[0].as<int>(), p[1].as<int>()});
        std::vector<int> expected;
        for (int f : c["expected"].as<JsonArrayConst>()) expected.push_back(f);

        const int floor = c["floor"], direction = c["direction"];
        std::vector<int> got;
        if (c["target"].is<int>())
            got = plannedStops(floor, direction, riders, waiting, c["target"].as<int>(), direction);
        else
            got = plannedStops(floor, direction, riders, waiting);
        CHECK(got == expected);
    }
}

TEST_CASE("next stop: none without calls") { CHECK_FALSE(nextStop(3, 1, {}, {}).has_value()); }

TEST_CASE("next stop: a moving car does not count its own floor as ahead") {
    auto n = nextStop(4, 1, {9}, {{4, 8}}, /*atRest=*/false);
    REQUIRE(n.has_value());
    CHECK(n->floor == 9);
    CHECK(n->arrivalDir == 1);
}

TEST_CASE("departure direction") {
    CHECK(departureDir(5, 1, {8}, {}) == 1);          // call ahead: keep going
    CHECK(departureDir(8, 1, {}, {{8, 2}}) == -1);    // turning point
    CHECK(departureDir(5, 1, {}, {{2, 7}}) == 0);     // nothing here or ahead
    CHECK(departureDir(5, 0, {}, {{5, 1}, {5, 9}}) == 1);   // from idle: up first
}

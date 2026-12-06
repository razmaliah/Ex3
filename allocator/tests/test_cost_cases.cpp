// tests/shared/cost_cases.json: hand-computed dry runs. The Python test (simulator/tests/test_cost_cases.py)
// replays the same cases on the real simulator Car, so passing here means the allocator predicts the simulator.
#include <doctest.h>

#include <algorithm>
#include <cmath>
#include <map>
#include <string>

#include "alloc/car_model.h"
#include "test_util.h"

using namespace alloc;

namespace {

constexpr double kTol = 0.01;

ElevatorSpec specFrom(JsonObjectConst car) {
    ElevatorSpec s;
    s.id = "E1";
    for (int f = car["floors"]["min"].as<int>(); f <= car["floors"]["max"].as<int>(); ++f) s.floors.push_back(f);
    s.initialFloor = s.floors.front();
    s.maxSpeed = car["max_speed_floors_per_s"];
    s.acceleration = car["acceleration_floors_per_s2"];
    s.doorOpenS = car["door_open_s"];
    s.doorCloseS = car["door_close_s"];
    s.boarding = {car["boarding_time_mean_s"].as<double>(), 0.0, 0.0};
    s.maxPersons = car["max_persons"];
    s.maxWeightKg = car["max_weight_kg"];
    return s;
}

PlannedPax pax(JsonObjectConst p) {
    return {p["id"].as<const char*>(), p["src"].as<int>(), p["dst"].as<int>(), p["request_time"].as<double>()};
}

CarModel modelFor(const ElevatorSpec& spec, JsonObjectConst c) {
    CarModel car(spec);
    car.placeAtRest(c["floor"], c["direction"], c["now"]);
    for (JsonObjectConst p : c["riding"].as<JsonArrayConst>()) car.addRiding(pax(p));
    for (JsonObjectConst p : c["waiting"].as<JsonArrayConst>()) car.addWaiting(pax(p));
    return car;
}

}  // namespace

TEST_CASE("shared cost cases") {
    const JsonDocument doc = testutil::loadRepoJson("tests/shared/cost_cases.json");
    const ElevatorSpec spec = specFrom(doc["car"]);
    std::map<std::string, double> costs;

    for (JsonObjectConst c : doc["cases"].as<JsonArrayConst>()) {
        const std::string name = c["name"].as<const char*>();
        CAPTURE(name);
        const CarModel car = modelFor(spec, c);
        const DryRun run = car.dryRun(c["now"]);
        JsonObjectConst exp = c["expected"];

        for (JsonPairConst kv : exp["pickup_eta"].as<JsonObjectConst>()) {
            CAPTURE(kv.key().c_str());
            REQUIRE(run.pickupEta.count(kv.key().c_str()) == 1);
            CHECK(std::abs(run.pickupEta.at(kv.key().c_str()) - kv.value().as<double>()) <= kTol);
        }
        CHECK(run.pickupEta.size() == exp["pickup_eta"].as<JsonObjectConst>().size());
        for (JsonPairConst kv : exp["dropoff_eta"].as<JsonObjectConst>()) {
            CAPTURE(kv.key().c_str());
            REQUIRE(run.dropoffEta.count(kv.key().c_str()) == 1);
            CHECK(std::abs(run.dropoffEta.at(kv.key().c_str()) - kv.value().as<double>()) <= kTol);
        }
        CHECK(run.dropoffEta.size() == exp["dropoff_eta"].as<JsonObjectConst>().size());
        for (JsonPairConst kv : exp["persons_at_pickup"].as<JsonObjectConst>()) {
            CAPTURE(kv.key().c_str());
            REQUIRE(run.personsAtPickup.count(kv.key().c_str()) == 1);
            CHECK(run.personsAtPickup.at(kv.key().c_str()) == kv.value().as<int>());
        }
        const double n = static_cast<double>(std::max<std::size_t>(1, run.dropoffEta.size()));
        CHECK(std::abs(run.cost - exp["cost"].as<double>()) <= kTol * n);
        costs[name] = run.cost;
    }

    for (JsonObjectConst m : doc["marginal"].as<JsonArrayConst>()) {
        CAPTURE(m["name"].as<const char*>());
        const double delta = costs.at(m["with"].as<const char*>()) - costs.at(m["without"].as<const char*>());
        CHECK(std::abs(delta - m["delta"].as<double>()) <= 0.05);
    }
}

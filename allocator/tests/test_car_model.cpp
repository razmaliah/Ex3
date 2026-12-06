// CarModel: tracking the real car from ElevatorState reports (low-level design §3.3.3).
// Each scenario feeds the reports the simulator would send and checks the model's picture.
#include <doctest.h>

#include <string>
#include <utility>
#include <vector>

#include "alloc/car_model.h"
#include "test_util.h"

using namespace alloc;

namespace {

ElevatorState report(double t, int floor, std::vector<int> queue, int persons) {
    ElevatorState s;
    s.elevatorId = "E1";
    s.timeS = t;
    s.floor = floor;
    s.queue = std::move(queue);
    s.persons = persons;
    s.loadKg = persons * kPassengerWeightKg;
    return s;
}

Request req(const std::string& id, double t, int src, int dst) { return {id, t, src, dst}; }

}  // namespace

TEST_CASE("a new car is idle at its initial floor") {
    CarModel car(testutil::makeSpec("E1", 0, 10, 4));
    CHECK(car.floor() == 4);
    CHECK(car.idle());
    CHECK(car.plannedStops().empty());
    CHECK(car.dryRun(0).cost == 0);
}

TEST_CASE("withPassenger is a copy") {
    CarModel car(testutil::makeSpec("E1"));
    const CarModel what = car.withPassenger(req("R1", 0, 3, 7));
    CHECK(car.idle());
    CHECK(what.waiting().size() == 1);
}

TEST_CASE("tracks one passenger: departure, pickup, drop-off") {
    CarModel car(testutil::makeSpec("E1"));
    car.addPassenger(req("R1", 0, 3, 7));

    car.applyState(report(1.0, 0, {3, 7}, 0));            // just left floor 0
    REQUIRE(car.target().has_value());
    CHECK(*car.target() == 3);

    // committed car (R7): leaves at 0, travel 0->3 = 5 s, doors 2 s, board 1 s, close 2 s, 3->7 = 6 s, doors 2 s
    CHECK(car.dryRun(1.0).dropoffEta.at("R1") == doctest::Approx(18.0));

    car.applyState(report(7.1, 3, {7}, 1));               // stop at 3, R1 entered
    CHECK_FALSE(car.target().has_value());
    REQUIRE(car.riding().size() == 1);
    CHECK(car.waiting().empty());

    car.applyState(report(20.0, 7, {}, 0));               // stop at 7, R1 left
    CHECK(car.idle());
    CHECK(car.floor() == 7);
    CHECK(car.reconcileMisses() == 0);
}

TEST_CASE("a passenger who does not fit is left behind (R5)") {
    CarModel car(testutil::makeSpec("E1", 0, 10, 0, /*maxPersons=*/1));
    car.addPassenger(req("P1", 0, 2, 5));
    car.addPassenger(req("P2", 0, 2, 5));

    car.applyState(report(6.0, 2, {5}, 1));               // stop at 2: only P1 fits
    REQUIRE(car.riding().size() == 1);
    CHECK(car.riding()[0].requestId == "P1");
    CHECK(car.waiting().empty());                          // P2 will come back with a new request id
    CHECK(car.reconcileMisses() == 0);
}

TEST_CASE("the car committed before the newest passenger was assigned (R7)") {
    CarModel car(testutil::makeSpec("E1"));
    car.addPassenger(req("A", 0.0, 8, 10));               // the car leaves for 8 at once
    car.addPassenger(req("B", 0.5, 4, 6));                // too late to change its target

    car.applyState(report(3.0, 2, {8, 10, 4, 6}, 0));
    REQUIRE(car.target().has_value());
    CHECK(*car.target() == 8);
    CHECK(car.reconcileMisses() == 0);
}

TEST_CASE("the car had not left yet and took a new call at its floor") {
    CarModel car(testutil::makeSpec("E1"));
    car.addPassenger(req("R1", 0, 3, 9));
    car.applyState(report(1.0, 0, {3, 9}, 0));
    car.applyState(report(7.1, 3, {9}, 1));               // stop at 3; doors estimated closed at 10.1
    car.applyState(report(10.2, 3, {9}, 1));              // the model now assumes the car left for 9
    REQUIRE(car.target().has_value());
    CHECK(*car.target() == 9);

    car.addPassenger(req("X", 10.2, 3, 8));
    car.applyState(report(10.3, 3, {3, 8, 9}, 1));        // boarding was slow: the car reopens for X
    REQUIRE(car.target().has_value());
    CHECK(*car.target() == 3);
    CHECK(car.reconcileMisses() == 0);
}

TEST_CASE("an empty car loses its direction once the doors are closed") {
    CarModel car(testutil::makeSpec("E1"));
    car.placeAtRest(5, 1, 10.0);                           // doors close at 10
    car.addPassenger(req("D", 12.0, 3, 0));
    CHECK(car.direction() == 0);
    CHECK(car.plannedStops() == std::vector<int>{3, 0});
}

TEST_CASE("a report the rules cannot explain rebuilds the model and is counted") {
    CarModel car(testutil::makeSpec("E1"));
    car.addPassenger(req("R1", 0, 3, 7));
    car.applyState(report(1.0, 5, {2}, 0));                // nonsense for this model
    CHECK(car.reconcileMisses() == 1);
    CHECK(car.floor() == 5);
    CHECK(car.plannedStops() == std::vector<int>{2});      // not R1's stops: R1 is no longer expected
}

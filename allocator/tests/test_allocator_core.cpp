// Strategies, room filter, eligibility and tie-break (allocation method §5.5-5.7, low-level design §3.4).
#include <doctest.h>

#include <string>
#include <vector>

#include "alloc/allocator_core.h"
#include "test_util.h"

using namespace alloc;

namespace {

// The worked example of docs/05_allocation_method.md §5.7.
struct DocExample {
    CarModel a{testutil::makeSpec("A", 0, 10, 2)};
    CarModel b{testutil::makeSpec("B", 0, 10, 0)};
    Request r{"R", 0.0, 3, 9};
    DocExample() {
        a.placeAtRest(2, 1, 0.0);
        for (const char* id : {"A1", "A2", "A3", "A4"}) a.addRiding({id, 0, 9, 0.0});
    }
    std::vector<Candidate> candidates() const { return {evaluateCar(a, 0, r), evaluateCar(b, 1, r)}; }
};

SimulationConfig twoCars() {
    SimulationConfig cfg;
    cfg.building.name = "test";
    for (int f = 0; f <= 10; ++f) cfg.building.floors.push_back(f);
    cfg.building.elevators = {testutil::makeSpec("E1"), testutil::makeSpec("E2")};
    return cfg;
}

}  // namespace

TEST_CASE("doc §5.7: marginal cost chooses B, nearest car chooses A") {
    DocExample ex;
    const auto c = ex.candidates();
    CHECK(MarginalCostStrategy().score(ex.r, c[0]) == doctest::Approx(45.14).epsilon(0.001));
    CHECK(MarginalCostStrategy().score(ex.r, c[1]) == doctest::Approx(20.0));
    CHECK(NearestCarStrategy().score(ex.r, c[0]) == 1);
    CHECK(NearestCarStrategy().score(ex.r, c[1]) == 3);
    CHECK(chooseCar(MarginalCostStrategy(), ex.r, c) == 1);
    CHECK(chooseCar(NearestCarStrategy(), ex.r, c) == 0);
}

TEST_CASE("nearest car: a car moving away must turn first") {
    CarModel car(testutil::makeSpec("E1"));
    car.placeAtRest(5, 1, 0.0);
    car.addRiding({"X", 0, 9, 0.0});                       // going up to 9
    const Request r{"R", 0.0, 3, 0};                         // behind the car
    CHECK(NearestCarStrategy().score(r, evaluateCar(car, 0, r)) == 4 + 6);   // 5 -> 9 -> 3
}

TEST_CASE("tie-break: identical idle cars -> config order") {
    CarModel a(testutil::makeSpec("E1")), b(testutil::makeSpec("E2"));
    const Request r{"R", 0.0, 4, 8};
    const std::vector<Candidate> c{evaluateCar(a, 0, r), evaluateCar(b, 1, r)};
    CHECK(chooseCar(MarginalCostStrategy(), r, c) == 0);
    CHECK(chooseCar(NearestCarStrategy(), r, c) == 0);
}

TEST_CASE("tie-break: within 0.5 s the earlier pickup wins") {
    // Main scores 0.4 s apart count as equal; then the earlier pickup (car 1, already at floor 4) wins.
    CarModel a(testutil::makeSpec("E1", 0, 10, 0)), b(testutil::makeSpec("E2", 0, 10, 4));
    const Request r{"R", 0.0, 4, 6};
    std::vector<Candidate> c{evaluateCar(a, 0, r), evaluateCar(b, 1, r)};
    c[0].with.cost = c[1].with.cost + 0.4;                   // car 0 slightly worse, inside the tolerance
    CHECK(c[1].etaPickup < c[0].etaPickup);
    CHECK(chooseCar(MarginalCostStrategy(), r, c) == 1);
    c[0].with.cost = c[1].with.cost - 0.4;                   // car 0 slightly better: still a tie, still car 1
    CHECK(chooseCar(MarginalCostStrategy(), r, c) == 1);
}

TEST_CASE("room: a car that will be full at pickup is skipped while another has room") {
    CarModel small(testutil::makeSpec("S", 0, 10, 3, /*maxPersons=*/1));
    small.placeAtRest(3, 1, 0.0);
    small.addRiding({"X", 0, 9, 0.0});                       // still on board when passing 4
    CarModel far(testutil::makeSpec("F", 0, 10, 0));
    const Request r{"R", 0.0, 4, 8};
    std::vector<Candidate> c{evaluateCar(small, 0, r), evaluateCar(far, 1, r)};
    CHECK_FALSE(c[0].hasRoom);
    CHECK(c[1].hasRoom);
    CHECK(chooseCar(MarginalCostStrategy(), r, c) == 1);

    c[1].hasRoom = false;                                    // nobody has room: choose among all,
    auto all = c;                                            // exactly as if everyone had room
    for (auto& x : all) x.hasRoom = true;
    CHECK(chooseCar(MarginalCostStrategy(), r, c) == chooseCar(MarginalCostStrategy(), r, all));
}

TEST_CASE("room: the weight limit counts 80 kg per person") {
    CarModel car(testutil::makeSpec("E1", 0, 10, 0, /*maxPersons=*/13, /*maxWeightKg=*/1000));
    for (int i = 0; i < 12; ++i) car.addRiding({"P" + std::to_string(i), 0, 9, 0.0});   // 960 kg
    const Request r{"R", 0.0, 0, 5};
    CHECK_FALSE(evaluateCar(car, 0, r).hasRoom);             // 13 x 80 = 1040 > 1000
}

TEST_CASE("core: only cars that serve both floors are candidates") {
    SimulationConfig cfg = twoCars();
    cfg.building.elevators[0].floors = {0, 1, 2};
    AllocatorCore core(makeStrategy("marginal"));
    core.configure(cfg);
    CHECK(core.evaluate({"R", 0, 0, 5}).size() == 1);
    CHECK(core.onRequest({"R", 0, 0, 5}).elevatorId == "E2");
    CHECK_THROWS_AS(core.onRequest({"Z", 0, 3, 3}), ProtocolError);
    cfg.building.elevators[1].floors = {0, 1, 2};
    core.configure(cfg);
    CHECK_THROWS_AS(core.onRequest({"Y", 0, 0, 5}), ProtocolError);
}

TEST_CASE("core: assignments are spread and final") {
    AllocatorCore core(makeStrategy("marginal"));
    core.configure(twoCars());
    CHECK(core.onRequest({"R1", 0, 0, 9}).elevatorId == "E1");
    // E1 now has R1; a second trip from the far end goes to the free car
    CHECK(core.onRequest({"R2", 0, 9, 1}).elevatorId == "E2");
    CHECK(core.cars()[0].assignedCount() == 1);
    CHECK(core.cars()[1].assignedCount() == 1);
}

TEST_CASE("core: state for an unknown elevator is an error; configure resets") {
    AllocatorCore core(makeStrategy("nearest"));
    core.configure(twoCars());
    ElevatorState s;
    s.elevatorId = "nope";
    CHECK_THROWS_AS(core.onState(s), ProtocolError);
    core.onRequest({"R1", 0, 0, 9});
    core.configure(twoCars());
    CHECK(core.cars()[0].idle());
}

TEST_CASE("makeStrategy") {
    CHECK(makeStrategy("nearest")->name() == "nearest");
    CHECK(makeStrategy("marginal")->name() == "marginal");
    CHECK_THROWS_AS(makeStrategy("random"), ProtocolError);
}

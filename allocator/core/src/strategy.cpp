#include "alloc/strategy.h"

#include <algorithm>
#include <cstdlib>

namespace alloc {

double NearestCarStrategy::score(const Request& r, const Candidate& c) const {
    const CarModel& car = *c.car;
    const int floor = car.floor();
    if (car.idle()) return std::abs(floor - r.src);

    const int d = car.direction();
    const int paxDir = sign(r.dst - r.src);
    const bool ahead = (r.src - floor) * d > 0 || (r.src == floor && !car.target());
    if (d != 0 && d == paxDir && ahead) return std::abs(floor - r.src);

    // otherwise: go to the farthest planned stop in the current direction, then come back to src
    int turn = floor;
    for (int f : c.without.stops)
        if ((f - turn) * d > 0) turn = f;
    return std::abs(floor - turn) + std::abs(turn - r.src);
}

double MarginalCostStrategy::score(const Request&, const Candidate& c) const {
    return c.with.cost - c.without.cost;
}

std::unique_ptr<Strategy> makeStrategy(const std::string& name) {
    if (name == "nearest") return std::make_unique<NearestCarStrategy>();
    if (name == "marginal") return std::make_unique<MarginalCostStrategy>();
    throw ProtocolError("unknown strategy '" + name + "' (use nearest or marginal)");
}

}  // namespace alloc

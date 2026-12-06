// Stop-order rules R1-R3 and R7 (low-level design §3.1.1).
// A line-by-line port of simulator/stop_rules.py: the allocator must predict exactly what the simulator's
// cars do, so any change here must be made there too (and in tests/shared/stop_order_cases.json).
//
// drops:   destination floors of the passengers on board, in boarding order.
// waiting: (src, dst) of assigned passengers not picked up yet, in assignment order.
// d:       +1 up, -1 down, 0 idle.
#pragma once

#include <optional>
#include <utility>
#include <vector>

namespace alloc {

struct Call {
    int src, dst;
    int dir() const { return (dst > src) - (dst < src); }
    bool operator==(const Call& o) const { return src == o.src && dst == o.dst; }
};

struct NextStop {
    int floor;
    int arrivalDir;
};

// Next floor to stop at and the direction the car has when it arrives there; nullopt = no calls.
std::optional<NextStop> nextStop(int pos, int d, const std::vector<int>& drops, const std::vector<Call>& waiting,
                                 bool atRest = true);

// Direction the car leaves floor f with. `drops` must already exclude the passengers who exit at f.
int departureDir(int f, int arrivalDir, const std::vector<int>& drops, const std::vector<Call>& waiting);

// All future stops if no new passengers arrive and everyone fits.
// target = nullopt: at rest at `floor` with `direction`. Otherwise committed to `target` (R7), arriving with
// `arrivalDir` (default: the direction of travel, or `direction` when target == floor).
std::vector<int> plannedStops(int floor, int direction, std::vector<int> drops, std::vector<Call> waiting,
                              std::optional<int> target = std::nullopt,
                              std::optional<int> arrivalDir = std::nullopt);

}  // namespace alloc

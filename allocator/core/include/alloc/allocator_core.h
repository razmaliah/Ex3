// The allocator's brain (low-level design §3.3.5): one CarModel per car + a pluggable Strategy.
// Portable C++17, no OS or Arduino headers: the same class runs in the PC host and on the ESP32.
#pragma once

#include <memory>
#include <vector>

#include "alloc/car_model.h"
#include "alloc/strategy.h"
#include "alloc/types.h"

namespace alloc {

// Scores closer than this to the best are treated as equal (low-level design §3.4).
constexpr double kTieToleranceS = 0.5;

// Dry runs with and without r, the room check and the new passenger's pickup ETA for one car.
// The car must serve r.src and r.dst.
Candidate evaluateCar(const CarModel& car, std::size_t index, const Request& r);

// Lowest strategy score among the cars with room (all cars if none has room), then the tie-break of §3.4.
// Returns the chosen Candidate::index. `candidates` must not be empty.
std::size_t chooseCar(const Strategy& strategy, const Request& r, const std::vector<Candidate>& candidates);

class AllocatorCore {
public:
    explicit AllocatorCore(std::unique_ptr<Strategy> strategy);

    void configure(const SimulationConfig& cfg);   // resets all cars to initialFloor, idle, empty
    bool configured() const { return configured_; }
    void onState(const ElevatorState& s);          // throws ProtocolError on an unknown elevator id
    Response onRequest(const Request& r);          // final; adds the passenger to the chosen car

    const std::vector<CarModel>& cars() const { return cars_; }
    const Strategy& strategy() const { return *strategy_; }

    // The evaluated candidates for r (cars that serve src and dst), without deciding.
    std::vector<Candidate> evaluate(const Request& r) const;

private:
    std::unique_ptr<Strategy> strategy_;
    std::vector<CarModel> cars_;
    bool configured_ = false;
};

}  // namespace alloc

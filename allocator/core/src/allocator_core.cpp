#include "alloc/allocator_core.h"

#include <algorithm>
#include <limits>
#include <tuple>

namespace alloc {

namespace {

// Capacity at the moment of pickup (problem definition §1.3, allocation method §5.5). When the sensors show
// more people / weight than the model expects, the extra is assumed to still be there at pickup.
bool hasRoom(const CarModel& car, const DryRun& with, const std::string& requestId) {
    const auto it = with.personsAtPickup.find(requestId);
    if (it == with.personsAtPickup.end()) return true;
    const int modelRiders = static_cast<int>(car.riding().size());
    int persons = it->second;
    if (car.reportedPersons()) persons += std::max(0, *car.reportedPersons() - modelRiders);
    double extraKg = 0;
    if (car.reportedLoadKg()) extraKg = std::max(0.0, *car.reportedLoadKg() - modelRiders * kPassengerWeightKg);
    const auto& spec = car.spec();
    return persons <= spec.maxPersons && persons * kPassengerWeightKg + extraKg <= spec.maxWeightKg + 1e-9;
}

}  // namespace

Candidate evaluateCar(const CarModel& car, std::size_t index, const Request& r) {
    Candidate c;
    c.index = index;
    c.car = &car;
    c.without = car.dryRun(r.timeS);
    c.with = car.withPassenger(r).dryRun(r.timeS);
    c.hasRoom = hasRoom(car, c.with, r.requestId);
    c.etaPickup = c.with.pickupEta.at(r.requestId);
    return c;
}

std::size_t chooseCar(const Strategy& strategy, const Request& r, const std::vector<Candidate>& candidates) {
    std::vector<const Candidate*> pool;
    for (const auto& c : candidates)
        if (c.hasRoom) pool.push_back(&c);
    if (pool.empty())                                   // no car has room: choose among all (§1.3)
        for (const auto& c : candidates) pool.push_back(&c);

    std::vector<double> scores;
    double best = std::numeric_limits<double>::infinity();
    for (const Candidate* c : pool) {
        scores.push_back(strategy.score(r, *c));
        best = std::min(best, scores.back());
    }

    // within the tolerance of the best: earlier pickup, then fewer assigned passengers, then config order
    const Candidate* chosen = nullptr;
    for (std::size_t i = 0; i < pool.size(); ++i) {
        if (scores[i] > best + kTieToleranceS) continue;
        const Candidate* c = pool[i];
        if (!chosen || std::make_tuple(c->etaPickup, c->car->assignedCount(), c->index) <
                           std::make_tuple(chosen->etaPickup, chosen->car->assignedCount(), chosen->index))
            chosen = c;
    }
    return chosen->index;
}

AllocatorCore::AllocatorCore(std::unique_ptr<Strategy> strategy) : strategy_(std::move(strategy)) {}

void AllocatorCore::configure(const SimulationConfig& cfg) {
    cars_.clear();
    for (const auto& spec : cfg.building.elevators) cars_.emplace_back(spec);
    configured_ = true;
}

void AllocatorCore::onState(const ElevatorState& s) {
    for (auto& car : cars_) {
        if (car.spec().id == s.elevatorId) {
            car.applyState(s);
            return;
        }
    }
    throw ProtocolError("unknown elevator_id '" + s.elevatorId + "'");
}

std::vector<Candidate> AllocatorCore::evaluate(const Request& r) const {
    std::vector<Candidate> out;
    for (std::size_t i = 0; i < cars_.size(); ++i)
        if (cars_[i].spec().serves(r.src) && cars_[i].spec().serves(r.dst)) out.push_back(evaluateCar(cars_[i], i, r));
    return out;
}

Response AllocatorCore::onRequest(const Request& r) {
    if (r.src == r.dst) throw ProtocolError("request " + r.requestId + ": src == dst");
    const auto candidates = evaluate(r);
    if (candidates.empty())
        throw ProtocolError("request " + r.requestId + ": no elevator serves " + std::to_string(r.src) + " and " +
                            std::to_string(r.dst));
    const std::size_t index = chooseCar(*strategy_, r, candidates);
    cars_[index].addPassenger(r);
    return {r.requestId, cars_[index].spec().id};
}

}  // namespace alloc

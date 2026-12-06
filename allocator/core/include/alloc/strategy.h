// Car-choice strategies (low-level design §3.3.4, allocation method §5.5-5.6).
//
// A strategy only gives each candidate car a main score (lower is better). Everything else is shared by
// AllocatorCore so the two strategies are compared fairly: eligibility, the room filter, the 0.5 s tolerance and
// the tie-break (earlier pickup, fewer assigned passengers, config order; low-level design §3.4).
#pragma once

#include <memory>
#include <string>

#include "alloc/car_model.h"
#include "alloc/types.h"

namespace alloc {

// What the core already computed for one candidate car.
struct Candidate {
    std::size_t index = 0;          // position in config order
    const CarModel* car = nullptr;  // the model before the decision
    DryRun without;                 // dry run of the car as it is
    DryRun with;                    // dry run with the new passenger added
    bool hasRoom = true;
    double etaPickup = 0;           // from `with`
};

class Strategy {
public:
    virtual ~Strategy() = default;
    virtual std::string name() const = 0;
    virtual double score(const Request& r, const Candidate& c) const = 0;
};

// Baseline: floors the car must travel to reach src going in the passenger's direction (§5.6).
class NearestCarStrategy : public Strategy {
public:
    std::string name() const override { return "nearest"; }
    double score(const Request& r, const Candidate& c) const override;
};

// Our method: how much the car's sum of estimated total times grows with the new passenger (§5.4).
class MarginalCostStrategy : public Strategy {
public:
    std::string name() const override { return "marginal"; }
    double score(const Request& r, const Candidate& c) const override;
};

// "nearest" | "marginal"; throws ProtocolError for anything else.
std::unique_ptr<Strategy> makeStrategy(const std::string& name);

}  // namespace alloc

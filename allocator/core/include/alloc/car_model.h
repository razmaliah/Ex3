// The allocator's picture of one car (low-level design §3.3.3, allocation method §5.2-5.3).
//
// The model mirrors the simulator Car at the level of decisions: where the car is, its direction, the floor it is
// committed to (R7), and which of the passengers assigned to it are still waiting or already riding.
// Times are only estimated (mean boarding time); every ElevatorState report corrects the model (see applyState).
#pragma once

#include <map>
#include <optional>
#include <string>
#include <vector>

#include "alloc/stop_rules.h"
#include "alloc/types.h"

namespace alloc {

struct PlannedPax {
    std::string requestId;
    int src = 0, dst = 0;
    double requestTime = 0;
    int dir() const { return sign(dst - src); }
};

// Result of one dry run: estimated times of every passenger of the car (allocation method §5.3).
struct DryRun {
    std::vector<int> stops;
    std::map<std::string, double> pickupEta;       // doors fully open at src (waiting passengers only)
    std::map<std::string, double> dropoffEta;      // doors fully open at dst (everyone)
    std::map<std::string, int> personsAtPickup;    // persons on board right after that passenger entered
    double cost = 0;                               // Σ (dropoffEta − requestTime)
};

class CarModel {
public:
    explicit CarModel(const ElevatorSpec& spec);   // at initialFloor, idle, empty, time 0

    // ----- read-only state -----
    const ElevatorSpec& spec() const { return spec_; }
    int floor() const { return reportedFloor_; }    // last reported floor (contract ElevatorState.floor)
    int direction() const { return dir_; }
    std::optional<int> target() const { return target_; }   // committed target (R7), if moving
    double timeS() const { return timeS_; }
    const std::vector<PlannedPax>& riding() const { return riding_; }
    const std::vector<PlannedPax>& waiting() const { return waiting_; }
    int assignedCount() const { return static_cast<int>(riding_.size() + waiting_.size()); }
    bool idle() const { return riding_.empty() && waiting_.empty(); }
    std::optional<int> reportedPersons() const { return persons_; }
    std::optional<double> reportedLoadKg() const { return loadKg_; }
    int reconcileMisses() const { return misses_; }   // reports the model could not explain (diagnostics)

    // ----- updates -----
    void applyState(const ElevatorState& s);          // correct the model from a report (see .cpp)
    void addPassenger(const Request& r);              // the decision is final: r now waits for this car
    CarModel withPassenger(const Request& r) const;   // copy for "what if"

    // Put the car at rest at `floor` with doors closed, free to leave at `readyTimeS` (tests, shared cases).
    void placeAtRest(int floor, int direction, double readyTimeS);
    void addRiding(const PlannedPax& p);              // a passenger already on board (tests, shared cases)
    void addWaiting(const PlannedPax& p);             // assigned, not picked up; keeps direction (tests)

    // ----- estimates -----
    std::vector<int> plannedStops() const;            // same rules as the simulator's Car.queue()
    DryRun dryRun(double now) const;
    double estimateCost(double now) const { return dryRun(now).cost; }

private:
    std::vector<int> drops() const;
    std::vector<Call> calls() const;
    bool hasCalls() const { return !idle(); }
    bool explains(const ElevatorState& s, bool checkPersons) const;
    bool depart(int excludeNewest);                   // commit to the next stop (as the car does when it leaves)
    bool redecide();                                  // undo a commitment and decide again with all calls
    void arrive(double t);                            // reach the target and serve the stop (R4, R5)
    void rebuildFrom(const ElevatorState& s);         // last resort when no hypothesis explains a report

    ElevatorSpec spec_;
    int pos_;                     // floor the car is at, or left from when committed
    int reportedFloor_;
    int dir_ = 0;
    int prevDir_ = 0;             // direction before the last commitment (for redecide)
    std::optional<int> target_;   // committed target (R7)
    int arrivalDir_ = 0;
    double readyTime_ = 0;        // estimated time the doors are closed and the car may leave pos_
    double departTime_ = 0;       // estimated time it left pos_ towards target_
    double timeS_ = 0;
    std::optional<int> persons_;
    std::optional<double> loadKg_;
    std::vector<PlannedPax> riding_;    // boarding order
    std::vector<PlannedPax> waiting_;   // assignment order
    int misses_ = 0;
};

}  // namespace alloc

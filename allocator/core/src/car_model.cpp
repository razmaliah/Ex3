#include "alloc/car_model.h"

#include <algorithm>
#include <cmath>
#include <deque>
#include <set>
#include <utility>

#include "alloc/motion.h"

namespace alloc {

namespace {

constexpr double kEps = 1e-9;
constexpr int kMaxHypothesisDepth = 4;     // transitions tried to explain one report
constexpr int kMaxExcludedNewest = 3;      // "decided before the newest k passengers were assigned"

std::vector<int> dropsOf(const std::vector<PlannedPax>& riding) {
    std::vector<int> out;
    out.reserve(riding.size());
    for (const auto& p : riding) out.push_back(p.dst);
    return out;
}

std::vector<Call> callsOf(const std::vector<PlannedPax>& waiting, std::size_t count) {
    std::vector<Call> out;
    out.reserve(count);
    for (std::size_t i = 0; i < count && i < waiting.size(); ++i) out.push_back({waiting[i].src, waiting[i].dst});
    return out;
}

}  // namespace

CarModel::CarModel(const ElevatorSpec& spec)
    : spec_(spec), pos_(spec.initialFloor), reportedFloor_(spec.initialFloor) {}

std::vector<int> CarModel::drops() const { return dropsOf(riding_); }

std::vector<Call> CarModel::calls() const { return callsOf(waiting_, waiting_.size()); }

void CarModel::placeAtRest(int floor, int direction, double readyTimeS) {
    pos_ = reportedFloor_ = floor;
    dir_ = prevDir_ = direction;
    target_.reset();
    arrivalDir_ = 0;
    readyTime_ = departTime_ = timeS_ = readyTimeS;
}

void CarModel::addRiding(const PlannedPax& p) { riding_.push_back(p); }

void CarModel::addWaiting(const PlannedPax& p) { waiting_.push_back(p); }

void CarModel::addPassenger(const Request& r) {
    if (idle() && !target_) {
        // An empty car whose doors have closed has no direction any more (the simulator's Car sets 0),
        // and it can leave as soon as it gets this call.
        if (r.timeS >= readyTime_ - kEps) dir_ = 0;
        readyTime_ = std::max(readyTime_, r.timeS);
    }
    waiting_.push_back({r.requestId, r.src, r.dst, r.timeS});
}

CarModel CarModel::withPassenger(const Request& r) const {
    CarModel copy(*this);
    copy.addPassenger(r);
    return copy;
}

std::vector<int> CarModel::plannedStops() const {
    if (target_) return alloc::plannedStops(pos_, dir_, drops(), calls(), target_, arrivalDir_);
    return alloc::plannedStops(pos_, dir_, drops(), calls());
}

// ---------------------------------------------------------------------------
// Dry run (allocation method §5.3)
// ---------------------------------------------------------------------------

DryRun CarModel::dryRun(double now) const {
    DryRun out;
    std::vector<PlannedPax> riding = riding_;
    std::vector<PlannedPax> waiting = waiting_;

    int f = 0, arr = 0;
    double tArrive = 0;
    if (target_) {
        f = *target_;
        arr = arrivalDir_;
        tArrive = std::max(now, departTime_ + travelTime(spec_, pos_, f));
    } else {
        auto nxt = nextStop(pos_, dir_, dropsOf(riding), callsOf(waiting, waiting.size()), true);
        if (!nxt) return out;
        f = nxt->floor;
        arr = nxt->arrivalDir;
        tArrive = std::max(now, readyTime_) + travelTime(spec_, pos_, f);
    }

    const std::size_t total = riding.size() + waiting.size();
    for (std::size_t guard = 0; guard < 4 * total + 4; ++guard) {
        out.stops.push_back(f);
        const double tOpen = tArrive + spec_.doorOpenS;

        int moved = 0;
        std::vector<PlannedPax> stay;
        for (const auto& p : riding) {
            if (p.dst == f) {
                out.dropoffEta[p.requestId] = tOpen;
                ++moved;
            } else {
                stay.push_back(p);
            }
        }
        riding.swap(stay);

        const int dep = departureDir(f, arr, dropsOf(riding), callsOf(waiting, waiting.size()));
        std::vector<PlannedPax> still;
        for (const auto& p : waiting) {
            if (p.src == f && dep != 0 && p.dir() == dep) {
                riding.push_back(p);
                out.pickupEta[p.requestId] = tOpen;
                out.personsAtPickup[p.requestId] = static_cast<int>(riding.size());
                ++moved;
            } else {
                still.push_back(p);
            }
        }
        waiting.swap(still);

        const double tClose = tOpen + moved * spec_.boarding.mean + spec_.doorCloseS;
        auto nxt = nextStop(f, dep, dropsOf(riding), callsOf(waiting, waiting.size()), true);
        if (!nxt) break;
        tArrive = tClose + travelTime(spec_, f, nxt->floor);
        f = nxt->floor;
        arr = nxt->arrivalDir;
    }

    for (const auto& p : riding_) out.cost += out.dropoffEta.at(p.requestId) - p.requestTime;
    for (const auto& p : waiting_) out.cost += out.dropoffEta.at(p.requestId) - p.requestTime;
    return out;
}

// ---------------------------------------------------------------------------
// Tracking the real car (low-level design §3.3.3)
//
// A report gives only floor, queue and (optionally) persons / load. The model explains it by replaying the
// transitions the real car could have made since the last report, with the same rules as the simulator:
//   depart  - the car commits to its next stop (R7), possibly decided before the newest assignments arrived;
//   arrive  - it reaches the target: riders for that floor leave, waiting passengers for that direction board
//             (as many as fit, R5; the others are left behind and will come back as new requests);
//   redecide - the car had not left yet after all, and decided again with all calls.
// The shortest sequence (breadth first) whose result has the reported queue, floor and persons is adopted.
// ---------------------------------------------------------------------------

bool CarModel::explains(const ElevatorState& s, bool checkPersons) const {
    if (checkPersons && s.persons && static_cast<int>(riding_.size()) != *s.persons) return false;
    if (target_) {
        if (s.floor < std::min(pos_, *target_) || s.floor > std::max(pos_, *target_)) return false;
    } else if (s.floor != pos_) {
        return false;
    }
    return plannedStops() == s.queue;
}

bool CarModel::depart(int excludeNewest) {
    if (target_ || idle()) return false;
    if (excludeNewest > static_cast<int>(waiting_.size())) return false;
    auto nxt = nextStop(pos_, dir_, drops(), callsOf(waiting_, waiting_.size() - excludeNewest), true);
    if (!nxt) return false;
    prevDir_ = dir_;
    target_ = nxt->floor;
    arrivalDir_ = nxt->arrivalDir;
    departTime_ = readyTime_;
    dir_ = nxt->floor != pos_ ? sign(nxt->floor - pos_) : nxt->arrivalDir;
    return true;
}

bool CarModel::redecide() {
    if (!target_) return false;
    const auto oldTarget = target_;
    const int oldArrival = arrivalDir_;
    target_.reset();
    dir_ = prevDir_;
    return depart(0) && (target_ != oldTarget || arrivalDir_ != oldArrival);
}

void CarModel::arrive(double t) {
    pos_ = *target_;
    target_.reset();

    int moved = 0;
    std::vector<PlannedPax> stay;
    for (const auto& p : riding_) {
        if (p.dst == pos_) ++moved;
        else stay.push_back(p);
    }
    riding_.swap(stay);

    const int dep = departureDir(pos_, arrivalDir_, drops(), calls());
    std::vector<PlannedPax> still;
    for (const auto& p : waiting_) {
        if (p.src == pos_ && dep != 0 && p.dir() == dep) {
            const double persons = static_cast<double>(riding_.size()) + 1;
            if (persons <= spec_.maxPersons && persons * kPassengerWeightKg <= spec_.maxWeightKg + kEps) {
                riding_.push_back(p);
                ++moved;
            }
            // else: left behind; the simulator sends a new request with a new id
        } else {
            still.push_back(p);
        }
    }
    waiting_.swap(still);
    dir_ = dep;
    readyTime_ = t + moved * spec_.boarding.mean + spec_.doorCloseS;
}

void CarModel::rebuildFrom(const ElevatorState& s) {
    const std::set<int> q(s.queue.begin(), s.queue.end());
    std::vector<PlannedPax> riding;
    for (const auto& p : riding_)
        if (q.count(p.dst)) riding.push_back(p);
    std::vector<PlannedPax> waiting;
    for (const auto& p : waiting_) {
        if (q.count(p.src)) waiting.push_back(p);
        else if (q.count(p.dst)) riding.push_back(p);       // its pickup is gone: it must be on board
    }
    riding_.swap(riding);
    waiting_.swap(waiting);

    pos_ = s.floor;
    target_.reset();
    readyTime_ = departTime_ = s.timeS;
    if (s.queue.empty()) {
        dir_ = 0;
    } else if (s.queue.front() != s.floor) {
        target_ = s.queue.front();
        dir_ = arrivalDir_ = sign(s.queue.front() - s.floor);
    }
    ++misses_;
}

void CarModel::applyState(const ElevatorState& s) {
    timeS_ = s.timeS;
    reportedFloor_ = s.floor;
    persons_ = s.persons;
    loadKg_ = s.loadKg;

    bool found = false;
    for (bool checkPersons : {true, false}) {
        if (!checkPersons && !s.persons) break;           // the second pass only relaxes the persons check
        std::deque<std::pair<CarModel, int>> frontier;
        frontier.emplace_back(*this, 0);
        while (!frontier.empty() && !found) {
            auto [node, depth] = std::move(frontier.front());
            frontier.pop_front();
            if (node.explains(s, checkPersons)) {
                *this = std::move(node);
                found = true;
                break;
            }
            if (depth == kMaxHypothesisDepth) continue;
            if (node.target_) {
                CarModel arrived = node;
                arrived.arrive(s.timeS);
                frontier.emplace_back(std::move(arrived), depth + 1);
                CarModel again = node;
                if (again.redecide()) frontier.emplace_back(std::move(again), depth + 1);
            } else {
                std::set<std::pair<int, int>> seen;
                for (int k = 0; k <= kMaxExcludedNewest; ++k) {
                    CarModel moved = node;
                    if (!moved.depart(k)) continue;
                    if (!seen.insert({*moved.target_, moved.arrivalDir_}).second) continue;
                    frontier.emplace_back(std::move(moved), depth + 1);
                }
            }
        }
        if (found) break;
    }
    if (!found) rebuildFrom(s);

    // With calls and doors closed by now, the real car has already committed to its next stop (R7).
    if (!target_ && hasCalls() && pos_ == s.floor && s.timeS >= readyTime_ - kEps) depart(0);
}

}  // namespace alloc

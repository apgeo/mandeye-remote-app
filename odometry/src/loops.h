// Notices that the scanner is back where it was before, from the surroundings, and tells how far the way is off. Passages look alike: a place
// counts as found only if several signs agree and a second place, seen from elsewhere, says the same.
#pragma once
#include "straight.h"

#include <future>

namespace live
{
//! What one look at an earlier place gave.
struct Look
{
    enum How
    {
        No,
        Perhaps,
        Sure
    } how = No;
    std::string why; // not
};
//! @param own how well the walls of now fit themselves; unknown: never "surely"
//! @param earlier the first look at an earlier map, whose up may be another
Look judge(const std::optional<Fit>& fit, const std::optional<Same>& own, const Settings& settings, bool earlier = false);

class Loops
{
public:
    explicit Loops(const Settings& settings);
    ~Loops();

    //! Places of an earlier map, before the first step: looks from now on whether this is one of them.
    void earlier(const std::vector<PlacePtr>& places);
    enum class Earlier
    {
        None,
        Looking,
        Found, // the way goes on in the earlier map
        Not
    };
    Earlier earlier() const { return earlier_; }
    //! The whole map has moved, because the earlier one was recognised, or was not the right one after all.
    bool remade() { return std::exchange(remade_, false); }
    int old() const { return old_; } // so many of places() are of the earlier map

    //! To be called with every step. The search runs beside it.
    //! @param part grows when the way broke  @param now s of data so far
    void add(const Step& step, int part, double now);
    //! The same with a finished place, or null.
    void add(PlacePtr place, double now);
    //! Looks at once. @param start the scanner is where the way began; any distance is then possible
    void check(bool start);
    //! How far apart the visits are in the map as shown, in m, once for each closed loop worth telling.
    std::optional<double> closed() { return std::exchange(closed_, std::nullopt); }

    const Straight& straight() const { return versions_.back().second; }
    //! m, that straightening would take away; 0: nothing to do
    double gap() const { return gap_; }
    bool straighten();
    bool undo();
    size_t versions() const { return versions_.size(); } // 1: as calculated
    size_t changes() const { return shown_.size() - 1; } // how often the map was straightened, or that was undone
    //! A place in the map as it was shown at that time, in the map as it is shown now.
    Eigen::Vector3d moved(double now, const Eigen::Vector3d& place) const;

    //! For the screen
    bool checking() const { return check_ != Check::None; }
    const std::string& said() const { return said_; }
    const std::vector<PlacePtr>& places() const { return places_; }
    const std::vector<Loop>& loops() const { return loops_; }
    double searched_s() const { return searched_; } // of processor time

private:
    enum class Check
    {
        None,
        Near,
        Start
    };
    struct Candidate
    {
        int before;
        Range range;
    };
    struct Hit
    {
        Loop loop;
        Look look;
        bool twice = false; // another part of the way says the same
    };
    struct Result
    {
        std::vector<Hit> hits; // the best first
        std::string why;
        double seconds = 0;
    };
    void begin(double now);
    void take(Result&& result, double now);
    void close(const Hit& hit);
    double apart(const Loop& loop) const;
    std::vector<Candidate> candidates(int now, bool wide) const;
    //! @param old without candidates: looks for them among so many places at the beginning
    static Result search(std::vector<PlacePtr> places, std::vector<Candidate> candidates, int old, const Settings& settings, const std::atomic<bool>& stop);
    void recognised(const Loop& loop);
    bool confirming() const { return earlier_ == Earlier::Found && places_.back()->walked - recognised_at_ < settings_.number("loops", "earlier_confirm_m"); }
    bool confirm(const Result& result); // false: it was the wrong map
    void show(const Straight& straight);

    const Settings settings_;
    const bool on_, beside_; // beside_: in a thread of its own; without it the result does not depend on the time
    const double least_, drift_, drift_share_, pause_, again_, agree_, offer_;
    const size_t most_, undo_;
    PlaceMaker maker_;
    std::vector<PlacePtr> places_;
    std::vector<Loop> loops_;
    std::vector<Hit> perhaps_; // waiting for a second one
    std::vector<std::pair<double, Straight>> versions_{ { -1, {} } }; // the first, and the last few for undoing them
    std::vector<std::pair<double, Straight>> shown_{ { -1, {} } }; // every change in order and from when on: only the part of the way made until the next
    std::future<Result> job_;
    std::atomic<bool> stop_{ false };
    Check check_ = Check::None;
    double check_since_ = 0, next_ = 0, now_ = 0, searched_ = 0, gap_ = 0, told_at_ = -1e9, told_gap_ = 0, quiet_until_ = 0; // the last three: m of way
    std::optional<double> closed_;
    std::string said_;
    bool fresh_ = false; // a place that was not looked at yet
    Earlier earlier_ = Earlier::None;
    int old_ = 0, against_ = 0; // against_: how often the earlier map did not fit since it was recognised
    double recognised_at_ = 0; // m of way
    Eigen::Matrix3d lean_ = Eigen::Matrix3d::Identity(); // of the new map against the earlier one where they were last seen to fit: either may bend
    double first_look_ = 5; // s
    bool remade_ = false;
};
} // namespace live

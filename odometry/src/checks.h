// Turns numbers into messages: which problem, since when, where, and when to say it again.
#pragma once
#include "odometry.h"

#include <ankerl/unordered_dense.h>
#include <deque>
#include <map>

namespace live
{
struct Event
{
    std::string kind; // as in the settings under "checks"
    std::string phase; // begin, repeat, end
    int64_t t = 0; // ns, lidar clock
    Eigen::Vector3d place = Eigen::Vector3d::Zero(); // m, map
    double value = 0; // worst since it began; the unit depends on the kind, see docs/live-odometry.md
    std::string text;
};

//! Finds walls that were mapped before and now seem to be elsewhere: the way has drifted.
class Walls
{
public:
    explicit Walls(const Settings& settings);
    //! @return how far old and new walls are apart, in m; negative while there is nothing to compare
    double add(const Step& step, const Odometry& map, double now);
    void clear();
    size_t cells() const { return cells_.size(); }

private:
    struct Cell
    {
        Eigen::Vector3f middle, normal;
        float seen; // s
    };
    double grid_, most_, old_, window_, least_, cells_most_;
    ankerl::unordered_dense::map<uint64_t, Cell> cells_, visited_; // before this visit; during it
    std::deque<std::pair<double, float>> votes_; // time, distance
    std::deque<std::pair<double, uint64_t>> fresh_;
};

//! Compares the way with that of the other method, the one on the scanner. Both need not share a map.
class Methods
{
public:
    explicit Methods(const Settings& settings);
    void ours(int64_t t, const Eigen::Isometry3d& pose);
    void theirs(int64_t t, const Eigen::Isometry3d& pose);
    //! A new part or map: nothing before it may be compared with what comes.
    void broken();
    //! m; negative while there is nothing to compare
    double apart(double& allowed) const;

private:
    using Way = std::deque<std::pair<int64_t, Eigen::Isometry3d>>;
    static bool at(const Way& way, int64_t t, Eigen::Isometry3d& pose);
    void shorten(Way& way) const;
    double window_, apart_, share_;
    Way ours_, theirs_;
};

//! Compares the way's up with gravity. The acceleration tells that without any map: averaged over some seconds, steps and swaying
//! cancel out, and what remains of starting and stopping is about a degree.
class Tilt
{
public:
    explicit Tilt(const Settings& settings) : window_(settings.check("tilt", "window_s")) {}
    //! @return degrees; negative while too little is known
    double add(const Chunk& chunk, const Step& step, double now);
    void clear() { sums_.clear(); }

private:
    struct Sum
    {
        double t, seconds;
        Eigen::Vector3d force; // in the map, times seconds
    };
    double window_;
    std::deque<Sum> sums_;
};

class Checks
{
public:
    explicit Checks(const Settings& settings);

    //! Chunks that the scanner no longer has, or never made.
    void gone(double seconds);
    void theirs(int64_t t, const Eigen::Isometry3d& pose, bool sound);
    //! @param waiting seconds of data that are not calculated yet
    std::vector<Event> add(const Chunk& chunk, const Step& step, const Odometry& map, double waiting);
    //! What every check has measured in the last chunk, for finding good limits.
    const std::map<std::string, double>& values() const { return values_; }
    //! The last chunk fits the map badly.
    bool poor() const { return poor_; }

private:
    struct Watch
    {
        double min, clear, repeat;
        bool on, open = false;
        double since = -1, good_since = -1, said = 0, worst = 0;
    };
    void watch(const char* kind, bool bad, double value, const Step& step, std::vector<Event>& out);

    const Settings settings_;
    std::map<std::string, Watch> watches_;
    std::map<std::string, double> values_;
    Walls walls_;
    Methods methods_;
    Tilt tilt_;
    double now_ = 0; // s of data so far; the lidar's clock may jump
    int64_t last_t_ = 0;
    double gone_ = 0, pointless_ = 0; // s
    Eigen::Vector3d place_ = Eigen::Vector3d::Zero();
    double part_since_ = -1e9;
    Eigen::Vector3d part_place_ = Eigen::Vector3d::Zero();
    bool moved_ = false, poor_ = false;
    bool lost_ = false; // and no new part has a place yet
    double cause_told_ = -1e9, lost_quiet_until_ = -1; // the gap or the clock that ended the part has been told already
    bool anew_ = false; // for the text
};

std::string message(const std::string& kind, double value);
} // namespace live

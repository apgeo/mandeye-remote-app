#include "checks.h"

#include <cmath>
#include <cstdio>

namespace live
{
namespace
{
uint64_t cell(const Eigen::Vector3d& p, double grid)
{
    const auto part = [grid](double v) { return static_cast<uint64_t>(static_cast<int64_t>(std::floor(v / grid))) & 0x1FFFFF; };
    return part(p.x()) << 42 | part(p.y()) << 21 | part(p.z());
}
} // namespace

Walls::Walls(const Settings& s)
    : grid_(s.check("walls", "grid_m")), most_(s.check("walls", "apart_most_m")), old_(s.check("walls", "not_seen_for_s")),
      window_(s.check("walls", "window_s")), least_(s.check("walls", "votes_least")), cells_most_(s.check("walls", "cells_most"))
{
}

void Walls::clear()
{
    cells_.clear();
    visited_.clear();
    votes_.clear();
    fresh_.clear();
}

double Walls::add(const Step& step, const Odometry& map, double now)
{
    // What was seen during this visit joins the memory only when it is no longer in view: otherwise it would hide the old walls.
    while (!fresh_.empty() && now - fresh_.front().first > old_)
    {
        const uint64_t key = fresh_.front().second;
        fresh_.pop_front();
        const auto it = visited_.find(key);
        if (it == visited_.end())
            continue;
        if (now - it->second.seen > old_)
        {
            cells_[key] = it->second;
            visited_.erase(it);
        }
        else
            fresh_.emplace_back(it->second.seen, key);
    }
    const size_t every = std::max<size_t>(1, step.seen.size() / 150);
    for (size_t i = 0; i < step.seen.size(); i += every)
    {
        const Eigen::Vector3d p = step.seen[i].cast<double>();
        Eigen::Vector3d middle, normal;
        if (!map.wall(p, middle, normal))
            continue;
        const uint64_t key = cell(p, grid_);
        const bool first = !visited_.contains(key);
        visited_[key] = { p.cast<float>(), normal.cast<float>(), static_cast<float>(now) };
        if (!first)
            continue;
        fresh_.emplace_back(now, key);
        // the nearest old wall that faces the same way, along the normal; the two sides of a crack face each other
        double best = -1;
        for (double d = -most_; d <= most_; d += grid_ / 2)
        {
            const auto it = cells_.find(cell(p + d * normal, grid_));
            if (it == cells_.end() || it->second.normal.cast<double>().dot(normal) < 0.9)
                continue;
            const double apart = std::abs(normal.dot(it->second.middle.cast<double>() - p));
            if (best < 0 || apart < best)
                best = apart;
        }
        if (best >= 0)
            votes_.emplace_back(now, static_cast<float>(best));
    }
    if (cells_.size() + visited_.size() > cells_most_ && !step.poses.empty())
    {
        const Eigen::Vector3f here = step.poses.back().translation().cast<float>();
        std::vector<float> far;
        for (const auto& [key, c] : cells_)
            far.push_back((c.middle - here).squaredNorm());
        if (!far.empty())
        {
            std::nth_element(far.begin(), far.begin() + far.size() * 3 / 4, far.end());
            const float limit = far[far.size() * 3 / 4];
            std::erase_if(cells_, [&](const auto& c) { return (c.second.middle - here).squaredNorm() > limit; });
        }
    }
    while (!votes_.empty() && now - votes_.front().first > window_)
        votes_.pop_front();
    if (votes_.size() < least_)
        return -1;
    std::vector<float> v;
    for (const auto& [t, d] : votes_)
        v.push_back(d);
    std::nth_element(v.begin(), v.begin() + v.size() / 2, v.end());
    return v[v.size() / 2];
}

Methods::Methods(const Settings& s)
    : window_(s.check("methods", "window_s")), apart_(s.check("methods", "apart_m")), share_(s.check("methods", "apart_share"))
{
}

void Methods::broken()
{
    ours_.clear();
    theirs_.clear();
}

void Methods::shorten(Way& way) const
{
    while (way.size() > 2 && (way.back().first - way.front().first) * 1e-9 > 3 * window_ + 10)
        way.pop_front();
}

void Methods::ours(int64_t t, const Eigen::Isometry3d& pose)
{
    if (!ours_.empty() && t <= ours_.back().first)
        return broken();
    ours_.emplace_back(t, pose);
    shorten(ours_);
}

void Methods::theirs(int64_t t, const Eigen::Isometry3d& pose)
{
    if (!theirs_.empty() && t < theirs_.back().first)
        return broken();
    if (theirs_.empty() || t > theirs_.back().first)
        theirs_.emplace_back(t, pose);
    shorten(theirs_);
}

bool Methods::at(const Way& way, int64_t t, Eigen::Isometry3d& pose)
{
    const auto b = std::lower_bound(way.begin(), way.end(), t, [](const auto& a, int64_t v) { return a.first < v; });
    if (b == way.end() || (b == way.begin() && b->first != t))
        return false;
    if (b->first == t)
    {
        pose = b->second;
        return true;
    }
    const auto a = std::prev(b);
    if (b->first - a->first > 1'000'000'000)
        return false;
    const double part = static_cast<double>(t - a->first) / (b->first - a->first);
    pose = Eigen::Isometry3d::Identity();
    pose.linear() =
        Eigen::Quaterniond(a->second.linear()).slerp(part, Eigen::Quaterniond(b->second.linear())).toRotationMatrix();
    pose.translation() = a->second.translation() * (1 - part) + b->second.translation() * part;
    return true;
}

double Methods::apart(double& allowed) const
{
    if (ours_.empty() || theirs_.empty())
        return -1;
    const int64_t end = std::min(ours_.back().first, theirs_.back().first), begin = end - static_cast<int64_t>(window_ * 1e9);
    Eigen::Isometry3d a0, a1, b0, b1;
    if (!at(ours_, begin, a0) || !at(ours_, end, a1) || !at(theirs_, begin, b0) || !at(theirs_, end, b1))
        return -1;
    // the way made in the window, as seen from the scanner at its beginning: the same in every map
    const Eigen::Vector3d a = a0.linear().transpose() * (a1.translation() - a0.translation());
    const Eigen::Vector3d b = b0.linear().transpose() * (b1.translation() - b0.translation());
    allowed = apart_ + share_ * a.norm();
    return (a - b).norm();
}

double Tilt::add(const Chunk& chunk, const Step& step, double now)
{
    if (chunk.motion.size() < 2 || step.poses.size() != chunk.motion.size())
        return -1;
    Sum sum{ now, (chunk.motion.back().t - chunk.motion.front().t) * 1e-9, Eigen::Vector3d::Zero() };
    for (size_t i = 0; i < step.poses.size(); i++)
        sum.force += step.poses[i].linear() * Eigen::Vector3d(chunk.motion[i].force[0], chunk.motion[i].force[1], chunk.motion[i].force[2]);
    sum.force *= sum.seconds / step.poses.size();
    sums_.push_back(sum);
    while (now - sums_.front().t >= window_)
        sums_.pop_front();
    double seconds = 0;
    Eigen::Vector3d force = Eigen::Vector3d::Zero();
    for (const Sum& s : sums_)
        seconds += s.seconds, force += s.force;
    if (seconds < 0.75 * window_ || !(force.norm() > 0.5 * seconds)) // g; less is no gravity but a broken sensor
        return -1;
    return std::acos(std::clamp(force.z() / force.norm(), -1.0, 1.0)) * 180 / M_PI;
}

Checks::Checks(const Settings& s) : settings_(s), walls_(s), methods_(s), tilt_(s)
{
    for (const auto& [kind, v] : s.all()["checks"].items())
        if (v.contains("min_s")) // "loop" is told by Live
            watches_[kind] = { v["min_s"], v["clear_s"], v["repeat_s"], v["on"] };
}

void Checks::gone(double seconds)
{
    gone_ += seconds;
}

void Checks::theirs(int64_t t, const Eigen::Isometry3d& pose, bool sound)
{
    if (sound)
        methods_.theirs(t, pose);
    else
        methods_.broken();
}

void Checks::watch(const char* kind, bool bad, double value, const Step& step, std::vector<Event>& out)
{
    Watch& w = watches_.at(kind);
    values_[kind] = value;
    if (!w.on)
        return;
    const auto say = [&](const char* phase)
    {
        std::string text = message(kind, w.worst);
        if (anew_ && (text.rfind("Gap", 0) == 0 || std::string_view(kind) == "clock"))
            text += " The map begins anew here.";
        out.push_back({ kind, phase, step.times.empty() ? last_t_ : step.times.back(), place_, w.worst, text });
        w.said = now_;
    };
    if (bad)
    {
        w.good_since = -1;
        if (w.since < 0)
            w.since = now_, w.worst = value;
        // of these two less is worse
        w.worst = std::string_view(kind) == "direction" || std::string_view(kind) == "weak" ? std::min(w.worst, value) : std::max(w.worst, value);
        if (!w.open && now_ - w.since >= w.min - 1e-6)
        {
            w.open = true;
            say("begin");
        }
        else if (w.open && now_ - w.said >= w.repeat)
            say("repeat");
        return;
    }
    if (!w.open)
    {
        w.since = -1;
        return;
    }
    if (w.good_since < 0)
        w.good_since = now_;
    if (now_ - w.good_since >= w.clear)
    {
        say("end");
        w.open = false;
        w.since = w.good_since = -1;
    }
}

std::vector<Event> Checks::add(const Chunk& chunk, const Step& step, const Odometry& map, double waiting)
{
    std::vector<Event> out;
    if (chunk.motion.empty())
        return out;
    const auto v = [&](const char* kind, const char* name) { return settings_.check(kind, name); };
    const int64_t begin = chunk.motion.front().t, end = chunk.motion.back().t;
    const double length = (end - begin) * 1e-9, passed = last_t_ ? (begin - last_t_) * 1e-9 : 0;

    // A step forward is a pause of the lidar or of its service, unless the scanner knows better or nobody can have waited that long.
    const bool clock = last_t_ && (passed < -0.001 || (!gone_ && (passed > v("clock", "jump_s") || chunk.clock_jumped)));
    double hole = clock ? 0 : std::max(gone_, passed);
    for (size_t i = 1; i < chunk.motion.size(); i++)
        hole = std::max(hole, (chunk.motion[i].t - chunk.motion[i - 1].t) * 1e-9);
    // the motion data may go on without points
    pointless_ = chunk.returns ? 0 : pointless_ + length + (clock ? 0 : std::max(0.0, passed));
    hole = std::max(hole, pointless_);
    now_ += length + (clock ? 0 : std::max(0.0, passed));
    last_t_ = end;
    gone_ = 0;
    if (!step.poses.empty())
        place_ = step.poses.back().translation();

    const bool gap = hole >= v("gap", "gap_s"), broken = step.state == State::Lost;
    if (gap || clock)
        anew_ = broken;
    if ((gap && watches_.at("gap").on) || (clock && watches_.at("clock").on))
        cause_told_ = now_;
    watch("gap", gap || chunk.missed >= v("gap", "missed_packets"), std::max(hole, chunk.missed * 0.001), step, out);
    watch("clock", clock, std::abs(passed), step, out);

    if (broken)
    {
        // One cause, one message: a pause that ended the part has just been told. It is lost only if no new part begins.
        if (!lost_)
            lost_quiet_until_ = now_ - cause_told_ < 1 ? now_ + 3 : -1;
        lost_ = true;
        walls_.clear();
        methods_.broken();
        tilt_.clear();
    }
    else if (step.placed)
        lost_ = false;
    const bool lost = lost_;
    watch("lost", lost && now_ >= lost_quiet_until_, 0, step, out);

    const bool fine = step.placed && !lost;
    if (!fine)
        part_since_ = now_, moved_ = false;
    else if (now_ - part_since_ <= v("weak", "grace_s"))
        part_place_ = place_;
    else
        moved_ |= (place_ - part_place_).norm() > v("weak", "grace_m");
    // The map grows only while moving: at rest it has a tenth of a second of points, and few of the next ones meet them.
    poor_ = moved_ && fine && (step.matched < v("weak", "matched_share") || step.off_wall > v("weak", "off_wall_m"));
    watch("weak", poor_, step.matched, step, out);
    watch("direction", fine && step.hold < v("direction", "hold"), step.hold, step, out);
    watch("turn", step.turn > v("turn", "turn_dps"), step.turn, step, out);

    double close = 0;
    for (size_t i = 0; i < NEAR_STEPS.size(); i++)
        if (NEAR_STEPS[i] <= v("covered", "near_m") + 0.001)
            close = chunk.near[i];
    const double echoes = chunk.returns > chunk.empty ? chunk.returns - chunk.empty : 0;
    const double near_share = echoes ? close / echoes : 0, empty_share = chunk.returns ? 1 - echoes / chunk.returns : 0;
    watch("covered", near_share > v("covered", "near_share") || empty_share > v("covered", "empty_share"), std::max(near_share, empty_share), step, out);

    const double apart = fine ? walls_.add(step, map, now_) : -1;
    watch("walls", apart > v("walls", "apart_m"), apart, step, out);

    const double tilted = fine ? tilt_.add(chunk, step, now_) : -1;
    watch("tilt", tilted > v("tilt", "tilt_deg"), tilted, step, out);

    if (fine)
        methods_.ours(step.times.back(), step.poses.back());
    double allowed = 0;
    const double other = methods_.apart(allowed);
    watch("methods", other >= 0 && other > allowed, other, step, out);
    watch("behind", waiting > v("behind", "behind_s"), waiting, step, out);
    return out;
}

std::string message(const std::string& kind, double value)
{
    char text[160];
    const auto with = [&](const char* format, double number)
    {
        std::snprintf(text, sizeof text, format, number);
        return std::string(text);
    };
    if (kind == "lost")
        return "Tracking lost. Go back a few metres and stand still.";
    if (kind == "weak")
        return "Poor view. Walk slowly.";
    if (kind == "direction")
        return "Smooth passage: length uncertain here.";
    if (kind == "turn")
        return "Turn more slowly.";
    if (kind == "covered")
        return "Too near to a wall, or lidar covered?";
    if (kind == "gap")
        return value >= 1 ? with("Gap in the data, %.0f s.", value) : "Gap in the data.";
    if (kind == "clock")
        return "The lidar's clock has jumped.";
    if (kind == "walls")
        return with("Walls do not fit: drift about %.0f cm.", value * 100);
    if (kind == "tilt")
        return with("Map tilted by %.0f degrees. Stand still for a moment. If it stays, begin a new map. The recording is not affected.", value);
    if (kind == "loop")
        return value >= 1 ? with("Loop closed, %.1f m off.", value) : with("Loop closed, %.0f cm off.", value * 100);
    if (kind == "methods")
        return with("Position uncertain: the two calculations differ by %.1f m.", value);
    if (kind == "behind")
        return with("The phone is %.0f s behind. The map comes late.", value);
    return kind;
}
} // namespace live

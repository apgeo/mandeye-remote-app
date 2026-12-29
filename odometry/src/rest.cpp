#include "rest.h"

#include <cmath>

namespace live
{
Rest::Rest(const Settings& s)
    : window_(s.number("rest", "within_s")), spread_(s.number("rest", "spread_dps")), shake_(s.number("rest", "shake_g")),
      creep_(s.number("rest", "creep_m")), turn_(s.number("rest", "creep_deg"))
{
}

double Rest::add(const Chunk& chunk, const Step& step, double now)
{
    if (chunk.motion.empty())
        return 0;
    Part part{ now, 0, static_cast<int>(chunk.motion.size()), Six::Zero(), Six::Zero(), step.placed && !step.poses.empty(), Eigen::Isometry3d::Identity() };
    // the last sample of a chunk lasts until the next chunk
    part.seconds = (chunk.motion.back().t - chunk.motion.front().t) * 1e-9 * part.count / std::max(1, part.count - 1);
    for (const Motion& m : chunk.motion)
    {
        Six v;
        for (int k = 0; k < 3; k++)
            v[k] = m.gyro[k] * 180 / M_PI, v[k + 3] = m.force[k];
        part.sum += v;
        part.squares += v.cwiseProduct(v);
    }
    if (part.placed)
        part.pose = step.poses.back();
    if (step.state == State::Lost || (!parts_.empty() && now - parts_.back().t > 2 * part.seconds + 0.1)) // nothing is known about the time between
        parts_.clear(), since_ = -1;
    parts_.push_back(part);
    double seconds = 0;
    for (const Part& p : parts_)
        seconds += p.seconds;
    while (seconds - parts_.front().seconds >= window_ - 1e-3)
        seconds -= parts_.front().seconds, parts_.pop_front();
    if (seconds < window_ - 1e-3)
        return 0;

    Six sum = Six::Zero(), squares = Six::Zero();
    int count = 0;
    const Part* first = nullptr;
    for (const Part& p : parts_)
    {
        sum += p.sum, squares += p.squares, count += p.count;
        if (p.placed && !first)
            first = &p;
    }
    // Only the spread: a gyroscope that shows 12 degrees per second at rest has been seen. A slow, even turn shows in the way.
    const Six spread = (squares / count - (sum / count).cwiseAbs2()).cwiseMax(0).cwiseSqrt();
    bool still = spread.head<3>().norm() < spread_ && spread.tail<3>().norm() < shake_;
    if (still && first && parts_.back().placed)
    {
        const Eigen::Isometry3d moved = first->pose.inverse() * parts_.back().pose;
        still = moved.translation().norm() < creep_ && std::abs(Eigen::AngleAxisd(moved.linear()).angle()) * 180 / M_PI < turn_;
    }
    if (!still)
        since_ = -1;
    else if (since_ < 0)
        since_ = now - seconds;
    return still ? std::max(1e-3, now - since_) : 0;
}
} // namespace live

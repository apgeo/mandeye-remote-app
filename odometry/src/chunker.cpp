#include "chunker.h"

#include <algorithm>
#include <cmath>

namespace live
{
constexpr int64_t LATEST = 10'000'000; // ns, a point after its motion sample; as in HDMapping
constexpr int64_t HOLE = 500'000'000; // ns without motion data end a chunk

void Chunker::add(const Motion& m)
{
    if (!motion_.empty() && m.t <= motion_.back().t)
        motion_.clear(), points_.clear(); // the clock was set back
    if (static_cast<int>(motion_.size()) == samples_ || (!motion_.empty() && m.t - motion_.back().t > HOLE))
        finish(m.t);
    motion_.push_back(m);
}

void Chunker::add(const RawPoint& p)
{
    if (!motion_.empty() && p.t >= motion_.front().t)
        points_.push_back(p);
}

void Chunker::finish(int64_t next)
{
    const int64_t end = next - motion_.back().t <= LATEST ? next : motion_.back().t;
    Chunk c;
    c.number = number_++;
    c.thin = thin_;
    c.motion = std::move(motion_);
    std::vector<RawPoint> later;
    for (const RawPoint& p : points_)
    {
        if (p.t >= end)
        {
            later.push_back(p);
            continue;
        }
        const auto after = std::upper_bound(c.motion.begin(), c.motion.end(), p.t, [](int64_t t, const Motion& m) { return t < m.t; });
        const size_t sample = after - c.motion.begin() - 1;
        if (p.t - c.motion[sample].t > LATEST)
            continue;
        c.returns++;
        const float distance = std::sqrt(p.x * p.x + p.y * p.y + p.z * p.z);
        if (distance == 0)
        {
            c.empty++;
            continue;
        }
        for (size_t i = 0; i < NEAR_STEPS.size(); i++)
            if (distance < NEAR_STEPS[i] && c.near[i] < 65535)
                c.near[i]++;
        if (distance >= NEAR_STEPS[0])
            c.points.push_back({ p.x, p.y, p.z, static_cast<uint8_t>(sample), p.bright });
    }
    thin(c.points, thin_);
    motion_.clear();
    points_ = std::move(later);
    done_(std::move(c));
}
} // namespace live

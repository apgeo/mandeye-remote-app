#include "shown.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <iterator>
#include <map>
#include <numeric>

namespace live
{
namespace
{
constexpr int REACH = 32000, PLACES = 20000; // cm: how far from its place a point can be, and the distance between two places

uint32_t mixed(const Eigen::Vector3i& cm)
{
    const auto cell = [&](int k) { return static_cast<uint32_t>(cm[k] >> 3); };
    uint32_t h = cell(0) * 73856093u ^ cell(1) * 19349669u ^ cell(2) * 83492791u;
    h = (h ^ h >> 15) * 0x2C1B3C6Du;
    return h ^ h >> 12;
}

//! Whether a point is still there after every second one was given up so often. Has nothing to do with its rank.
bool stays(const Eigen::Vector3i& cm, int times)
{
    return (mixed(cm) >> 8 & 0xFFFF) < 65536u >> std::min(times, 16);
}

Eigen::Vector3i rounded(const Eigen::Vector3d& cm)
{
    return { static_cast<int>(std::lround(cm.x())), static_cast<int>(std::lround(cm.y())), static_cast<int>(std::lround(cm.z())) };
}

Eigen::Vector3i moved(const Eigen::Isometry3d& move, const Eigen::Vector3i& cm)
{
    return rounded(move.linear() * cm.cast<double>() + move.translation() * 100);
}
} // namespace

int rank(const Eigen::Vector3i& cm)
{
    return static_cast<int>(mixed(cm) & 255);
}

Shown::Shown(const Settings& s, std::vector<uint8_t>& out, bool keep)
    : out_(out), grid_(s.number("shown", "grid_m") * 100), most_(static_cast<size_t>(s.number("shown", "points_most"))), keep_(keep)
{
}

bool Shown::first(const Eigen::Vector3i& cm)
{
    uint64_t key = 0;
    int bit = 0;
    for (int k = 0; k < 3; k++)
    {
        const auto cell = static_cast<int64_t>(std::floor(cm[k] / grid_));
        key = key << 21 | (static_cast<uint64_t>(cell >> 3) & 0x1FFFFF);
        bit = bit << 3 | static_cast<int>(cell & 7);
    }
    uint64_t& bits = cells_[key][bit >> 6];
    const uint64_t mine = uint64_t{ 1 } << (bit & 63);
    const bool first = !(bits & mine);
    bits |= mine;
    return first;
}

void Shown::add(const std::vector<Eigen::Vector3f>& seen, const Eigen::Isometry3d& move, size_t place)
{
    std::vector<Eigen::Vector3i> fresh;
    for (const Eigen::Vector3f& s : seen)
    {
        if (!(s.cwiseAbs().maxCoeff() < 1e7f)) // what fits into 32 bits in cm
            continue;
        const Eigen::Vector3i cm = rounded(s.cast<double>() * 100);
        if (!first(cm) || !stays(cm, before_))
            continue;
        if (keep_ && stays(cm, before_ + step_))
            keep(cm, place);
        const Eigen::Vector3i at = moved(move, cm);
        const int r = rank(at);
        if (r >= 256 >> step_)
            continue;
        counts_[r]++;
        fresh.push_back(at);
    }
    send(fresh, 0);
    if (fit())
        thin();
}

void Shown::keep(const Eigen::Vector3i& cm, size_t place)
{
    if (parts_.empty() || parts_.back().place != place || (cm - parts_.back().from).cwiseAbs().maxCoeff() > 32767)
        parts_.push_back({ place, cm, {} });
    const Eigen::Vector3i d = cm - parts_.back().from;
    parts_.back().at.push_back({ static_cast<int16_t>(d.x()), static_cast<int16_t>(d.y()), static_cast<int16_t>(d.z()) });
}

void Shown::earlier(std::vector<Eigen::Vector3i> points)
{
    old_ = std::move(points);
}

size_t Shown::count() const
{
    return std::accumulate(counts_.begin(), counts_.begin() + (256 >> step_), size_t{ 0 });
}

bool Shown::fit()
{
    const int step = step_;
    while (count() > most_ && step_ < 8)
        step_++;
    if (step_ == step)
        return false;
    const uint32_t v[2] = { 4, static_cast<uint32_t>(step_) };
    out_.insert(out_.end(), { 'M', 'P', 'S', '1' });
    out_.insert(out_.end(), reinterpret_cast<const uint8_t*>(v), reinterpret_cast<const uint8_t*>(v + 2));
    return true;
}

void Shown::thin()
{
    const int times = before_ + step_;
    std::erase_if(old_, [&](const Eigen::Vector3i& p) { return !stays(p, times); });
    old_.shrink_to_fit();
    for (Part& p : parts_)
    {
        std::erase_if(p.at, [&](const auto& a) { return !stays(p.point(a), times); });
        p.at.shrink_to_fit();
    }
}

void Shown::again(const Moves& moves, bool earlier)
{
    before_ += step_;
    step_ = 0;
    counts_ = {};
    if (earlier)
        for (const Eigen::Vector3i& p : old_)
            counts_[rank(p)]++;
    for (const Part& p : parts_)
    {
        const Eigen::Isometry3d move = moves(p.place);
        for (const auto& a : p.at)
            counts_[rank(moved(move, p.point(a)))]++;
    }
    const bool fewer = fit();
    const auto shown = [this](const Eigen::Vector3i& at) { return rank(at) < 256 >> step_; };
    std::vector<Eigen::Vector3i> points;
    if (earlier)
        std::copy_if(old_.begin(), old_.end(), std::back_inserter(points), shown);
    send(points, EARLIER);
    points.clear();
    for (const Part& p : parts_)
    {
        const Eigen::Isometry3d move = moves(p.place);
        for (const auto& a : p.at)
            if (const Eigen::Vector3i at = moved(move, p.point(a)); shown(at))
                points.push_back(at);
        if (points.size() > 100'000 || &p == &parts_.back())
        {
            send(points, 0);
            points.clear();
        }
    }
    if (fewer)
        thin();
}

void Shown::send(const std::vector<Eigen::Vector3i>& points, int kind)
{
    constexpr size_t MOST = 400'000; // 3.2 MB; the receiver takes at most 4 MB at once
    std::map<std::array<int, 3>, std::vector<int16_t>> places; // those near the origin at 0, 0, 0
    for (const Eigen::Vector3i& p : points)
    {
        std::array<int, 3> place{};
        if (p.cwiseAbs().maxCoeff() >= REACH)
            for (int k = 0; k < 3; k++)
                place[k] = static_cast<int>(std::lround(static_cast<double>(p[k]) / PLACES)) * PLACES;
        auto& v = places[place];
        for (int k = 0; k < 3; k++)
            v.push_back(static_cast<int16_t>(p[k] - place[k]));
        v.push_back(static_cast<int16_t>(255 | kind << 8));
    }
    for (const auto& [place, v] : places)
        for (size_t i = 0; i < v.size(); i += 4 * MOST)
        {
            const bool far = place != std::array<int, 3>{};
            const size_t bytes = std::min(4 * MOST, v.size() - i) * 2;
            const uint32_t size = static_cast<uint32_t>(bytes + (far ? sizeof place : 0));
            const auto write = [&](const void* data, size_t n) { out_.insert(out_.end(), static_cast<const uint8_t*>(data), static_cast<const uint8_t*>(data) + n); };
            write(far ? "MPM2" : "MPM1", 4);
            write(&size, 4);
            if (far)
                write(place.data(), sizeof place);
            write(v.data() + i, bytes);
        }
}
} // namespace live

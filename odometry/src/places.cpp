#include "places.h"

#include <Eigen/Eigenvalues>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <stdexcept>
#include <utility>

namespace live
{
using Eigen::Vector3d;
using Eigen::Vector3f;
using Eigen::Vector3i;

PlaceMaker::PlaceMaker(const Settings& s) : every_(s.number("loops", "place_every_m")), cell_(s.number("loops", "wall_m")), reach_(s.number("loops", "reach_m"))
{
}

PlacePtr PlaceMaker::look() const
{
    if (!now_)
        return nullptr;
    auto place = std::make_shared<Place>(*now_);
    for (const auto& [key, c] : cells_)
    {
        if (c.count < 8)
            continue;
        const Vector3f mean = c.sum / c.count;
        Eigen::SelfAdjointEigenSolver<Eigen::Matrix3f> s;
        s.computeDirect(c.squares / c.count - mean * mean.transpose());
        // flat, and not only a line
        if (!(s.eigenvalues()(0) < 0.15f * s.eigenvalues()(1)) || !(s.eigenvalues()(1) > 0.0008f))
            continue;
        Vector3f normal = s.eigenvectors().col(0);
        if (normal.dot(c.from / c.count - mean) < 0)
            normal = -normal;
        if (normal.allFinite())
            place->walls.emplace_back(mean, normal);
    }
    return place;
}

PlacePtr PlaceMaker::finish()
{
    PlacePtr done = look();
    now_.reset();
    cells_.clear();
    return done;
}

PlacePtr PlaceMaker::add(const Step& step, int part, double now)
{
    PlacePtr out;
    if (step.state == State::Lost || (now_ && now_->part != part))
        out = finish();
    if (!step.placed || step.poses.empty())
        return out;
    const Eigen::Isometry3d& pose = step.poses.back();
    if (now_ && (pose.translation() - now_->pose.translation()).norm() >= every_)
    {
        walked_ += (pose.translation() - now_->pose.translation()).norm();
        out = finish();
    }
    if (!now_)
    {
        now_ = std::make_shared<Place>();
        now_->now = now;
        now_->walked = walked_;
        now_->part = part;
        now_->pose = pose;
        chunks_ = 0;
    }
    // Standing still brings nothing new after a few seconds.
    if (++chunks_ > 40)
        return out;
    const Vector3f middle = now_->pose.translation().cast<float>(), from = pose.translation().cast<float>() - middle;
    const size_t every = std::max<size_t>(1, step.seen.size() / 2000);
    const float cell = static_cast<float>(cell_), reach = static_cast<float>(reach_ * reach_);
    for (size_t i = chunks_ % every; i < step.seen.size(); i += every)
    {
        const Vector3f p = step.seen[i] - middle;
        if (!((p - from).squaredNorm() < reach))
            continue;
        const Vector3i k = (p / cell).array().floor().cast<int>();
        Cell& c = cells_[static_cast<uint64_t>(k.x() & 0x1FFFFF) << 42 | static_cast<uint64_t>(k.y() & 0x1FFFFF) << 21 | static_cast<uint64_t>(k.z() & 0x1FFFFF)];
        c.count++;
        c.sum += p;
        c.from += from;
        c.squares += p * p.transpose();
    }
    return out;
}

namespace
{
#pragma pack(push, 1)
struct Kept
{
    double now, walked, at[3], turn[4];
    int32_t part;
    uint32_t walls;
};
#pragma pack(pop)
constexpr char KIND[] = "MPL1"; // the digit grows when anything in here gets another meaning
} // namespace

std::vector<uint8_t> write_places(const std::vector<PlacePtr>& places)
{
    std::vector<uint8_t> out(KIND, KIND + 4);
    const auto put = [&](const void* p, size_t n) { out.insert(out.end(), static_cast<const uint8_t*>(p), static_cast<const uint8_t*>(p) + n); };
    const auto count = static_cast<uint32_t>(places.size());
    put(&count, 4);
    for (const PlacePtr& p : places)
    {
        const Vector3d at = p->pose.translation();
        const Eigen::Quaterniond q(p->pose.linear());
        const Kept k{ p->now, p->walked, { at.x(), at.y(), at.z() }, { q.x(), q.y(), q.z(), q.w() }, p->part, static_cast<uint32_t>(p->walls.size()) };
        put(&k, sizeof k);
        put(p->walls.data(), p->walls.size() * sizeof(Wall));
    }
    return out;
}

std::vector<PlacePtr> read_places(const uint8_t* data, size_t size)
{
    const uint8_t* const end = data + size;
    const auto get = [&](void* p, size_t n)
    {
        if (static_cast<size_t>(end - data) < n)
            throw std::runtime_error("damaged map");
        if (n)
            std::memcpy(p, data, n);
        data += n;
    };
    char kind[4];
    uint32_t count;
    get(kind, 4);
    if (std::memcmp(kind, KIND, 4))
        throw std::runtime_error("this map is of another version");
    get(&count, 4);
    std::vector<PlacePtr> out;
    for (uint32_t i = 0; i < count; i++)
    {
        Kept k;
        get(&k, sizeof k);
        if (k.walls > static_cast<size_t>(end - data) / sizeof(Wall))
            throw std::runtime_error("damaged map");
        auto p = std::make_shared<Place>();
        p->now = k.now, p->walked = k.walked, p->part = k.part;
        p->pose.linear() = Eigen::Quaterniond(k.turn[3], k.turn[0], k.turn[1], k.turn[2]).normalized().toRotationMatrix();
        p->pose.translation() = Vector3d(k.at[0], k.at[1], k.at[2]);
        const auto sound = [](double v, double most) { return std::abs(v) <= most; }; // not for NaN
        if (!p->pose.matrix().allFinite() || !sound(p->pose.translation().norm(), 1e6) || !sound(p->walked, 1e7) || !sound(p->now, 1e9))
            throw std::runtime_error("damaged map");
        p->walls.resize(k.walls);
        get(p->walls.data(), k.walls * sizeof(Wall));
        for (const Wall& w : p->walls)
            if (!w.normal().allFinite())
                throw std::runtime_error("damaged map");
        out.push_back(p);
    }
    return out;
}

uint64_t Around::key(const Vector3i& c)
{
    return static_cast<uint64_t>(c.x() & 0x1FFFFF) << 42 | static_cast<uint64_t>(c.y() & 0x1FFFFF) << 21 | static_cast<uint64_t>(c.z() & 0x1FFFFF);
}

Around::Around(const std::vector<PlacePtr>& places, const Vector3d& middle) : middle_(middle)
{
    std::vector<std::pair<uint64_t, Seen>> all;
    for (const PlacePtr& p : places)
    {
        const Vector3f from = (p->pose.translation() - middle).cast<float>();
        for (const Wall& w : p->walls)
        {
            Seen s;
            s.at = w.at() + from, s.normal = w.normal(), s.from = from;
            all.emplace_back(key(cell(s.at)), s);
        }
    }
    std::stable_sort(all.begin(), all.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
    for (const auto& [k, s] : all)
    {
        const auto n = static_cast<uint32_t>(walls_.size());
        cells_.try_emplace(k, n, n).first->second.second = n + 1;
        walls_.push_back(s);
    }
}

const Around::Seen* Around::nearest(const Vector3f& at, const Vector3f& normal, float reach) const
{
    const Vector3i low = cell(at - Vector3f::Constant(reach)), high = cell(at + Vector3f::Constant(reach));
    const Seen* best = nullptr;
    float least = reach * reach;
    for (int x = low.x(); x <= high.x(); x++)
        for (int y = low.y(); y <= high.y(); y++)
            for (int z = low.z(); z <= high.z(); z++)
            {
                const auto it = cells_.find(key({ x, y, z }));
                if (it == cells_.end())
                    continue;
                for (uint32_t i = it->second.first; i < it->second.second; i++)
                {
                    const Seen& w = walls_[i];
                    const float d = (w.at - at).squaredNorm();
                    if (d < least && w.normal.dot(normal) > 0.8f)
                        least = d, best = &w;
                }
            }
    return best;
}

bool Around::between(const Vector3f& from, const Vector3f& to) const
{
    const float length = (to - from).norm();
    const Vector3f ray = (to - from) / length;
    for (float d = 0.3f; d < length - 0.5f; d += 0.2f)
    {
        const Vector3f p = from + d * ray;
        const auto it = cells_.find(key(cell(p)));
        if (it == cells_.end())
            continue;
        for (uint32_t i = it->second.first; i < it->second.second; i++)
        {
            const Seen& w = walls_[i];
            const float across = w.normal.dot(ray);
            if (std::abs(across) < 0.4f)
                continue;
            const float t = w.normal.dot(w.at - p) / across; // from p on to its plane
            if (std::abs(t) <= 0.1f && (p + t * ray - w.at).squaredNorm() < 0.12f * 0.12f)
                return true;
        }
    }
    return false;
}

namespace
{
//! At most so many, evenly over all directions the walls face, so that a large floor does not outvote everything else.
std::vector<Around::Seen> some(const std::vector<Around::Seen>& walls, size_t most)
{
    std::array<std::vector<uint32_t>, 26> by;
    for (uint32_t i = 0; i < walls.size(); i++)
    {
        const Vector3f& n = walls[i].normal;
        const int up = n.z() > 0.7f ? 2 : n.z() > 0.25f ? 1 : n.z() > -0.25f ? 0 : n.z() > -0.7f ? -1 : -2;
        const int round = static_cast<int>(std::floor((std::atan2(n.y(), n.x()) + M_PI) / (2 * M_PI) * 7.999));
        by[up == 2 ? 24 : up == -2 ? 25 : (up + 1) * 8 + round].push_back(i);
    }
    std::vector<Around::Seen> out;
    const size_t each = std::max<size_t>(1, most / by.size() * 2);
    for (const auto& b : by)
        for (size_t k = 0; k < std::min(each, b.size()); k++)
            out.push_back(walls[b[k * b.size() / std::min(each, b.size())]]);
    return out;
}

struct Guess
{
    float votes;
    Eigen::Isometry3f move;
};

Eigen::Isometry3f moved(const Eigen::Matrix3f& turn, const Vector3f& by)
{
    Eigen::Isometry3f m = Eigen::Isometry3f::Identity();
    m.linear() = turn;
    m.translation() = by;
    return m;
}

Eigen::Isometry3f opposite(const Eigen::Isometry3f& m)
{
    Eigen::Isometry3f out = Eigen::Isometry3f::Identity();
    out.linear() = m.linear().transpose();
    out.translation() = -(out.linear() * m.translation());
    return out;
}

//! Every pair of walls that face the same way votes for the move that lays one on the other.
std::vector<Guess> vote(const std::vector<Around::Seen>& now, const std::vector<Around::Seen>& before, const Range& range, const std::atomic<bool>& stop)
{
    constexpr float GRID = 0.5f, YAW = 6 * static_cast<float>(M_PI) / 180;
    const int side = static_cast<int>(std::ceil(range.side_most / GRID)) + 1, high = static_cast<int>(std::ceil(range.height_most / GRID)) + 1;
    const int nx = 2 * side + 1, nz = 2 * high + 1;
    const Vector3f middle = range.at.cast<float>();
    std::vector<float> votes(nx * nx * nz);
    std::vector<Guess> all;
    const int steps = std::min(30, static_cast<int>(std::ceil(range.yaw_most * M_PI / 180 / YAW)));
    for (int s = -steps; s <= (steps == 30 ? steps - 1 : steps) && !stop; s++)
    {
        const float yaw = static_cast<float>(range.yaw * M_PI / 180) + s * YAW;
        const Eigen::Matrix3f r = Eigen::AngleAxisf(yaw, Vector3f::UnitZ()) * range.level.cast<float>();
        std::fill(votes.begin(), votes.end(), 0.f);
        for (const Around::Seen& a : now)
        {
            const Vector3f p = r * a.at, n = r * a.normal;
            for (const Around::Seen& b : before)
            {
                if (n.dot(b.normal) < 0.87f)
                    continue;
                const Vector3f d = (b.at - p - middle) / GRID;
                const int x = static_cast<int>(std::lround(d.x())) + side, y = static_cast<int>(std::lround(d.y())) + side, z = static_cast<int>(std::lround(d.z())) + high;
                if (x >= 0 && x < nx && y >= 0 && y < nx && z >= 0 && z < nz)
                    votes[(z * nx + y) * nx + x] += 1;
            }
        }
        // two best of this direction
        for (int k = 0; k < 2; k++)
        {
            float best = 0;
            int bx = 0, by = 0, bz = 0;
            for (int z = 1; z + 1 < nz; z++)
                for (int y = 1; y + 1 < nx; y++)
                    for (int x = 1; x + 1 < nx; x++)
                    {
                        const auto at = [&](int i, int j, int l) { return votes[((z + l) * nx + y + j) * nx + x + i]; };
                        const float v = at(0, 0, 0) + 0.5f * (at(1, 0, 0) + at(-1, 0, 0) + at(0, 1, 0) + at(0, -1, 0) + at(0, 0, 1) + at(0, 0, -1));
                        if (v > best)
                            best = v, bx = x, by = y, bz = z;
                    }
            if (best <= 0)
                break;
            all.push_back({ best, moved(r, middle + Vector3f(bx - side, by - side, bz - high) * GRID) });
            for (int z = bz - 1; z <= bz + 1; z++)
                for (int y = std::max(0, by - 2); y <= std::min(nx - 1, by + 2); y++)
                    for (int x = std::max(0, bx - 2); x <= std::min(nx - 1, bx + 2); x++)
                        votes[(z * nx + y) * nx + x] = 0;
        }
    }
    std::sort(all.begin(), all.end(), [](const Guess& a, const Guess& b) { return a.votes > b.votes; });
    std::vector<Guess> out;
    for (const Guess& g : all)
    {
        const bool near = std::any_of(out.begin(), out.end(), [&](const Guess& o)
                                      {
                                          const Eigen::Isometry3f d = opposite(o.move) * g.move;
                                          return d.translation().norm() < 0.8f && std::abs(Eigen::AngleAxisf(d.linear()).angle()) < 1.5f * YAW;
                                      });
        if (!near)
            out.push_back(g);
        if (out.size() == 10)
            break;
    }
    return out;
}

//! Lays the walls on their nearest counterparts again and again, with less and less distance allowed.
Eigen::Isometry3f settle(Eigen::Isometry3f m, const std::vector<Around::Seen>& now, const Around& before)
{
    for (const float reach : { 0.75f, 0.75f, 0.6f, 0.6f, 0.45f, 0.45f, 0.35f, 0.35f, 0.3f, 0.3f, 0.3f, 0.3f })
    {
        Eigen::Matrix<double, 6, 6> h = Eigen::Matrix<double, 6, 6>::Identity() * 1e-3;
        Eigen::Matrix<double, 6, 1> g = Eigen::Matrix<double, 6, 1>::Zero();
        for (const Around::Seen& a : now)
        {
            const Vector3f p = m * a.at;
            const Around::Seen* b = before.nearest(p, m.linear() * a.normal, reach);
            if (!b)
                continue;
            const float r = b->normal.dot(p - b->at), w = 1 / (1 + r * r * 400); // 5 cm
            Eigen::Matrix<double, 6, 1> j;
            j << b->normal.cast<double>(), (p - m.translation()).cross(b->normal).cast<double>();
            h += w * j * j.transpose();
            g -= w * r * j;
        }
        const Eigen::Matrix<double, 6, 1> d = h.ldlt().solve(g);
        if (!d.allFinite())
            break;
        m.translation() += d.head<3>().cast<float>();
        const Vector3f turn = d.tail<3>().cast<float>();
        if (turn.norm() > 0)
            m.linear() = (Eigen::AngleAxisf(turn.norm(), turn.normalized()) * Eigen::Quaternionf(m.linear())).normalized().toRotationMatrix();
        if (d.norm() < 1e-4 && reach <= 0.3f)
            break;
    }
    return m;
}

double lying(const Eigen::Isometry3f& m, const std::vector<Around::Seen>& now, const Around& before, std::vector<float>* off = nullptr, Eigen::Matrix3d* normals = nullptr)
{
    if (now.empty())
        return 0;
    size_t good = 0;
    for (const Around::Seen& a : now)
    {
        const Vector3f p = m * a.at;
        const Around::Seen* b = before.nearest(p, m.linear() * a.normal, 0.4f);
        const float r = b ? std::abs(b->normal.dot(p - b->at)) : 1;
        if (r > 0.08f)
            continue;
        good++;
        if (off)
            off->push_back(r);
        if (normals)
            *normals += (b->normal * b->normal.transpose()).cast<double>();
    }
    return static_cast<double>(good) / now.size();
}

double through(const Eigen::Isometry3f& m, const std::vector<Around::Seen>& now, const Around& before)
{
    size_t all = 0, hit = 0;
    for (size_t i = 0; i < now.size(); i += 2)
        all++, hit += before.between(m * now[i].from, m * now[i].at);
    return all ? static_cast<double>(hit) / all : 0;
}
} // namespace

Same same(const Around& now, const Around& before)
{
    std::vector<float> off;
    Eigen::Isometry3f between = Eigen::Isometry3f::Identity();
    between.translation() = (now.middle() - before.middle()).cast<float>();
    Same out;
    out.share = lying(between, some(now.walls(), 700), before, &off);
    if (off.empty())
        return out;
    std::nth_element(off.begin(), off.begin() + off.size() / 2, off.end());
    out.off = off[off.size() / 2];
    return out;
}

std::optional<Fit> fit(const Around& now, const Around& before, const Range& range, const std::atomic<bool>& stop)
{
    if (now.walls().size() < 100 || before.walls().size() < 100)
        return std::nullopt;
    const std::vector<Around::Seen> few = some(now.walls(), 200), many = some(now.walls(), 700), others = some(before.walls(), 1500), back = some(before.walls(), 700);
    struct Tried
    {
        double score;
        Eigen::Isometry3f move;
    };
    std::vector<Tried> tried;
    for (const Guess& g : vote(few, others, range, stop))
    {
        if (stop)
            return std::nullopt;
        const Eigen::Isometry3f m = settle(g.move, many, before);
        tried.push_back({ lying(m, many, before) + lying(opposite(m), back, now), m });
    }
    if (tried.empty())
        return std::nullopt;
    std::sort(tried.begin(), tried.end(), [](const Tried& a, const Tried& b) { return a.score > b.score; });
    Fit out;
    const Eigen::Isometry3f best = tried.front().move;
    for (const Tried& t : tried)
    {
        const Eigen::Isometry3f d = opposite(best) * t.move;
        if (d.translation().norm() > 0.5f || std::abs(Eigen::AngleAxisf(d.linear()).angle()) > 0.1f)
        {
            out.second = tried.front().score > 0 ? t.score / tried.front().score : 1;
            break;
        }
    }
    std::vector<float> off;
    Eigen::Matrix3d normals = Eigen::Matrix3d::Zero();
    out.share = lying(best, many, before, &off, &normals);
    out.back = lying(opposite(best), back, now);
    out.through = std::max(through(best, many, before), through(opposite(best), back, now));
    if (!off.empty())
    {
        std::nth_element(off.begin(), off.begin() + off.size() / 2, off.end());
        out.off = off[off.size() / 2];
        out.hold = Eigen::SelfAdjointEigenSolver<Eigen::Matrix3d>(normals / off.size()).eigenvalues()(0);
    }
    out.move.linear() = Eigen::Quaterniond(best.linear().cast<double>()).normalized().toRotationMatrix();
    out.move.translation() = best.translation().cast<double>();
    out.tilt = std::acos(std::clamp((out.move.linear() * range.level.transpose())(2, 2), -1.0, 1.0)) * 180 / M_PI;
    return out;
}
} // namespace live

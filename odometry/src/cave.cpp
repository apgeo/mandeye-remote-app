#include "cave.h"

#include "chunker.h"

#include <cmath>
#include <thread>

namespace live
{
namespace
{
constexpr double ROUND = 2 * M_PI; // rad
constexpr double WALK = 0.7; // m/s
constexpr double RING = WALK * Cave::LAP / ROUND; // m, radius
constexpr double G = 9.81;
constexpr int64_t FIRST_TIME = 1'000'000'000'000; // ns; a lidar's clock does not begin at zero

//! Not std::normal_distribution, which gives other numbers with another compiler.
struct Noise
{
    uint64_t state;
    double even()
    {
        state += 0x9E3779B97F4A7C15ull;
        uint64_t z = state;
        z = (z ^ z >> 30) * 0xBF58476D1CE4E5B9ull;
        z = (z ^ z >> 27) * 0x94D049BB133111EBull;
        return ((z ^ z >> 31) >> 11) * 0x1.0p-53;
    }
    double normal()
    {
        return std::sqrt(-2 * std::log(1 - even())) * std::cos(ROUND * even());
    }
};

double smoothly(double v) // 0 to 1
{
    v = std::clamp(v, 0.0, 1.0);
    return v * v * (3 - 2 * v);
}

double walked(double t)
{
    const double w = std::max(0.0, t - 3); // at rest before
    return WALK * (w - std::sqrt(M_PI / 2) * std::erf(w / std::sqrt(2)));
}
} // namespace

//! For Shift: after one round the passage lies higher than the first time, as a way that has drifted would show it.
double Cave::rise(double b) const
{
    return fault_.kind == Fault::Shift ? fault_.length * smoothly((b - 0.5) / 5) : 0;
}

//! Where gravity comes from. For Tilt it turns slowly, and the walls and the turning do not.
Eigen::Vector3d Cave::up(double t) const
{
    const double a = fault_.kind == Fault::Tilt ? fault_.length * M_PI / 180 * smoothly((t - fault_.begin) / 5) : 0;
    return { std::sin(a), 0, std::cos(a) };
}

double Cave::clearance(const Eigen::Vector3d& p, double about) const
{
    if (chamber_)
    {
        const double b = std::atan2(p.y(), p.x());
        const double side = 24 + 1.5 * std::sin(5 * b) + 0.5 * std::sin(17 * b + p.z()) + 0.2 * std::sin(41 * b + 3 * p.z()) - std::hypot(p.x(), p.y());
        const double roof = 10 + std::sin(p.x() / 3) + 0.7 * std::cos(p.y() / 2.5) + 0.2 * std::sin(2 * p.x()) * std::sin(2.2 * p.y()) - p.z();
        const double floor = p.z() + 1.7 + 0.2 * std::sin(p.x()) + 0.15 * std::cos(1.3 * p.y());
        return std::min({ side, roof, floor });
    }
    if (straight_)
    {
        const double x = p.x();
        // from 12 to 40 m the passage may be a straight, smooth tube
        const double rough = fault_.kind == Fault::Smooth ? 1 - smoothly((x - 12) / 3) * smoothly((40 - x) / 3) : 1;
        const double dy = p.y() - rough * 3 * std::sin(x / 8), dz = p.z() - rough * 0.5 * std::sin(x / 5);
        const double r = std::hypot(dy, dz), a = std::atan2(dz, dy);
        const double wall = 1.7 +
            rough * (0.3 * std::sin(1.3 * x) + 0.25 * std::sin(3 * a + x) + 0.1 * std::sin(7 * a - 2.3 * x) + 0.04 * std::sin(23 * a + 9 * x));
        return std::min(std::min(wall - r, x + 4), 80 - x);
    }
    const double b = std::atan2(p.y(), p.x());
    const double du = std::hypot(p.x(), p.y()) - RING - 0.8 * std::sin(3 * b);
    const double dz = p.z() - 0.5 * std::sin(2 * b) - rise(b + ROUND * std::round((about - b) / ROUND));
    const double r = std::hypot(du, dz), a = std::atan2(dz, du);
    return 1.7 + 0.3 * std::sin(13 * b) + 0.25 * std::sin(3 * a + 10 * b) + 0.1 * std::sin(7 * a - 23 * b) + 0.04 * std::sin(23 * a + 90 * b) - r;
}

double Cave::distance(const Eigen::Vector3d& from, const Eigen::Vector3d& ray, double about) const
{
    double d = 0.3;
    for (int i = 0; i < 80 && d < 40; i++)
    {
        const double free = clearance(from + d * ray, about);
        d = std::max(0.1, d + 0.6 * free); // the walls are uneven, so clearance() is not quite the distance
        if (std::abs(free) < 0.001)
            break;
    }
    return std::min(d, 40.0);
}

Eigen::Isometry3d Cave::truth(double t) const
{
    const double s = walked(t), w = std::max(0.0, t - 3), gain = 1 - std::exp(-w * w / 2);
    // everything that sways does so a whole number of times per round, so that one round joins the next
    const auto sway = [&](int times, double phase = 0) { return std::sin(ROUND * times * t / LAP + phase); };
    double yaw, extra = 0;
    Eigen::Vector3d at;
    if (straight_)
    {
        const double rough = fault_.kind == Fault::Smooth ? 1 - smoothly((s - 12) / 3) * smoothly((40 - s) / 3) : 1;
        at = { s, rough * 3 * std::sin(s / 8), rough * 0.5 * std::sin(s / 5) };
        yaw = rough * std::atan(3.0 / 8 * std::cos(s / 8));
        at.y() += 0.05 * gain * sway(81);
    }
    else
    {
        const double b = s / RING, r = RING + 0.8 * std::sin(3 * b) + 0.05 * gain * sway(81);
        at = { r * std::cos(b), r * std::sin(b), 0.5 * std::sin(2 * b) + rise(b) };
        yaw = b + M_PI / 2;
    }
    at.z() += -0.2 + 0.03 * gain * sway(162);
    if (fault_.kind == Fault::Turn) // to one side and back
    {
        const double v = (t - fault_.begin) / fault_.length;
        extra = 2.4 * (smoothly(2 * v) - smoothly(2 * v - 1));
    }
    yaw += gain * 0.25 * sway(10) + extra;
    const double pitch = 0.1 + gain * 0.12 * sway(16), roll = gain * 0.1 * sway(11, 1);
    Eigen::Isometry3d pose = Eigen::Isometry3d::Identity();
    pose.linear() = (Eigen::AngleAxisd(yaw, Eigen::Vector3d::UnitZ()) * Eigen::AngleAxisd(pitch, Eigen::Vector3d::UnitY()) *
                     Eigen::AngleAxisd(roll, Eigen::Vector3d::UnitX()))
                        .toRotationMatrix();
    pose.translation() = at;
    return pose;
}

Chunk Cave::make(int64_t index) const
{
    Noise noise{ static_cast<uint64_t>(index) * 7919 + 360 };
    const double rate = chamber_ ? POINTS_MOST : POINTS;
    Chunk out;
    Chunker chunker(static_cast<int>(RATE / 10), thin_, [&](Chunk&& c) { out = std::move(c); });
    const int64_t first_sample = index * static_cast<int64_t>(RATE / 10), first_point = index * static_cast<int64_t>(rate / 10);
    const int per_sample = static_cast<int>(rate / RATE);
    const auto during = [&](double t) { return fault_.length > 0 && t >= fault_.begin && t < fault_.begin + fault_.length; };
    for (int i = 0; i <= RATE / 10; i++)
    {
        const double t = (first_sample + i) / RATE, h = 1e-3;
        const Eigen::Isometry3d before = truth(t - h), here = truth(t), after = truth(t + h);
        const Eigen::Vector3d push = (after.translation() - 2 * here.translation() + before.translation()) / (h * h) + G * up(t);
        const Eigen::Vector3d force = here.linear().transpose() * push / G;
        const Eigen::AngleAxisd turn(Eigen::Matrix3d(here.linear().transpose() * after.linear()));
        const Eigen::Vector3d gyro = turn.axis() * turn.angle() / h;
        Motion m{ FIRST_TIME + std::llround(t * 1e9) };
        for (int k = 0; k < 3; k++)
        {
            m.gyro[k] = static_cast<float>(gyro[k] + 0.003 * noise.normal());
            m.force[k] = static_cast<float>(force[k] + 0.003 * noise.normal());
        }
        chunker.add(m);
        for (int k = 0; k < per_sample && i < RATE / 10; k++)
        {
            const int64_t n = first_point + i * per_sample + k;
            const double at = n / rate, side = (n % 4) * M_PI / 2;
            const double azimuth = std::fmod(ROUND * 10.07 * at, ROUND) + side;
            const double height = (22.5 + 29.5 * std::sin(ROUND * 183.3 * at + (n % 4) * 0.4)) * M_PI / 180; // -7 to 52 degrees
            const Eigen::Vector3d ray(std::cos(height) * std::cos(azimuth), std::cos(height) * std::sin(azimuth), std::sin(height));
            RawPoint p{ FIRST_TIME + std::llround(at * 1e9), 0, 0, 0, 0 };
            if (fault_.kind == Fault::Cover && during(at))
            {
                const Eigen::Vector3f hand = ray.cast<float>() * static_cast<float>(0.15 + 0.01 * noise.normal());
                p.x = hand.x(), p.y = hand.y(), p.z = hand.z();
            }
            else if (!(fault_.kind == Fault::Blind && during(at) && noise.even() < 0.97))
            {
                const Eigen::Isometry3d pose = truth(at);
                const double d = distance(pose.translation(), pose.linear() * ray, walked(at) / RING);
                const Eigen::Vector3f hit = (ray * (d + 0.015 * noise.normal())).cast<float>();
                p.x = hit.x(), p.y = hit.y(), p.z = hit.z();
                p.bright = static_cast<uint8_t>(std::clamp(15 / (1 + d), 1.0, 31.0));
            }
            chunker.add(p);
        }
    }
    out.number = static_cast<uint32_t>(index);
    return out;
}

Chunk Cave::chunk(int64_t index) const
{
    const auto round = static_cast<int64_t>(LAP * 10), begin = static_cast<int64_t>(BEGIN * 10);
    const int64_t same = straight_ || fault_.kind != Fault::None || index < begin + round ? index : begin + (index - begin) % round;
    Chunk c = same < static_cast<int64_t>(ready_.size()) ? ready_[same] : make(same);
    const int64_t later = (index - same) * 100'000'000 + (fault_.kind == Fault::Clock && index * 0.1 >= fault_.begin ? static_cast<int64_t>(fault_.length * 1e9) : 0);
    for (Motion& m : c.motion)
        m.t += later;
    c.number = static_cast<uint32_t>(index);
    return c;
}

void Cave::prepare(double seconds, int threads, std::atomic<float>& progress, const std::atomic<bool>& stop)
{
    ready_.assign(static_cast<size_t>((straight_ || fault_.kind != Fault::None ? seconds : std::min(seconds, BEGIN + LAP)) * 10), {});
    std::atomic<size_t> next{ 0 };
    std::vector<std::thread> all;
    const auto work = [&]
    {
        for (size_t i; (i = next++) < ready_.size() && !stop;)
        {
            ready_[i] = make(static_cast<int64_t>(i));
            progress = static_cast<float>(i + 1) / ready_.size();
        }
    };
    for (int i = 1; i < threads; i++)
        all.emplace_back(work);
    work();
    for (std::thread& t : all)
        t.join();
}
} // namespace live

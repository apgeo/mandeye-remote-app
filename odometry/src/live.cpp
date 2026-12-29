#include "live.h"

#include <cmath>
#include <cstring>
#include <stdexcept>

namespace live
{
Live::Live(const Settings& s) : settings_(s), odometry_(s), automatic_(s), checks_(s), rest_(s)
{
    write("MPX1\0\0\0\0", 8);
}

void Live::write(const void* data, size_t size)
{
    const auto* p = static_cast<const uint8_t*>(data);
    messages_.insert(messages_.end(), p, p + size);
}

void Live::add(const uint8_t* message, size_t size, double waiting)
{
    if (size >= 20 && !std::memcmp(message, "MLG1", 4))
    {
        uint32_t v[3]; // run, first, last
        std::memcpy(v, message + 8, sizeof v);
        // tenths of a second each, more or less; the time stamps of the next chunk say it exactly
        if (chunks_)
            checks_.gone((v[2] - v[1] + 1) * 0.005 * settings_.number("calculation", "samples_per_chunk"));
        next_ = v[2] + 1;
        return;
    }
    const Chunk chunk = read_chunk(message, size);
    if (chunks_ && chunk.run == run_ && chunk.number < next_)
        return; // sent twice
    run_ = chunk.run;
    next_ = chunk.number + 1;
    add(chunk, waiting);
}

void Live::add(const Chunk& chunk, double waiting)
{
    if (chunk.motion.empty())
        return;
    for (const Chunk& piece : pieces(chunk, settings_.number("calculation", "bridge_s")))
        calculate(piece, waiting);
}

void Live::calculate(const Chunk& chunk, double waiting)
{
    chunks_++;
    waiting_ = waiting;
    step_ = odometry_.add(chunk);
    const double length = (chunk.motion.back().t - chunk.motion.front().t) * 1e-9 * chunk.motion.size() / std::max<size_t>(1, chunk.motion.size() - 1);
    now_ += length;
    last_t_ = chunk.motion.back().t;
    resting_ = rest_.add(chunk, step_, now_);
    if (step_.state == State::Lost)
        breaks_++;

    for (const Event& e : checks_.add(chunk, step_, odometry_, waiting))
    {
        const auto& how = settings_.all()["checks"][e.kind];
        events_.push_back({ { "id", next_event_++ }, { "kind", e.kind }, { "phase", e.phase }, { "lidar_ns", e.t }, { "x", e.place.x() }, { "y", e.place.y() },
                            { "z", e.place.z() }, { "value", e.value }, { "text", e.text }, { "show", how["show"] }, { "sound", how["sound"] },
                            { "vibrate", how["vibrate"] }, { "notify", how["notify"] } });
    }
    show(step_);

    if (step_.placed && length > 0)
    {
        load_ = step_.wall_ms / 1000 / length;
        if (automatic_.add(now_, load_, waiting, heat_))
            odometry_.use(settings_.preset(automatic_.preset()));
    }
}

void Live::scanner(int64_t t, const float place[3], const float turn[4], bool sound)
{
    Eigen::Isometry3d pose = Eigen::Isometry3d::Identity();
    pose.linear() = Eigen::Quaterniond(turn[3], turn[0], turn[1], turn[2]).normalized().toRotationMatrix();
    pose.translation() = Eigen::Vector3d(place[0], place[1], place[2]);
    checks_.theirs(t, pose, sound);
}

void Live::show(const Step& step)
{
    if (step.state == State::Lost)
        lost_ = true, lost_until_ = now_ + 1;
    else if (step.placed)
        lost_ = false;
    const uint32_t status = lost_ || now_ < lost_until_ ? 3 : !step.placed ? 0 : checks_.poor() ? 2 : 1;
    if (step.placed)
    {
        const Eigen::Vector3d at = step.poses.back().translation();
        if ((at - marked_).norm() > 0.25) // not the swaying of a scanner at rest
        {
            walked_ += (at - marked_).norm();
            marked_ = at;
        }
    }
    static_assert(sizeof(float) == 4);
#pragma pack(push, 1)
    struct
    {
        char kind[4] = { 'M', 'P', 'P', '1' };
        uint32_t size = 48;
        uint64_t t;
        uint32_t status, breaks;
        float v[8];
    } head;
#pragma pack(pop)
    head.t = static_cast<uint64_t>(last_t_);
    head.status = status;
    head.breaks = breaks_;
    if (step.placed)
        pose_ = step.poses.back();
    const Eigen::Quaterniond q(pose_.linear());
    const Eigen::Vector3d p = pose_.translation();
    const double v[8] = { p.x(), p.y(), p.z(), q.x(), q.y(), q.z(), q.w(), walked_ };
    for (int i = 0; i < 8; i++)
        head.v[i] = static_cast<float>(v[i]);
    write(&head, sizeof head);

    const double grid = settings_.number("shown", "grid_m");
    const size_t most = static_cast<size_t>(settings_.number("shown", "points_most"));
    std::vector<int16_t> points;
    for (size_t i = 0; i < step.seen.size() && shown_.size() < most; i++)
    {
        const Eigen::Vector3f& s = step.seen[i];
        uint64_t key = 0;
        bool near_enough = true;
        for (int k = 0; k < 3; k++)
        {
            near_enough &= std::abs(s[k]) < 320; // what fits into 16 bits in cm
            key = key << 21 | (static_cast<uint64_t>(static_cast<int64_t>(std::floor(s[k] / grid))) & 0x1FFFFF);
        }
        if (!near_enough || !shown_.insert(key).second)
            continue;
        for (int k = 0; k < 3; k++)
            points.push_back(static_cast<int16_t>(std::lround(s[k] * 100)));
        points.push_back(255);
    }
    if (!points.empty())
    {
        const uint32_t size = static_cast<uint32_t>(points.size() * 2);
        write("MPM1", 4);
        write(&size, 4);
        write(points.data(), size);
    }
}

std::vector<uint8_t> Live::take_messages()
{
    return std::exchange(messages_, {});
}

std::string Live::take_events()
{
    if (events_.empty())
        return "[]";
    return std::exchange(events_, nlohmann::json::array()).dump();
}

std::string Live::numbers() const
{
    const auto tilt = checks_.values().find("tilt");
    return nlohmann::json{ { "preset", automatic_.preset() }, { "reason", automatic_.reason() }, { "chunks", chunks_ }, { "load", load_ },
                           { "waiting_s", waiting_ }, { "ms", step_.wall_ms }, { "matched", step_.matched }, { "off_wall_m", step_.off_wall },
                           { "hold", step_.hold }, { "repetitions", step_.repetitions }, { "speed_mps", step_.speed }, { "turn_dps", step_.turn },
                           { "map_cells", step_.map_cells }, { "placed", step_.placed ? 1 : 0 }, { "wide", step_.wide ? 1 : 0 },
                           { "breaks", breaks_ }, { "walked_m", walked_ }, { "rest_s", resting_ },
                           { "tilt_deg", tilt == checks_.values().end() ? -1 : tilt->second } }
        .dump();
}
} // namespace live

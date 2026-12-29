#include "live.h"

#include <cmath>
#include <cstring>
#include <stdexcept>

namespace live
{
Live::Live(const Settings& s) : settings_(s), odometry_(s), automatic_(s), checks_(s), rest_(s), loops_(s), keep_(s.all()["loops"]["on"])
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
        event(e);
    loops_.add(step_, static_cast<int>(breaks_), now_);
    if (loops_.remade()) // recognised the earlier map, or was wrong about that
    {
        again();
        Event e{ "loop", "begin", last_t_, pose_.translation(), 0, loops_.said() };
        event(e);
        loop_until_ = now_ + settings_.check("loop", "clear_s");
    }
    if (const auto gap = loops_.closed())
    {
        event({ "loop", "begin", last_t_, pose_.translation(), *gap, message("loop", *gap) });
        loop_until_ = now_ + settings_.check("loop", "clear_s");
    }
    else if (loop_until_ >= 0 && now_ >= loop_until_)
    {
        event({ "loop", "end", last_t_, pose_.translation(), 0, "" });
        loop_until_ = -1;
    }
    show(step_);

    if (step_.placed && length > 0)
    {
        load_ = step_.wall_ms / 1000 / length;
        if (automatic_.add(now_, load_, waiting, heat_))
            odometry_.use(settings_.preset(automatic_.preset()));
    }
}

void Live::event(const Event& e)
{
    const auto& how = settings_.all()["checks"][e.kind];
    const Eigen::Vector3d at = loops_.straight().at(now_) * e.place;
    events_.push_back({ { "id", next_event_++ }, { "kind", e.kind }, { "phase", e.phase }, { "lidar_ns", e.t }, { "x", at.x() }, { "y", at.y() }, { "z", at.z() },
                        { "value", e.value }, { "text", e.text }, { "show", how["show"] }, { "sound", how["sound"] }, { "vibrate", how["vibrate"] }, { "notify", how["notify"] } });
}

void Live::loop(Loop what)
{
    if (what == Loop::Check || what == Loop::Start)
        loops_.check(what == Loop::Start);
    else if (what == Loop::Straighten ? loops_.straighten() : loops_.undo())
        again();
}

std::string Live::moved(const std::string& places) const
{
    nlohmann::json out = nlohmann::json::array();
    for (const auto& p : nlohmann::json::parse(places))
    {
        const int64_t t = p.at(0).get<int64_t>();
        double now = now_;
        for (const Point& w : way_) // not sorted if the clock jumped
        {
            if (w.t > t)
                break;
            now = w.now;
        }
        const Eigen::Vector3d x = loops_.moved(now, { p.at(1).get<double>(), p.at(2).get<double>(), p.at(3).get<double>() });
        out.push_back({ x.x(), x.y(), x.z() });
    }
    return out.dump();
}

void Live::earlier(const uint8_t* data, size_t size)
{
    const std::vector<PlacePtr> places = read_places(data, size);
    loops_.earlier(places);
    ankerl::unordered_dense::set<uint64_t> seen;
    const double grid = settings_.number("shown", "earlier_grid_m");
    for (const PlacePtr& p : places)
        for (const Wall& w : p->walls)
        {
            const Eigen::Vector3d at = p->pose.translation() + w.at().cast<double>();
            uint64_t key = 0;
            for (int k = 0; k < 3; k++)
                key = key << 21 | (static_cast<uint64_t>(static_cast<int64_t>(std::floor(at[k] / grid))) & 0x1FFFFF);
            if (at.cwiseAbs().maxCoeff() < 320 && seen.insert(key).second)
                for (int k = 0; k < 4; k++)
                    old_points_.push_back(k < 3 ? static_cast<int16_t>(std::lround(at[k] * 100)) : 255 | EARLIER << 8);
        }
}

std::vector<uint8_t> Live::kept() const
{
    std::vector<PlacePtr> mine;
    for (size_t k = loops_.old(); k < loops_.places().size(); k++)
    {
        const Place& p = *loops_.places()[k];
        const Eigen::Isometry3d m = loops_.straight().at(p.now);
        auto now = std::make_shared<Place>(p);
        now->pose = m * p.pose;
        for (Wall& w : now->walls)
            w = Wall(m.linear().cast<float>() * w.at(), m.linear().cast<float>() * w.normal());
        mine.push_back(now);
    }
    return mine.empty() ? std::vector<uint8_t>{} : write_places(mine);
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
    if (step.placed)
        pose_ = step.poses.back();
    const Point p = here_ = { now_, last_t_, status, breaks_, pose_.translation(), Eigen::Quaterniond(pose_.linear()), walked_ };
    write(p);
    if (keep_ && (way_.empty() || status != way_.back().status || (p.at - way_.back().at).norm() > 0.2))
        way_.push_back(p);

    const double grid = settings_.number("shown", "grid_m");
    const size_t most = static_cast<size_t>(settings_.number("shown", "points_most"));
    const Eigen::Isometry3f straight = loops_.straight().at(now_).cast<float>();
    const auto place = static_cast<uint16_t>(std::min<size_t>(loops_.places().size(), 65535)); // the one that is growing
    std::vector<int16_t> fresh;
    for (size_t i = 0; i < step.seen.size() && shown_.size() < most; i++)
    {
        const Eigen::Vector3f &s = step.seen[i], x = straight * s;
        uint64_t key = 0;
        bool near_enough = true;
        for (int k = 0; k < 3; k++)
        {
            near_enough &= std::abs(s[k]) < 320 && std::abs(x[k]) < 320; // what fits into 16 bits in cm
            key = key << 21 | (static_cast<uint64_t>(static_cast<int64_t>(std::floor(s[k] / grid))) & 0x1FFFFF);
        }
        if (!near_enough || !shown_.insert(key).second)
            continue;
        const auto cm = [](float v) { return static_cast<int16_t>(std::lround(v * 100)); };
        if (keep_)
            points_.push_back({ { cm(s.x()), cm(s.y()), cm(s.z()) }, place });
        fresh.insert(fresh.end(), { cm(x.x()), cm(x.y()), cm(x.z()), 255 });
    }
    points(fresh);
}

void Live::write(const Point& p)
{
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
    head.t = static_cast<uint64_t>(p.t);
    head.status = p.status;
    head.breaks = p.breaks;
    const Eigen::Isometry3d m = loops_.straight().at(p.now);
    const Eigen::Quaterniond q = Eigen::Quaterniond(m.linear()) * p.turn;
    const Eigen::Vector3d at = m * p.at;
    const double v[8] = { at.x(), at.y(), at.z(), q.x(), q.y(), q.z(), q.w(), p.walked };
    for (int i = 0; i < 8; i++)
        head.v[i] = static_cast<float>(v[i]);
    write(&head, sizeof head);
}

void Live::points(const std::vector<int16_t>& points)
{
    constexpr size_t MOST = 1'600'000; // 3 MB; the receiver takes at most 4 MB at once
    for (size_t i = 0; i < points.size(); i += MOST)
    {
        const uint32_t size = static_cast<uint32_t>(std::min(MOST, points.size() - i) * 2);
        write("MPM1", 4);
        write(&size, 4);
        write(points.data() + i, size);
    }
}

void Live::again()
{
    messages_.clear(); // what is left there comes with the rest
    write("MPX1\0\0\0\0", 8);
    std::vector<Eigen::Isometry3f> by;
    for (const PlacePtr& p : loops_.places())
        by.push_back(loops_.straight().at(p->now).cast<float>());
    by.push_back(loops_.straight().at(now_).cast<float>());
    std::vector<int16_t> all;
    all.reserve(points_.size() * 4);
    for (const Shown& p : points_)
    {
        const Eigen::Vector3f x = by[std::min<size_t>(p.place, by.size() - 1)] * (Eigen::Vector3f(p.at[0], p.at[1], p.at[2]) / 100) * 100;
        if (x.cwiseAbs().maxCoeff() < 32000)
            all.insert(all.end(), { static_cast<int16_t>(std::lround(x.x())), static_cast<int16_t>(std::lround(x.y())), static_cast<int16_t>(std::lround(x.z())), 255 });
    }
    if (loops_.earlier() == Loops::Earlier::Found)
        points(old_points_);
    points(all);
    for (const Point& p : way_)
        write(p);
    if (chunks_)
        write(here_);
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
    static const char* const EARLIER_STATES[] = { "none", "looking", "found", "not" };
    const auto tilt = checks_.values().find("tilt");
    return nlohmann::json{ { "preset", automatic_.preset() }, { "reason", automatic_.reason() }, { "chunks", chunks_ }, { "load", load_ },
                           { "waiting_s", waiting_ }, { "ms", step_.wall_ms }, { "matched", step_.matched }, { "off_wall_m", step_.off_wall },
                           { "hold", step_.hold }, { "repetitions", step_.repetitions }, { "speed_mps", step_.speed }, { "turn_dps", step_.turn },
                           { "map_cells", step_.map_cells }, { "placed", step_.placed ? 1 : 0 }, { "wide", step_.wide ? 1 : 0 },
                           { "breaks", breaks_ }, { "walked_m", walked_ }, { "rest_s", resting_ },
                           { "loop",
                             { { "closed", loops_.loops().size() }, { "gap_m", loops_.gap() }, { "straightened", loops_.versions() - 1 }, { "checking", loops_.checking() },
                               { "said", loops_.said() }, { "earlier", EARLIER_STATES[static_cast<int>(loops_.earlier())] }, { "changes", loops_.changes() } } },
                           { "tilt_deg", tilt == checks_.values().end() ? -1 : tilt->second } }
        .dump();
}
} // namespace live

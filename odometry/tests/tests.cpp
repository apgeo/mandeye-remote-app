// Checks of the parts that need no cave: messages, thinning, settings, choice of preset, warnings. No framework.
#include "chunker.h"
#include "cave.h"
#include "live.h"
#include "loops.h"
#include "shown.h"

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <set>

using namespace live;

namespace
{
int failed = 0;

#define CHECK(what) \
    do \
    { \
        if (!(what)) \
            failed++, std::printf("FAIL line %d: %s\n", __LINE__, #what); \
    } while (0)

std::string error(const std::function<void()>& f)
{
    try
    {
        f();
    }
    catch (const std::exception& e)
    {
        return e.what();
    }
    return "";
}

Chunk quiet(int64_t begin, uint32_t number)
{
    Chunk c;
    c.number = number;
    c.returns = 10000;
    for (int i = 0; i < 20; i++)
        c.motion.push_back({ begin + i * 5'000'000, { 0, 0, 0 }, { 0, 0, 1 } });
    return c;
}

void messages()
{
    Chunk c = quiet(1'700'000'000'123'456'789, 7);
    c.run = 5, c.clock_jumped = true, c.missed = 3, c.thin = 0.1f, c.empty = 9, c.near = { 1, 2, 3, 4, 5 };
    c.points = { { 1.234f, -56.789f, 0.001f, 19, 31 }, { -130.9f, 130.9f, 0, 0, 1 } };
    const auto m = write_chunk(c);
    const Chunk d = read_chunk(m.data(), m.size());
    CHECK(d.run == 5 && d.number == 7 && d.clock_jumped && d.missed == 3 && d.empty == 9 && d.near == c.near && d.returns == 10000);
    CHECK(d.motion.size() == 20 && d.motion[19].t == c.motion[19].t && d.motion[3].force == c.motion[3].force);
    CHECK(d.points.size() == 2 && std::abs(d.points[0].y + 56.789f) < 1e-3f && d.points[0].sample == 19 && d.points[0].bright == 31);
    CHECK(std::abs(d.points[1].x + 130.9f) < 1e-3f);
    for (size_t cut : { size_t(0), size_t(10), size_t(60), m.size() - 1 })
        CHECK(error([&] { read_chunk(m.data(), cut); }) != "");
    auto bad = m;
    bad[52] = 0xFF; // number of points
    CHECK(error([&] { read_chunk(bad.data(), bad.size()); }) != "");
    for (const float bad : { std::nanf(""), INFINITY })
    {
        Chunk spoiled = quiet(1'000'000'000, 1);
        spoiled.motion[2].gyro[1] = bad;
        const auto m = write_chunk(spoiled);
        CHECK(error([&] { read_chunk(m.data(), m.size()); }) == "damaged chunk");
    }
}

void thinning()
{
    std::vector<Point> p;
    for (int i = 0; i < 1000; i++)
        p.push_back({ 1.0f + (i % 10) * 0.2f, -0.05f, 2, static_cast<uint8_t>(i / 50), 0 });
    thin(p, 0.1f);
    CHECK(p.size() == 10);
    double samples = 0;
    for (const Point& q : p)
        samples += q.sample;
    CHECK(samples / p.size() > 4 && samples / p.size() < 15); // from any time of the chunk
    std::vector<Point> none;
    thin(none, 0.1f);
    CHECK(none.empty());
}

void cutting()
{
    std::vector<Chunk> out;
    Chunker c(20, 0, [&](Chunk&& x) { out.push_back(std::move(x)); });
    for (int i = 0; i < 100; i++)
    {
        if (i < 45 || i >= 50) // 25 ms without motion data
            c.add(Motion{ 1000 + i * 5'000'000ll });
        for (int k = 0; k < 10; k++)
            c.add(RawPoint{ 1000 + i * 5'000'000ll + k * 500'000, k == 0 ? 0.f : k == 1 ? 0.05f : 2.f, 0, 0, 1 });
    }
    CHECK(out.size() == 4);
    CHECK(out[0].returns == 200 && out[0].empty == 20 && out[0].near[0] == 20 && out[0].near[4] == 20 && out[0].points.size() == 160);
    CHECK(out[0].points[0].sample == 0 && out[0].points.back().sample == 19);
    CHECK(out[2].returns == 200 + 11); // points up to 10 ms after the last sample before the hole still count
    CHECK(out[1].number == 1);
    c.add(Motion{ 500'000'000 });
    c.add(Motion{ 1'100'000'000 }); // a long hole ends a chunk
    CHECK(out.size() == 5 && out[4].motion.back().t == 500'000'000);
}

void holes()
{
    Chunk c = quiet(1'000'000'000, 3);
    c.missed = 2;
    c.near[2] = 100;
    for (uint8_t i = 0; i < 20; i++)
        c.points.push_back({ 1.0f + i, 0, 0, i, 0 });
    CHECK(pieces(c, 0.5).size() == 1 && pieces(c, 0.5)[0].points.size() == 20);
    CHECK(pieces(Chunk{}, 0.5).size() == 1);
    Chunk hole = c;
    for (int i = 5; i < 20; i++)
        hole.motion[i].t += 1'800'000'000;
    auto p = pieces(hole, 0.5);
    CHECK(p.size() == 2 && p[0].motion.size() == 5 && p[1].motion.size() == 15 && p[0].points.size() == 5 && p[1].points.size() == 15);
    CHECK(p[1].points[0].sample == 0 && p[1].points[0].x == 6 && p[0].returns == 2500 && p[1].returns == 7500 && p[1].near[2] == 75);
    CHECK(p[0].missed == 2 && p[1].missed == 0);
    Chunk back = c;
    for (int i = 5; i < 20; i++)
        back.motion[i].t -= 900'000'000;
    CHECK(pieces(back, 0.5).size() == 2);
    std::swap(c.motion[7], c.motion[8]); // only mixed up
    p = pieces(c, 0.5);
    CHECK(p.size() == 1 && p[0].motion.size() == 19 && p[0].points.size() == 20 && p[0].points[19].sample == 18);

    // through the whole calculation: walking on while nothing arrives, the hole inside a chunk
    const Settings s;
    Cave cave(0.1f, true);
    std::atomic<float> progress{ 0 };
    cave.prepare(27, 4, progress, std::atomic<bool>{ false });
    Live live(s);
    std::string said;
    for (int i = 0; i < 268; i++)
    {
        if (i >= 200 && i < 218)
            continue;
        Chunk now = cave.chunk(i);
        if (i == 199) // the second half is that of the chunk 1.8 s later
        {
            const Chunk later = cave.chunk(217);
            std::copy(later.motion.begin() + 10, later.motion.end(), now.motion.begin() + 10);
            std::erase_if(now.points, [](const Point& q) { return q.sample >= 10; });
            for (const Point& q : later.points)
                if (q.sample >= 10)
                    now.points.push_back(q);
        }
        live.add(now, 0);
        for (const auto& e : nlohmann::json::parse(live.take_events()))
            if (e["phase"] == "begin")
                said += e["kind"].get<std::string>() + " ";
        CHECK(i < 32 || i == 199 || (i >= 218 && i < 239) || // the way up is found again first
              nlohmann::json::parse(live.numbers())["placed"] == 1);
    }
    CHECK(said == "gap ");
    CHECK(nlohmann::json::parse(live.numbers())["breaks"] == 1); // not bridged as if nothing had been
}

void settings()
{
    const Settings s;
    CHECK(s.text("where") == "scanner" && s.first_preset() == "balanced" && s.finest_thinning() == 0.1);
    CHECK(Settings(s.all().dump()).all() == s.all()); // what is exported can be imported
    CHECK(Settings(R"({"quality":"fast"})").finest_thinning() == 0.2);
    CHECK(Settings(R"({"presets":{"fast":{"repetitions":7}}})").preset("fast").repetitions == 7);
    CHECK(error([] { Settings(R"({"presets":{"fast":{"repetition":7}}})"); }) == "presets.fast.repetition: is not known");
    CHECK(error([] { Settings(R"({"calculation":{"threads":0}})"); }).find("calculation.threads: must be between 1") == 0);
    CHECK(error([] { Settings(R"({"calculation":{"threads":"two"}})"); }) == "calculation.threads: must be a number");
    CHECK(error([] { Settings(R"({"checks":{"lost":{"sound":1}}})"); }) == "checks.lost.sound: must be true or false");
    CHECK(error([] { Settings(R"({"where":"moon"})"); }).find("where: must be one of") == 0);
    // values that would hang, silence everything or never stop talking
    for (const char* bad : { R"({"checks":{"walls":{"apart_most_m":1e6,"grid_m":0.02}}})", R"({"checks":{"walls":{"apart_most_m":5,"grid_m":0.02}}})",
                             R"({"calculation":{"settle_s":1e6}})", R"({"calculation":{"near_m":5,"far_m":5}})", R"({"checks":{"turn":{"repeat_s":0}}})",
                             R"({"stream":{"waiting_most_s":600}})", R"({"checks":{"weak":{"min_s":1e6}}})", R"({"checks":{"weak":{"grace_s":1e6}}})",
                             R"({"loops":{"way_least_m":7}})", R"({"loops":{"place_every_m":20}})", R"({"loops":{"pause_m":0}})", R"({"loops":{"reach_m":100}})",
                             R"({"loops":{"wall_m":0.1,"places_most":3000}})", R"({"shown":{"points_most":10000000}})" })
        CHECK(error([&] { Settings{ bad }; }).find(" must be ") != std::string::npos);
    CHECK(error([] { Settings(R"({"calculation":{"near_m":5,"far_m":5}})"); }) == "calculation.near_m: must be less than far_m, which is 5");
    CHECK(error([] { Settings(R"({"checks":{"walls":{"apart_most_m":3}}})"); }) == "");
    CHECK(error([] { Settings("{"); }).find("not JSON") != std::string::npos);
}

void choice()
{
    Automatic a{ Settings() };
    double t = 0;
    const auto run = [&](double seconds, double load, double waiting, int heat)
    {
        for (double end = t + seconds; t < end; t += 0.1)
            a.add(t, load, waiting, heat);
        return a.preset();
    };
    CHECK(run(50, 0.5, 0, 0) == "balanced"); // neither busy nor free
    CHECK(run(10, 1.2, 1, 0) == "fast" && a.reason() == "behind");
    CHECK(run(50, 0.2, 0, 0) == "fast"); // not at once
    CHECK(run(30, 0.2, 0, 0) == "balanced" && a.reason() == "room");
    CHECK(run(10, 1.2, 0, 0) == "fast"); // did not last, so the next attempt comes later
    CHECK(run(90, 0.2, 0, 0) == "fast");
    CHECK(run(60, 0.2, 0, 0) == "balanced");
    CHECK(run(200, 0.2, 0, 0) == "precise");
    CHECK(run(12, 0.2, 0, 4) == "fast" && a.reason() == "heat");
    CHECK(run(300, 0.2, 0, 2) == "fast"); // still warm
    CHECK(run(300, 0.2, 30, 0) == "fast"); // catching up after a gap
    Automatic fixed{ Settings(R"({"quality":"precise"})") };
    for (int i = 0; i < 1000; i++)
        CHECK(!fixed.add(i, 5, 100, 6));
}

void warnings()
{
    const Settings s(R"({"checks":{"turn":{"min_s":0.3,"clear_s":1,"repeat_s":5}}})");
    Odometry map(s);
    Checks checks(s);
    int64_t t = 1'000'000'000;
    uint32_t n = 0;
    std::string said;
    const auto run = [&](int chunks, double turn, int64_t jump = 0)
    {
        said.clear();
        t += jump;
        for (int i = 0; i < chunks; i++, t += 100'000'000)
        {
            Step step;
            step.turn = turn;
            for (const Event& e : checks.add(quiet(t, n++), step, map, 0))
                said += e.kind + ":" + e.phase + " ";
        }
        return said;
    };
    CHECK(run(20, 10) == "");
    CHECK(run(2, 200) == ""); // too short
    CHECK(run(5, 10) == "");
    CHECK(run(10, 200) == "turn:begin ");
    CHECK(run(5, 10) == ""); // not over yet
    CHECK(run(42, 200) == "turn:repeat ");
    CHECK(run(20, 10) == "turn:end ");
    CHECK(run(1, 0, 500'000'000) == "gap:begin ");
    CHECK(run(60, 0) == "gap:end ");
    CHECK(run(1, 0, -5'000'000'000) == "clock:begin ");
    CHECK(run(60, 0) == "clock:end ");
    CHECK(run(1, 0, 3'600'000'000'000) == "clock:begin ");
    checks.gone(3);
    CHECK(run(1, 0, 3'000'000'000).find("gap:begin") != std::string::npos);
    CHECK(run(60, 0) == "clock:end gap:end " || said == "gap:end clock:end ");
    CHECK(run(1, 0, 20'000'000'000) == "gap:begin "); // a step forward is a pause
    CHECK(run(60, 0) == "gap:end ");
    said.clear();
    for (int i = 0; i < 10; i++, t += 100'000'000) // motion data without points
    {
        Chunk c = quiet(t, n++);
        c.returns = 0;
        for (const Event& e : checks.add(c, Step{}, map, 0))
            said += e.kind + ":" + e.phase + " ";
    }
    CHECK(said == "gap:begin ");
}

//! "lost" and the messages of what caused it.
void losing()
{
    const Settings s;
    Odometry map(s);
    Checks checks(s);
    int64_t t = 1'000'000'000;
    uint32_t n = 0;
    double now = 0;
    const auto run = [&](int chunks, State state, bool placed, int64_t jump = 0)
    {
        std::string said;
        t += jump;
        for (int i = 0; i < chunks; i++, t += 100'000'000, now += 0.1)
        {
            Step step;
            step.state = i == 0 || state != State::Lost ? state : State::Waiting;
            step.placed = placed;
            step.matched = 1, step.hold = 0.3;
            if (placed)
                step.times = { t }, step.poses = { Eigen::Isometry3d::Identity() };
            for (const Event& e : checks.add(quiet(t, n++), step, map, 0))
                said += e.kind + ":" + e.phase + (e.text.find("anew") == std::string::npos ? " " : "(anew) ");
        }
        return said;
    };
    CHECK(run(50, State::Following, true) == "");
    CHECK(run(100, State::Lost, false) == "lost:begin "); // still open after 10 s without a place
    CHECK(run(5, State::Following, true) == "");
    CHECK(run(20, State::Following, true) == "lost:end ");
    // one cause, one message
    CHECK(run(2, State::Lost, false, 8'000'000'000) == "gap:begin(anew) ");
    CHECK(run(100, State::Following, true) == "gap:end(anew) ");
    CHECK(run(2, State::Lost, false, -8'000'000'000) == "clock:begin(anew) ");
    CHECK(run(100, State::Following, true) == "clock:end(anew) ");
    // but if nothing can be followed after the pause, that is said too
    CHECK(run(40, State::Lost, false, 8'000'000'000) == "gap:begin(anew) lost:begin ");
}

//! At rest the map does not grow, and few points meet it: that is no poor view.
void poor_view()
{
    const Settings s;
    Odometry map(s);
    Checks checks(s);
    int64_t t = 1'000'000'000;
    uint32_t n = 0;
    const auto run = [&](int chunks, double matched, double speed)
    {
        static double x = 0;
        std::string said;
        for (int i = 0; i < chunks; i++, t += 100'000'000)
        {
            Step step;
            step.state = State::Following, step.placed = true, step.hold = 0.3, step.matched = matched;
            step.times = { t }, step.poses = { Eigen::Isometry3d(Eigen::Translation3d(x += speed * 0.1, 0, 0)) };
            for (const Event& e : checks.add(quiet(t, n++), step, map, 0))
                said += e.kind + ":" + e.phase + " ";
        }
        return said;
    };
    CHECK(run(600, 0.05, 0) == "");
    CHECK(run(30, 0.9, 0.7) == "");
    CHECK(run(20, 0.1, 0.7) == "weak:begin " && checks.poor());
}

//! A way that tilts against gravity is told, walking is not.
void tilting()
{
    const Settings s;
    Odometry map(s);
    Checks checks(s);
    int64_t t = 1'000'000'000;
    uint32_t n = 0;
    // walks 4 s and stands 4 s in turn, with steps of 0.4 g and a scanner that sways and looks to all sides
    const auto run = [&](int chunks, double tilted, State state = State::Following)
    {
        std::string said;
        for (int i = 0; i < chunks; i++, n++)
        {
            Chunk c = quiet(t, n);
            Step step;
            step.state = state, step.placed = state != State::Lost, step.hold = 0.3, step.matched = 1;
            for (size_t k = 0; k < c.motion.size(); k++, t += 5'000'000)
            {
                const double now = t * 1e-9, within = std::fmod(now, 8);
                const double speed_up = within < 0.7 ? 0.2 : within >= 4 && within < 4.7 ? -0.2 : 0; // g; to 1.4 m/s and back
                const double step_up = within < 4 ? 0.4 * std::sin(2 * M_PI * 1.8 * now) : 0;
                const Eigen::Vector3d force(speed_up, 0.5 * step_up, 1 + step_up);
                const Eigen::Matrix3d r = (Eigen::AngleAxisd(now / 3, Eigen::Vector3d::UnitZ()) * Eigen::AngleAxisd(0.6 * std::sin(now), Eigen::Vector3d::UnitX())).toRotationMatrix();
                const Eigen::Vector3d felt = r.transpose() * force;
                for (int a = 0; a < 3; a++)
                    c.motion[k].force[a] = static_cast<float>(felt[a]);
                Eigen::Isometry3d pose = Eigen::Isometry3d::Identity();
                pose.linear() = Eigen::AngleAxisd(tilted * M_PI / 180, Eigen::Vector3d::UnitY()).toRotationMatrix() * r;
                step.times.push_back(t), step.poses.push_back(pose);
            }
            if (!step.placed)
                step.times.clear(), step.poses.clear();
            for (const Event& e : checks.add(c, step, map, 0))
                if (e.kind == "tilt")
                    said += e.phase + " ";
        }
        return said;
    };
    CHECK(run(600, 0) == "");
    CHECK(checks.values().at("tilt") >= 0);
    CHECK(run(110, 6) == "begin ");
    CHECK(checks.values().at("tilt") > 4 && checks.values().at("tilt") < 8);
    CHECK(run(110, 0) == "end ");
    CHECK(run(110, 6) == "begin ");
    CHECK(run(1, 6, State::Lost) == ""); // a new part is level again, and what was before says nothing about it
    CHECK(run(60, 0) == "end ");
    CHECK(run(200, 0) == "");
}

//! Also with a fixed preset the cells change where a large room begins. The map must survive that.
void larger_cells()
{
    const Settings s(R"({"quality":"balanced","presets":{"balanced":{"wide_from":2500,"wide_points":2500}},"calculation":{"wide_load":0}})");
    Cave cave(0.1f);
    std::atomic<float> progress{ 0 };
    cave.prepare(25, 4, progress, std::atomic<bool>{ false });
    Odometry map(s);
    double least = 1;
    int changes = 0;
    bool wide = false;
    for (int i = 0; i < 250; i++)
    {
        Chunk c = cave.chunk(i);
        if (i < 200) // few points at first
            for (size_t k = 0; k < c.points.size(); k++)
                if (k * 1800 / c.points.size() != (k + 1) * 1800 / c.points.size())
                    c.points[k * 1800 / c.points.size()] = c.points[k];
        if (i < 200)
            c.points.resize(std::min<size_t>(c.points.size(), 1800));
        const Step step = map.add(c);
        changes += step.wide != wide;
        wide = step.wide;
        if (i >= 200)
            least = std::min(least, step.placed ? step.matched : 0);
    }
    CHECK(wide && changes == 1);
    CHECK(least > 0.8);
}

//! At rest or not: a warming gyroscope is at rest, a hand that carries is not, and neither is a scanner that glides or turns evenly.
void resting()
{
    const Settings s;
    Rest rest(s);
    int64_t t = 1'000'000'000;
    double now = 0, at = 0, turned = 0;
    const auto run = [&](int chunks, double shake, double speed, double turn = 0, double error = 0, State state = State::Following)
    {
        double seconds = 0;
        for (int i = 0; i < chunks; i++, now += 0.1)
        {
            Chunk c = quiet(t, 0);
            Step step;
            step.state = state, step.placed = state != State::Lost;
            for (Motion& m : c.motion)
            {
                m.force[0] = static_cast<float>(shake * std::sin(t * 1e-9 * 12));
                m.gyro[1] = static_cast<float>((error + turn) * M_PI / 180);
                t += 5'000'000;
            }
            turned += turn * M_PI / 180 * 0.1;
            Eigen::Isometry3d pose = Eigen::Isometry3d::Identity();
            pose.linear() = Eigen::AngleAxisd(turned, Eigen::Vector3d::UnitY()).toRotationMatrix();
            pose.translation().x() = at += speed * 0.1;
            step.poses = { pose };
            seconds = rest.add(c, step, now + 0.1);
        }
        return seconds;
    };
    CHECK(run(5, 0, 0) == 0); // too early to say
    CHECK(std::abs(run(45, 0, 0) - 5) < 0.15);
    CHECK(run(20, 0.2, 0.7) == 0);
    const double again = run(20, 0, 0);
    CHECK(again > 0.8 && again < 2.1); // counted anew
    CHECK(run(30, 0, 0.1) == 0); // glides without any shaking
    run(20, 0, 0);
    CHECK(run(30, 0, 0, 10) == 0); // turns evenly
    CHECK(run(40, 0, 0, 0, 12) > 2); // only the gyroscope's error
    CHECK(run(1, 0, 0, 0, 0, State::Lost) == 0);
    now += 5; // nothing is known about the time between
    CHECK(run(5, 0, 0) == 0);
}

void two_methods()
{
    Methods m{ Settings() };
    const auto pose = [](double x, double yaw)
    {
        Eigen::Isometry3d p = Eigen::Isometry3d::Identity();
        p.linear() = Eigen::AngleAxisd(yaw, Eigen::Vector3d::UnitZ()).toRotationMatrix();
        p.translation() = Eigen::AngleAxisd(yaw, Eigen::Vector3d::UnitZ()) * Eigen::Vector3d(x, 0, 0) + Eigen::Vector3d(yaw * 5, 0, 0);
        return p;
    };
    double allowed = 0;
    CHECK(m.apart(allowed) < 0);
    for (int i = 0; i < 400; i++)
    {
        m.ours(i * 100'000'000ll, pose(i * 0.07, 0));
        if (i % 3 == 0)
            m.theirs(i * 100'000'000ll + 7, pose(i * 0.07 * (i < 200 ? 1 : 1.2), 2)); // another map, turned and moved
        if (i == 199)
            CHECK(m.apart(allowed) >= 0 && m.apart(allowed) < 0.02);
    }
    CHECK(m.apart(allowed) > 1.5 && allowed < 1);
    m.broken();
    CHECK(m.apart(allowed) < 0);
}

void scanner_messages()
{
    Live live{ Settings() };
    Chunk c = quiet(1'000'000'000, 10);
    auto m = write_chunk(c);
    live.add(m.data(), m.size(), 0);
    live.add(m.data(), m.size(), 0); // twice
    CHECK(nlohmann::json::parse(live.numbers())["chunks"] == 1);
    CHECK(nlohmann::json::parse(live.numbers())["placed"] == 0);
    CHECK(nlohmann::json::parse(live.numbers())["rest_s"] == 0);
    const uint32_t gone[] = { 0x31474C4D, 12, 0, 11, 40 }; // "MLG1"
    live.add(reinterpret_cast<const uint8_t*>(gone), sizeof gone, 0);
    c = quiet(4'100'000'000, 41);
    m = write_chunk(c);
    live.add(m.data(), m.size(), 0);
    const auto events = nlohmann::json::parse(live.take_events());
    CHECK(events.size() == 1 && events[0]["kind"] == "gap" && events[0]["value"] > 2.9 && events[0]["vibrate"] == true);
    CHECK(live.take_events() == "[]");
    const auto out = live.take_messages();
    CHECK(out.size() == 8 + 2 * 56 && !std::memcmp(out.data(), "MPX1", 4) && !std::memcmp(out.data() + 8, "MPP1", 4));
    CHECK(error([&] { live.add(m.data(), 20, 0); }) != "");
}

//! A gyroscope that shows 12 degrees per second at rest, less and less while it warms up: found with real recordings.
void gyro_error()
{
    Cave cave(0.1f, true);
    std::atomic<float> progress{ 0 };
    cave.prepare(30, 4, progress, std::atomic<bool>{ false });
    const Settings s(R"({"quality":"balanced"})");
    for (const int waiting : { 0, 600 }) // chunks at rest before walking
    {
        Odometry map(s);
        double off = 0, tilted = 0;
        for (int i = 0; i < waiting + 300; i++)
        {
            const int same = i < waiting ? i % 25 : i - waiting;
            Chunk c = cave.chunk(same);
            for (Motion& m : c.motion)
            {
                m.t += (i - same) * 100'000'000ll;
                m.gyro[1] += (12 - 0.005 * i) * M_PI / 180; // 3 degrees per second less after a minute
            }
            const Step step = map.add(c);
            if (!step.placed || i < waiting + 5)
                continue;
            const Eigen::Isometry3d truth = cave.truth(cave.chunk(same).motion.back().t * 1e-9 - 1000), start = cave.truth(0);
            off = std::max(off, std::abs(step.poses.back().translation().norm() - (truth.translation() - start.translation()).norm()));
            const Eigen::Vector3d up = step.poses.back().linear().row(2), up_truth = truth.linear().row(2);
            tilted = std::max(tilted, std::acos(std::min(1.0, up.dot(up_truth))) * 180 / M_PI);
        }
        CHECK(off < 0.25);
        CHECK(tilted < 1.5);
        if (std::getenv("SHOW"))
            std::printf("gyro error, %d s at rest: off by at most %.2f m, tilted by at most %.2f degrees\n", waiting / 10, off, tilted);
    }
}

//! An even, slow turn is not the error of the gyroscope, and an error that is wrong all the same is mended at the next rest.
void even_turns()
{
    Cave cave(0.1f);
    const Settings s(R"({"quality":"balanced","calculation":{"time_limit_s":10}})");
    struct Turn
    {
        double from, rising, most, until; // s, s, degrees per second, s
    };
    for (const Turn& turn : { Turn{ 6, 0.5, 2.5, 20 }, { 6, 12, 15, 24 }, { 0, 0, 5, 8 } })
    {
        Odometry map(s);
        double angle = 0, wrong = 0, last = 0;
        for (int i = 0; i < (turn.until + 7) * 10; i++)
        {
            Chunk c = cave.chunk(i % 30); // at rest
            const double t = i * 0.1 + 0.05, rate = t < turn.from || t > turn.until ? 0 : turn.rising ? std::min(1.0, (t - turn.from) / turn.rising) * turn.most : turn.most;
            angle += rate * M_PI / 180 * 0.1;
            const Eigen::Matrix3f back = Eigen::AngleAxisf(static_cast<float>(-angle), Eigen::Vector3f::UnitZ()).toRotationMatrix();
            for (Motion& m : c.motion)
            {
                m.t += (i - i % 30) * 100'000'000ll;
                m.gyro[2] += static_cast<float>(rate * M_PI / 180);
                Eigen::Map<Eigen::Vector3f> force(m.force.data());
                force = back * force;
            }
            for (Point& p : c.points)
            {
                const Eigen::Vector3f at = back * Eigen::Vector3f(p.x, p.y, p.z);
                p.x = at.x(), p.y = at.y(), p.z = at.z();
            }
            const Step step = map.add(c);
            last = step.turn;
            if (turn.from > 0 && t > turn.from)
                wrong = std::max(wrong, std::abs(step.turn - rate));
        }
        CHECK(wrong < 1);
        CHECK(last < 0.6);
        if (std::getenv("SHOW"))
            std::printf("even turn up to %.1f degrees per second: told wrong by at most %.2f, at rest again %.2f\n", turn.most, wrong, last);
    }
}

//! Nobody knows how the scanner was turned during a pause. The map that begins after it must be level all the same, while walking.
void levelling()
{
    Cave cave(0.1f);
    std::atomic<float> progress{ 0 };
    cave.prepare(50, 4, progress, std::atomic<bool>{ false });
    const Settings s(R"({"quality":"balanced"})");
    for (const auto& [pause, again] : { std::pair{ 10, 0 }, { 50, 0 }, { 120, 0 }, { 50, 20 } }) // chunks; the second one soon after
    {
        Odometry map(s);
        double tilted = 0;
        int placed = 0;
        for (int i = 0; i < 500; i++)
        {
            if ((i >= 300 && i < 300 + pause) || (i >= 310 + pause && i < 310 + pause + again))
                continue;
            const Step step = map.add(cave.chunk(i));
            if (!step.placed || i < 300)
                continue;
            placed++;
            const Eigen::Vector3d up = step.poses.back().linear().row(2), up_truth = cave.truth(cave.chunk(i).motion.back().t * 1e-9 - 1000).linear().row(2);
            tilted = std::max(tilted, std::acos(std::min(1.0, up.dot(up_truth))) * 180 / M_PI);
        }
        CHECK(placed > 50);
        CHECK(tilted < 2);
        if (std::getenv("SHOW"))
            std::printf("pause of %d s, another of %d s: tilted by at most %.2f degrees afterwards\n", pause / 10, again / 10, tilted);
    }
}

void other_grid()
{
    const Settings s;
    Cave cave(0.2);
    std::atomic<float> progress{ 0 };
    cave.prepare(25, 4, progress, std::atomic<bool>{ false });
    Odometry map(s);
    map.use(s.preset("fast"));
    size_t before = 0;
    for (int i = 0; i < 250; i++)
        before = map.add(cave.chunk(i)).map_cells;
    map.use(s.preset("precise"));
    const Step step = map.add(cave.chunk(250));
    CHECK(step.placed && step.matched > 0.9);
    CHECK(step.map_cells > before); // the cells are smaller, and the older walls are still there
}
//! The way through the cave as it would be calculated with an error that grows. @param turn degrees in 100 m  @param up m in 100 m
//! @param first chunk; the map begins there, turned by `about` degrees
std::vector<PlacePtr> walk(const Cave& cave, const Settings& s, int chunks, double turn, double up, std::vector<Eigen::Vector3d>* truth = nullptr, int first = 0, double about = 0)
{
    PlaceMaker maker(s);
    std::vector<PlacePtr> out;
    Eigen::Vector3d last = cave.truth(first * 0.1).translation(), at = first ? Eigen::Vector3d(0, 0, 0) : last;
    double way = 0;
    for (int i = first; i < first + chunks; i++)
    {
        const Chunk c = cave.chunk(i);
        Step step;
        step.state = State::Following, step.placed = true;
        Eigen::Isometry3d pose = cave.truth(c.motion.back().t * 1e-9 - 1000);
        const Eigen::Vector3d d = pose.translation() - last;
        last = pose.translation();
        const Eigen::Matrix3d r = Eigen::AngleAxisd((about + turn * way / 100) * M_PI / 180, Eigen::Vector3d::UnitZ()).toRotationMatrix();
        way += d.norm();
        at += r * d + Eigen::Vector3d(0, 0, up * d.norm() / 100);
        pose.linear() = r * pose.linear();
        pose.translation() = at;
        step.poses = { pose };
        for (const Point& p : c.points)
            step.seen.push_back((pose * Eigen::Vector3d(p.x, p.y, p.z)).cast<float>());
        if (const PlacePtr p = maker.add(step, 0, (i - first) * 0.1))
            out.push_back(p);
        if (truth && way > 0 && out.size() == truth->size()) // the next one begins here
            truth->push_back(last);
    }
    return out;
}

//! Coming round to the start again: found, measured, and taken out of the way. A passage without any return is never taken for one.
void coming_back()
{
    std::atomic<float> progress{ 0 };
    const std::atomic<bool> stop{ false };
    const Settings s(R"({"loops":{"beside":false}})");
    Cave ring(0.1);
    ring.prepare(Cave::BEGIN + Cave::LAP, 4, progress, stop);
    for (const auto& [turn, up] : { std::pair{ 0.0, 0.0 }, { 4.0, 1.0 }, { -8.0, -2.0 } })
    {
        std::vector<Eigen::Vector3d> truth;
        const auto places = walk(ring, s, 1150, turn, up, &truth);
        Loops loops(s);
        int told = 0;
        for (const PlacePtr& p : places)
        {
            loops.add(p, p->now);
            told += loops.closed().has_value();
        }
        const auto off = [&]
        {
            double most = 0;
            for (size_t k = 0; k < places.size(); k++)
                most = std::max(most, (loops.straight().at(places[k]->now) * places[k]->pose.translation() - truth[k]).norm());
            return most;
        };
        const double before = off(), gap = loops.gap();
        CHECK(told >= 1);
        CHECK(turn == 0 ? gap == 0 : gap > 0.3);
        const double now = places.back()->now;
        const Eigen::Vector3d mark = places.back()->pose.translation() + Eigen::Vector3d(1, 0, 0), first = places[0]->pose.translation();
        CHECK(loops.straighten());
        const double after = off();
        CHECK(turn == 0 ? after < 0.06 : after < 0.35 * before);
        CHECK(loops.gap() == 0);
        // marks go along, wherever they were placed
        CHECK((loops.moved(now - 1, mark) - truth[places.size() - 1]).norm() < 1.1 + after);
        CHECK((loops.moved(0, first) - first).norm() < 0.02);
        const Eigen::Vector3d late = loops.moved(now + 5, mark); // placed after it was straightened
        loops.add(nullptr, now + 10);
        CHECK((late - mark).norm() < 1e-9);
        CHECK(loops.undo() && !loops.undo());
        CHECK(std::abs(off() - before) < 1e-9 && loops.straight().nothing());
        CHECK((loops.moved(now - 1, mark) - mark).norm() < 1e-9);
        CHECK(turn == 0 || (loops.moved(now + 5, mark) - mark).norm() > 0.1); // back again, too
        if (std::getenv("SHOW"))
            std::printf("coming back: %zu places, %zu loops, gap %.2f m, off by at most %.2f m, straightened %.2f m, search %.1f s\n", places.size(), loops.loops().size(), gap, before, after,
                        loops.searched_s());
        if (turn != 4)
            continue;
        // asked for at the start
        Loops asked(Settings(R"({"loops":{"beside":false,"way_least_m":1000}})")); // does not look by itself
        for (const PlacePtr& p : places)
            if (p->now < Cave::BEGIN + Cave::LAP + 2)
                asked.add(p, p->now);
        CHECK(asked.loops().empty());
        asked.check(true);
        CHECK(asked.checking());
        for (const PlacePtr& p : places)
            if (p->now >= Cave::BEGIN + Cave::LAP + 2)
                asked.add(p, p->now);
        CHECK(!asked.checking() && !asked.loops().empty() && asked.closed().value_or(0) > 0.3);
        // kept and read again
        const auto kept = write_places(places);
        const auto back = read_places(kept.data(), kept.size());
        CHECK(back.size() == places.size() && back[5]->walls.size() == places[5]->walls.size() && (back[5]->walls[7].at() - places[5]->walls[7].at()).norm() < 1e-6f);
        CHECK(error([&] { read_places(kept.data(), kept.size() - 1); }) != "" && error([&] { read_places(kept.data(), 3); }) != "");
        auto other = kept;
        other[3]++;
        CHECK(error([&] { read_places(other.data(), other.size()); }) == "this map is of another version");
        for (const double far : { 2e6, -1e30, std::nan("") })
            for (const int at : { 1, 2, 4 }) // metres walked, x, z
            {
                other = kept;
                std::memcpy(other.data() + 8 + 8 * at, &far, 8);
                CHECK((at == 1 && far == 2e6) || error([&] { read_places(other.data(), other.size()); }) == "damaged map");
            }
        // straightened again and again: only the last few can be undone, then it is as calculated
        for (int k = 0; k < 9; k++)
            CHECK(loops.straighten());
        CHECK(loops.versions() == 6);
        const Eigen::Vector3d here = loops.moved(now + 11, mark);
        int undone = 0;
        while (loops.undo())
            undone++;
        CHECK(undone == 5 && loops.straight().nothing());
        CHECK((loops.moved(now - 1, mark) - mark).norm() < 1e-9 && (here - mark).norm() < 1e-9);
    }
    Cave open(0.1, true);
    open.prepare(80, 4, progress, stop);
    Loops none(Settings(R"({"loops":{"beside":false,"drift_m":10,"drift_share":0.5,"way_least_m":32}})")); // wants to find something everywhere; nothing is seen from 32 m away
    const auto places = walk(open, s, 800, 0, 0);
    for (const PlacePtr& p : places)
    {
        none.check(false); // twice as far
        none.add(p, p->now);
    }
    CHECK(places.size() > 20 && none.searched_s() > 0);
    CHECK(none.loops().empty());
    none.check(true);
    none.add(nullptr, 81);
    CHECK(none.loops().empty() && none.said().size() > 10);
}

//! The same places in a map that has another opinion of what is up.
std::vector<PlacePtr> tilted(const std::vector<PlacePtr>& places, double degrees, const Eigen::Vector3d& by = Eigen::Vector3d::Zero())
{
    const Eigen::Matrix3d r = Eigen::AngleAxisd(degrees * M_PI / 180, Eigen::Vector3d(0.6, -0.8, 0)).toRotationMatrix();
    std::vector<PlacePtr> out;
    for (const PlacePtr& p : places)
    {
        auto q = std::make_shared<Place>(*p);
        q->pose.linear() = r * p->pose.linear();
        q->pose.translation() = r * p->pose.translation() + by;
        for (Wall& w : q->walls)
            w = Wall(r.cast<float>() * w.at(), r.cast<float>() * w.normal());
        out.push_back(q);
    }
    return out;
}

//! A new way that begins somewhere in an earlier map goes on in that map. In another cave it does not, and a mistake is taken back.
void earlier_map()
{
    std::atomic<float> progress{ 0 };
    const std::atomic<bool> stop{ false };
    const Settings s(R"({"loops":{"beside":false}})");
    Cave ring(0.1), open(0.1, true);
    ring.prepare(Cave::BEGIN + Cave::LAP, 4, progress, stop);
    open.prepare(70, 4, progress, stop);
    const auto old = walk(ring, s, 1000, 0, 0);
    std::vector<Eigen::Vector3d> truth;
    const auto again = walk(ring, s, 350, 0, 0, &truth, 400, 140);
    const auto elsewhere = walk(open, s, 700, 0, 0);
    Loops found(s);
    found.earlier(old);
    CHECK(found.earlier() == Loops::Earlier::Looking);
    int remade = 0;
    double after = 0;
    for (const PlacePtr& p : again)
    {
        found.add(p, p->now);
        if (found.remade())
            remade++, after = p->walked;
    }
    const auto off = [&](size_t k) { return (found.straight().at(again[k]->now) * again[k]->pose.translation() - truth[k]).norm(); };
    CHECK(remade == 1 && found.earlier() == Loops::Earlier::Found && after < 8);
    CHECK(off(0) < 0.1 && off(again.size() - 1) < 0.1);
    CHECK((found.straight().at(-1010) * old[3]->pose.translation() - old[3]->pose.translation()).norm() < 0.01);
    CHECK(!found.undo()); // there is no map without it
    if (std::getenv("SHOW"))
        std::printf("earlier map: recognised after %.1f m, off by %.2f m at the start, %.2f m at the end, search %.1f s\n", after, off(0), off(again.size() - 1), found.searched_s());

    Loops other(s);
    other.earlier(old);
    for (const PlacePtr& p : elsewhere)
        other.add(p, p->now);
    CHECK(!other.remade() && other.earlier() == Loops::Earlier::Not && other.straight().nothing());

    // each map finds out by itself what is up, so the two may differ
    for (const double tilt : { 1.5, 4.0 })
    {
        const auto leaning = tilted(again, tilt);
        Loops also(s);
        also.earlier(old);
        for (const PlacePtr& p : leaning)
            also.add(p, p->now);
        CHECK(also.earlier() == Loops::Earlier::Found);
        double most = 0;
        for (size_t j = 0; j < leaning.size(); j++)
            most = std::max(most, (also.straight().at(leaning[j]->now) * leaning[j]->pose.translation() - truth[j]).norm());
        CHECK(most < 0.1);
        Loops never(s);
        never.earlier(old);
        for (const PlacePtr& p : tilted(elsewhere, tilt))
            never.add(p, p->now);
        CHECK(never.earlier() == Loops::Earlier::Not);
        if (std::getenv("SHOW"))
            std::printf("earlier map, tilted by %.1f degrees: off by at most %.2f m\n", tilt, most);
    }

    // recognised, and then it goes on quite differently
    Loops mistaken(s);
    mistaken.earlier(old);
    size_t k = 0;
    for (; k < again.size() && !mistaken.remade(); k++)
        mistaken.add(again[k], again[k]->now);
    CHECK(mistaken.earlier() == Loops::Earlier::Found);
    for (size_t j = 10; j < 25; j++) // other walls along the same way
    {
        auto p = std::make_shared<Place>(*again[k + j - 10]);
        p->walls = elsewhere[j]->walls;
        mistaken.add(p, p->now);
    }
    CHECK(mistaken.earlier() == Loops::Earlier::Not && mistaken.remade() && mistaken.straight().nothing());

    // recognised, and then the way slips to the side: what speaks against the earlier map is no loop with it
    const auto aside = tilted(again, 0, { 2, 1, 0 });
    for (size_t later = 0; later < 6; later++)
    {
        Loops slipped(s);
        slipped.earlier(old);
        for (k = 0; k < again.size() && !slipped.remade(); k++)
            slipped.add(again[k], again[k]->now);
        for (const size_t end = k + later; k < end; k++)
            slipped.add(again[k], again[k]->now);
        for (; k < aside.size() && slipped.earlier() == Loops::Earlier::Found; k++)
            slipped.closed(), slipped.add(aside[k], aside[k]->now);
        CHECK(slipped.earlier() == Loops::Earlier::Not && slipped.remade());
        CHECK(!slipped.closed() && slipped.loops().empty() && slipped.gap() == 0 && !slipped.straighten());
        CHECK(slipped.said().find("The earlier map does not fit after all") == 0);
    }
}

//! What the views make of the messages, as tiles.ts and MapTiles.kt of the app do: they thin by themselves what they have.
struct View
{
    std::vector<Eigen::Vector3i> points;
    size_t of_old = 0, far = 0, most = 0;
    int step = 0;

    void read(std::vector<uint8_t>& messages)
    {
        for (size_t at = 0; at + 8 <= messages.size();)
        {
            const uint8_t* m = messages.data() + at;
            const std::string kind(m, m + 4);
            uint32_t size;
            std::memcpy(&size, m + 4, 4);
            CHECK(size <= 4'000'000 && at + 8 + size <= messages.size());
            if (kind == "MPX1")
                *this = {};
            else if (kind == "MPS1")
            {
                std::memcpy(&step, m + 8, 4);
                std::erase_if(points, [&](const Eigen::Vector3i& p) { return rank(p) >= 256 >> step; });
            }
            else if (kind == "MPM1" || kind == "MPM2")
            {
                const uint32_t head = kind == "MPM1" ? 0 : 12;
                Eigen::Vector3i place = Eigen::Vector3i::Zero();
                std::memcpy(place.data(), m + 8, head);
                CHECK((size - head) % 8 == 0);
                far += head ? (size - head) / 8 : 0;
                for (uint32_t i = head; i < size; i += 8)
                {
                    int16_t v[4];
                    std::memcpy(v, m + 8 + i, 8);
                    of_old += v[3] >> 8 == Shown::EARLIER;
                    points.push_back(place + Eigen::Vector3i(v[0], v[1], v[2]));
                    CHECK(rank(points.back()) < 256 >> step);
                }
            }
            at += 8 + size;
        }
        most = std::max(most, points.size());
        messages.clear();
    }
};

//! The numbers of gateway/tests/test_track.py, tiles.test.ts and MapTilesTest.kt
void ranks()
{
    const std::pair<Eigen::Vector3i, int> known[] = { { { 0, 0, 0 }, 0 }, { { 8, 0, 0 }, 228 }, { { 7, 7, 7 }, 0 }, { { -1, -1, -1 }, 50 }, { { 100, -250, 30 }, 21 },
                                                      { { 31999, -32000, 5 }, 17 }, { { 123456, -98765, 4321 }, 29 } };
    for (const auto& [at, r] : known)
        CHECK(rank(at) == r);
}

//! An invented passage, 1200 m long and 10 x 6 m wide, through the origin: more points than the views keep, and further away than 16 bits reach.
void large_map()
{
    constexpr int HALF = 600, PLACE = 5; // m
    const Settings settings;
    const size_t limit = static_cast<size_t>(settings.number("shown", "points_most"));
    CHECK(limit == 4'000'000);
    std::vector<uint8_t> out;
    Shown shown(settings, out, true);
    View view;
    const auto straight = [](size_t) { return Eigen::Isometry3d::Identity(); };
    // bent like a way that drifts: after straightening every place is elsewhere
    const auto bent = [](size_t place) -> Eigen::Isometry3d
    { return Eigen::Translation3d(0, 0.013 * place, 0.007 * place) * Eigen::AngleAxisd(0.0003 * place, Eigen::Vector3d::UnitZ()); };
    size_t all = 0;
    const auto walk = [&](int from, int to, const Shown::Moves& move)
    {
        for (int m = from; m < to; m += PLACE)
        {
            std::vector<Eigen::Vector3f> seen;
            for (float x = m * 100 + 4; x < (m + PLACE) * 100; x += 8)
                for (float a = 0; a < 3200; a += 8) // round the passage
                    seen.push_back(Eigen::Vector3f(x, a < 1000 ? a : a < 1600 ? 1000 : a < 2600 ? 2600 - a : 0, a < 1000 ? 0 : a < 1600 ? a - 1000 : a < 2600 ? 600 : 3200 - a) / 100);
            all += seen.size();
            const size_t place = (m + HALF) / PLACE;
            shown.add(seen, move(place), place);
            shown.add(seen, move(place), place); // seen again
            view.read(out);
            CHECK(view.points.size() == shown.count() && shown.count() <= limit);
        }
    };
    //! how even: the fewest and the most points in 100 m
    const auto even = [&]
    {
        std::vector<size_t> n(2 * HALF / 100);
        for (const Eigen::Vector3i& p : view.points)
            if (p.x() >= -HALF * 100 && p.x() < HALF * 100)
                n[(p.x() + HALF * 100) / 10000]++;
        const auto [least, most] = std::minmax_element(n.begin(), n.end());
        return static_cast<double>(*least) / *most;
    };
    walk(-HALF, HALF, straight);
    if (std::getenv("SHOW"))
        std::printf("large map: %zu points, step %d, %zu in the view, %zu far away, even %.2f\n", all, view.step, view.points.size(), view.far, even());
    CHECK(all > limit && view.step == 1 && view.most > limit * 9 / 10);
    CHECK(view.points.size() > all * 45 / 100 && view.points.size() < all * 55 / 100);
    CHECK(view.far > 1'000'000);
    CHECK(even() > 0.95);

    // straightened: as many points in their new places, not thinned a second time
    const size_t before = view.points.size();
    const auto again = [&](const Shown::Moves& move, bool earlier)
    {
        out = { 'M', 'P', 'X', '1', 0, 0, 0, 0 };
        shown.again(move, earlier);
        view.read(out);
        CHECK(view.points.size() == shown.count());
    };
    again(bent, false);
    const size_t after = view.points.size();
    CHECK(after > before * 99 / 100 && after < before * 101 / 100 && view.step == 0 && even() > 0.9);
    const Eigen::Vector3i last = view.points.back();
    again(straight, false); // undone: every point where it was seen
    CHECK(view.points.size() == after && view.points.back() != last);
    CHECK(std::all_of(view.points.begin(), view.points.end(), [](const auto& p) { return p.x() % 4 == 0 && p.y() % 8 == 0 && p.z() % 8 == 0; }));

    // what is new now is as dense as the rest, and what was given up does not come back
    const size_t sofar = all;
    walk(HALF - 50, HALF, straight);
    CHECK(view.points.size() == after);
    walk(HALF, HALF + 100, straight);
    const double share = static_cast<double>(view.points.size() - after) / (all - sofar - (all - sofar) / 3);
    CHECK(share > 0.45 && share < 0.55);

    // an earlier map counts, too
    std::vector<Eigen::Vector3i> old;
    for (int x = 0; x < 3000; x++)
        for (int y = 0; y < 1000; y++)
            old.emplace_back(8 * x - 70000, 8 * y - 90000, -5000);
    shown.earlier(old);
    again(straight, true);
    if (std::getenv("SHOW"))
        std::printf("with an earlier map: step %d, %zu points, %zu of %zu old ones\n", view.step, view.points.size(), view.of_old, old.size());
    CHECK(view.step == 1 && view.points.size() <= limit && view.of_old > old.size() * 45 / 100 && view.of_old < old.size() * 55 / 100);
}

//! The same through everything: told once, the whole map comes again, and marks go with it.
void straightened_map()
{
    Cave cave(0.2, false, { Fault::Shift, 90, 1.2 });
    std::atomic<float> progress{ 0 };
    cave.prepare(125, 4, progress, std::atomic<bool>{ false });
    Live live(Settings(R"({"quality":"fast","loops":{"beside":false},"calculation":{"time_limit_s":10,"wide_load":0}})"));
    std::string said;
    size_t points = 0;
    int64_t t = 0;
    const auto count = [](const std::vector<uint8_t>& m, size_t& poses, Eigen::Vector3f& last)
    {
        size_t n = 0;
        poses = 0;
        for (size_t i = 0; i + 8 <= m.size();)
        {
            uint32_t size;
            std::memcpy(&size, m.data() + i + 4, 4);
            if (!std::memcmp(m.data() + i, "MPM1", 4))
                n += size / 8;
            else if (!std::memcmp(m.data() + i, "MPP1", 4))
                poses++, std::memcpy(last.data(), m.data() + i + 24, 12);
            i += 8 + size;
        }
        return n;
    };
    size_t poses;
    Eigen::Vector3f end, now;
    for (int i = 0; i < 1250; i++)
    {
        const Chunk c = cave.chunk(i);
        t = c.motion.back().t;
        live.add(c, 0);
        points += count(live.take_messages(), poses, end);
        for (const auto& e : nlohmann::json::parse(live.take_events()))
            if (e["kind"] == "loop" || e["kind"] == "lost")
                said += e["kind"].get<std::string>() + ":" + e["phase"].get<std::string>() + " ";
    }
    CHECK(said == "loop:begin loop:end " || said == "loop:begin ");
    const double gap = nlohmann::json::parse(live.numbers())["loop"]["gap_m"];
    if (std::getenv("SHOW"))
        std::printf("straightened map: %zu points, gap %.2f m\n", points, gap);
    CHECK(gap > 0.8 && gap < 1.4);
    live.loop(Live::Loop::Straighten);
    auto m = live.take_messages();
    CHECK(m.size() > 8 && !std::memcmp(m.data(), "MPX1", 4));
    CHECK(count(m, poses, now) == points && poses > 100);
    CHECK(std::abs((now - end).norm() - gap) < 0.15);
    const nlohmann::json marks = { { t, end.x(), end.y(), end.z() }, { t - 122'000'000'000, 0, 0, 0 } };
    const auto moved = nlohmann::json::parse(live.moved(marks.dump()));
    CHECK((Eigen::Vector3f(moved[0][0], moved[0][1], moved[0][2]) - now).norm() < 0.05f && std::abs(moved[1][2].get<double>()) < 0.05);
    live.loop(Live::Loop::Undo);
    m = live.take_messages();
    CHECK(count(m, poses, now) == points && (now - end).norm() < 1e-4f);
    CHECK(nlohmann::json::parse(live.numbers())["loop"]["gap_m"] == gap);
    // straightened, and then marked before the next point of the way, which comes only after 20 cm: the place is already the new one
    live.add(cave.chunk(1250), 0); // here is the last point of the way
    live.add(cave.chunk(1251), 0);
    live.loop(Live::Loop::Straighten);
    live.take_messages();
    for (int i = 1252; i < 1255; i++)
    {
        const Chunk c = cave.chunk(i);
        t = c.motion.back().t;
        live.add(c, 0);
        count(live.take_messages(), poses, now);
        const auto same = nlohmann::json::parse(live.moved(nlohmann::json{ { t, now.x(), now.y(), now.z() } }.dump()));
        CHECK((Eigen::Vector3f(same[0][0], same[0][1], same[0][2]) - now).norm() < 0.05f);
    }
    live.loop(Live::Loop::Undo);
    live.take_messages();

    // the next recording begins at the same place
    const std::vector<uint8_t> kept = live.kept();
    CHECK(kept.size() > 10'000);
    Live next(Settings(R"({"quality":"fast","loops":{"beside":false},"calculation":{"time_limit_s":10,"wide_load":0},"shown":{"points_most":30000}})"));
    CHECK(error([&] { next.earlier(kept.data(), kept.size() / 2); }) == "damaged map");
    next.earlier(kept.data(), kept.size());
    CHECK(nlohmann::json::parse(next.numbers())["loop"]["earlier"] == "looking");
    View view;
    std::string standing;
    for (int i = 0; i < 260; i++)
    {
        next.add(cave.chunk(i), 0);
        if (nlohmann::json::parse(next.numbers())["walked_m"] == 0)
            standing = nlohmann::json::parse(next.numbers())["loop"]["said"];
        auto now = next.take_messages();
        view.read(now);
        CHECK(view.points.size() == next.shown().count() && view.points.size() <= 30'000);
    }
    const auto events = nlohmann::json::parse(next.take_events());
    CHECK(nlohmann::json::parse(next.numbers())["loop"]["earlier"] == "found");
    CHECK(events.size() >= 1 && events[0]["kind"] == "loop" && events[0]["text"].get<std::string>().find("Recognised") == 0);
    CHECK(view.step > 0 && view.of_old > 3000);
    CHECK(standing.find("Not recognised here yet") == 0 || standing.find("This looks right") == 0 || standing.find("Comparing") == 0);
    if (std::getenv("SHOW"))
        std::printf("before walking: %s; at the end step %d, %zu points, %zu sent of the earlier map\n", standing.c_str(), view.step, view.points.size(), view.of_old);
}
} // namespace

//! A large room is noticed, a passage is not taken for one, and in both the way stays right. Without "wide_load", so that it does not depend
//! on what else this machine does.
void large_room()
{
    for (const bool chamber : { true, false })
    {
        Cave cave(0.2, false, {}, chamber);
        std::atomic<float> progress{ 0 };
        const std::atomic<bool> stop{ false };
        cave.prepare(14, 4, progress, stop);
        Live live(Settings(R"({ "quality": "fast", "calculation": { "time_limit_s": 10, "wide_load": 0 } })"));
        int wide = 0, placed = 0, lost = 0;
        double off = 0;
        Eigen::Isometry3d start = Eigen::Isometry3d::Identity();
        for (int i = 0; i < 140; i++)
        {
            const Chunk c = cave.chunk(i);
            live.add(c, 0);
            const Step& s = live.last();
            lost += s.state == State::Lost;
            if (!s.placed)
                continue;
            const Eigen::Isometry3d truth = cave.truth((c.motion.back().t - cave.chunk(0).motion.front().t) * 1e-9);
            if (placed++ == 0)
                start = truth;
            wide += s.wide;
            off = std::max(off, std::abs(s.poses.back().translation().norm() - (truth.translation() - start.translation()).norm()));
        }
        CHECK(placed > 80);
        CHECK(lost == 0);
        CHECK(chamber ? wide == placed : wide == 0);
        CHECK(off < 0.3);
    }
    {
        Cave cave(0.2, false, {}, true);
        Odometry easy(Settings(R"({ "quality": "fast", "calculation": { "wide_load": 5 } })")); // it keeps up, so the cells stay small
        bool wide = false;
        for (int i = 0; i < 45; i++)
            wide |= easy.add(cave.chunk(i)).wide;
        CHECK(!wide);
    }
    std::vector<Point> points = Cave(0.2, false, {}, true).chunk(0).points;
    CHECK(points.size() > 10000);
    thin_to(points, 0.2f, 3000);
    CHECK(points.size() <= 3000 && points.size() > 1000);
}

int main(int argc, char** argv)
{
    const std::vector<std::pair<std::string, void (*)()>> all = {
        { "messages", messages },
        { "thinning", thinning },
        { "cutting", cutting },
        { "holes", holes },
        { "settings", settings },
        { "choice", choice },
        { "warnings", warnings },
        { "losing", losing },
        { "poor_view", poor_view },
        { "tilting", tilting },
        { "resting", resting },
        { "two_methods", two_methods },
        { "coming_back", coming_back },
        { "earlier_map", earlier_map },
        { "straightened_map", straightened_map },
        { "ranks", ranks },
        { "large_map", large_map },
        { "scanner_messages", scanner_messages },
        { "gyro_error", gyro_error },
        { "even_turns", even_turns },
        { "levelling", levelling },
        { "larger_cells", larger_cells },
        { "other_grid", other_grid },
        { "large_room", large_room },
    };
    const std::vector<std::string> wanted(argv + 1, argv + argc);
    size_t done = 0;
    for (const auto& [name, test] : all)
    {
        if (wanted == std::vector<std::string>{ "list" })
            std::printf("%s\n", name.c_str());
        else if (wanted.empty() || std::find(wanted.begin(), wanted.end(), name) != wanted.end())
            test(), done++;
    }
    if (wanted == std::vector<std::string>{ "list" })
        return 0;
    CHECK(done == (wanted.empty() ? all.size() : wanted.size())); // a wrong name is not a test that passed
    std::printf(failed ? "%d failed\n" : "all passed\n", failed);
    return failed ? 1 : 0;
}

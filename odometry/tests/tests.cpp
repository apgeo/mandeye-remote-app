// Checks of the parts that need no cave: messages, thinning, settings, choice of preset, warnings. No framework.
#include "chunker.h"
#include "cave.h"
#include "live.h"

#include <cstdio>
#include <cstring>
#include <functional>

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
    const Settings s(R"({"checks":{"turn":{"min_s":0.3,"clear_s":1,"repeat_s":2}}})");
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
    CHECK(run(12, 200) == "turn:repeat ");
    CHECK(run(20, 10) == "turn:end ");
    CHECK(run(1, 0, 500'000'000) == "gap:begin ");
    CHECK(run(60, 0) == "gap:end ");
    CHECK(run(1, 0, -5'000'000'000) == "clock:begin ");
    CHECK(run(60, 0) == "clock:end ");
    CHECK(run(1, 0, 3'600'000'000'000) == "clock:begin ");
    checks.gone(3);
    CHECK(run(1, 0, 3'000'000'000).find("gap:begin") != std::string::npos);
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
} // namespace

//! A large room is noticed, a passage is not taken for one, and in both the way stays right.
void large_room()
{
    for (const bool chamber : { true, false })
    {
        Cave cave(0.2, false, {}, chamber);
        std::atomic<float> progress{ 0 };
        const std::atomic<bool> stop{ false };
        cave.prepare(14, 4, progress, stop);
        Live live(Settings(R"({ "quality": "fast", "calculation": { "time_limit_s": 10 } })"));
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
    std::vector<Point> points = Cave(0.2, false, {}, true).chunk(0).points;
    CHECK(points.size() > 10000);
    thin_to(points, 0.2f, 3000);
    CHECK(points.size() <= 3000 && points.size() > 1000);
}

int main()
{
    messages();
    thinning();
    cutting();
    settings();
    choice();
    warnings();
    two_methods();
    scanner_messages();
    other_grid();
    large_room();
    std::printf(failed ? "%d failed\n" : "all passed\n", failed);
    return failed ? 1 : 0;
}

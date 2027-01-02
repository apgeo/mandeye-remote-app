// The live odometry on a PC. Prints speed and errors, never coordinates.
//
//   mandeye-odometry play FILE.replay [--truth FILE.csv] [--from S] [--way FILE]
//       a recording made for simulator/livox_sim.py; the true path is found beside it by itself. Also a stream saved from
//       the scanner's /v1/chunks.
//       --way writes the calculated path (t x y z qx qy qz qw) for other tools: with a real recording this is private
//       --straight FILE straightens the map at the end, as the person can on the phone, and writes the way as --way does
//       --numbers FILE.csv writes what every check measured in every chunk, for finding good limits; no coordinates
//       --save FILE keeps the chunks that the phone would have got: a tenth of the size, and "play" takes them too. FILE.replay
//       may be a pipe (mkfifo), so that a converted recording never lies on the disk
//       --events FILE.csv writes every warning: seconds since the start, kind, phase, value; no coordinates
//       --fault KIND:BEGIN:LENGTH,... spoils a .replay from BEGIN on for LENGTH seconds: gap (nothing arrives), nopoints,
//       nomotion, cover (all points at 5 to 20 cm), blind (no echo), thin (one point of ten is left),
//       clock (jumps by LENGTH seconds, also back), turn (turns 200 degrees per second faster)
//       --places FILE writes the walls around every metre of the way, for the next two: private, like the way
//   mandeye-odometry pairs FILE.places... [--table FILE.csv] [--every N] [--jobs N]
//       looks for places again: near ones that should be found and far ones, also of other recordings, that must not be. No coordinates
//   mandeye-odometry drift FILE.places [--turn DEGREES] [--up M] [--wave DEGREES]
//       bends the way (per 100 m; "wave" to and fro), looks for loops as while walking, and tells how well straightening takes it back
//   mandeye-odometry again OLD.places NEW.places... [--every N] [--tilt DEGREES] [--aside M]
//       begins at every Nth place of the others and looks whether that is recognised in the first map; with one map only, where it comes back to itself.
//       --tilt tilts the new way; --aside: for a --visit N of make_replay.py ring, -0.35 * sin(2.4 * N), so that its true place is known
//   mandeye-odometry speed [--minutes M]     the trial of the app: every preset, then the chosen one at real speed
//   mandeye-odometry faults [--only NAME]                causes every fault and shows what is reported, and after how long
//   mandeye-odometry settings                all settings with their defaults
//   mandeye-odometry follow [--heat FILE]    for the scanner: messages of /v1/chunks come on the standard input, those of /v1/map go to the
//       standard output. --heat: temperature in 1/1000 degrees. Started by gateway/mandeye_gateway/live.py
//
// For all: --settings FILE.json, and --set group.name=value as often as needed, for example
//   --set quality=precise --set presets.precise.repetitions=50
#include "chunker.h"
#include "pairs.h"
#include "places.h"
#include "trial.h"

#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <deque>
#include <fstream>
#include <iostream>
#include <map>
#include <mutex>
#include <sstream>
#include <sys/resource.h>
#include <thread>

using namespace live;

namespace
{
struct Arguments
{
    std::string command, file;
    std::vector<std::string> files; // all of them
    std::map<std::string, std::string> options;
    nlohmann::json settings = nlohmann::json::object();
};

Arguments read(int n, char** v)
{
    Arguments a;
    for (int i = 1; i < n; i++)
    {
        const std::string s = v[i];
        if (s.rfind("--", 0))
        {
            if (!a.command.empty())
                a.files.push_back(s);
            (a.command.empty() ? a.command : a.file) = s;
            continue;
        }
        if (i + 1 == n)
            throw std::runtime_error(s + " needs a value");
        const std::string value = v[++i];
        if (s == "--settings")
        {
            std::ifstream f(value);
            a.settings.merge_patch(nlohmann::json::parse(f));
        }
        else if (s == "--set")
        {
            const size_t eq = value.find('=');
            if (eq == std::string::npos)
                throw std::runtime_error("--set needs name=value");
            nlohmann::json v = nlohmann::json::parse(value.substr(eq + 1), nullptr, false);
            if (v.is_discarded())
                v = value.substr(eq + 1);
            std::string path = "/" + value.substr(0, eq);
            std::replace(path.begin(), path.end(), '.', '/');
            nlohmann::json change = nlohmann::json::object();
            change[nlohmann::json::json_pointer(path)] = v;
            a.settings.merge_patch(change);
        }
        else
            a.options[s.substr(2)] = value;
    }
    return a;
}

double number(const Arguments& a, const char* name, double otherwise)
{
    const auto it = a.options.find(name);
    return it == a.options.end() ? otherwise : std::stod(it->second);
}

void print(const std::string& name, const nlohmann::json& n)
{
    if (n["chunks"] == 0)
        return (void)std::printf("%-10s nothing was calculated\n", name.c_str());
    std::printf("%-10s %5d chunks  median %5.1f  95%% %5.1f  worst %6.1f ms  %5.1f times real time (%.1f by processor time)", name.c_str(),
                n["chunks"].get<int>(), n["ms"]["median"].get<double>(), n["ms"]["p95"].get<double>(), n["ms"]["worst"].get<double>(),
                n["faster"].get<double>(), n["faster_cpu"].get<double>());
    if (n.contains("error_m"))
        std::printf("  off by %.1f cm, at most %.1f", n["error_m"]["mean"].get<double>() * 100, n["error_m"]["most"].get<double>() * 100);
    std::printf("  lost %d  unsettled %d  matched %.2f", n["lost"].get<int>(), n["unsettled"].get<int>(), n["matched"].get<double>());
    if (n.contains("map_cells"))
        std::printf("  map %d cells", n["map_cells"].get<int>());
    std::printf("\n");
}

void memory()
{
    rusage u{};
    getrusage(RUSAGE_SELF, &u);
    std::printf("memory at most %ld MB\n", u.ru_maxrss / 1024);
}

//! One line per chunk: what the checks see. No coordinates.
class Table
{
public:
    explicit Table(const std::string& name)
    {
        if (!name.empty())
            file_.open(name);
    }
    void add(double t, const Live& live)
    {
        if (!file_.is_open())
            return;
        const Step& s = live.last();
        if (!begun_)
        {
            file_ << "t,state,ms,repetitions,settled,out_of_time,used,matched,off_wall,hold,speed,wide,rest";
            for (const auto& [kind, v] : live.checks().values())
                file_ << ",check_" << kind;
            file_ << "\n";
            begun_ = true;
        }
        file_ << t << ',' << (s.state == State::Lost ? 2 : s.placed) << ',' << s.wall_ms << ',' << s.repetitions << ',' << s.settled << ',' << s.out_of_time << ','
              << s.used << ',' << s.matched << ',' << s.off_wall << ',' << s.hold << ',' << s.speed << ',' << s.wide << ',' << live.resting();
        for (const auto& [kind, v] : live.checks().values())
            file_ << ',' << v;
        file_ << "\n";
    }

private:
    std::ofstream file_;
    bool begun_ = false;
};

std::string option(const Arguments& a, const char* name)
{
    const auto it = a.options.find(name);
    return it == a.options.end() ? "" : it->second;
}

using Way = std::vector<std::pair<double, Eigen::Vector3d>>;

Way read_truth(const std::string& name)
{
    Way way;
    std::ifstream f(name);
    for (std::string line; std::getline(f, line);)
    {
        std::replace(line.begin(), line.end(), ',', ' ');
        std::istringstream s(line);
        double t, x, y, z;
        if (s >> t >> x >> y >> z)
            way.emplace_back(t, Eigen::Vector3d(x, y, z));
    }
    return way;
}

struct Spoil
{
    std::string kind;
    double begin = 0, length = 0;
};

std::vector<Spoil> read_spoils(const std::string& text)
{
    std::vector<Spoil> out;
    std::istringstream list(text);
    for (std::string one; std::getline(list, one, ',');)
    {
        std::replace(one.begin(), one.end(), ':', ' ');
        std::istringstream s(one);
        Spoil f;
        static const std::vector<std::string> known{ "gap", "nopoints", "nomotion", "cover", "blind", "thin", "clock", "turn" };
        if (!(s >> f.kind >> f.begin >> f.length) || std::find(known.begin(), known.end(), f.kind) == known.end())
            throw std::runtime_error("--fault needs KIND:BEGIN:LENGTH, see the top of tool/main.cpp");
        out.push_back(f);
    }
    return out;
}

int play(const Arguments& a)
{
    const Settings settings(a.settings.dump());
    Live live(settings);
    Record record;
    Way truth = read_truth(a.options.count("truth") ? a.options.at("truth") : a.file.substr(0, a.file.rfind('.')) + ".truth.csv");
    std::ofstream way;
    if (a.options.count("way"))
        way.open(a.options.at("way"));
    way.precision(9);
    way << std::fixed;
    const auto at = [&](double t, Eigen::Vector3d& p)
    {
        const auto b = std::lower_bound(truth.begin(), truth.end(), t, [](const auto& e, double v) { return e.first < v; });
        if (b == truth.begin() || b == truth.end())
            return false;
        const auto e = std::prev(b);
        const double part = (t - e->first) / (b->first - e->first);
        p = e->second * (1 - part) + b->second * part;
        return true;
    };
    constexpr int64_t START = 1'000'000'000;
    Table table(option(a, "numbers"));
    std::map<std::string, int> events;
    std::ofstream told;
    if (a.options.count("events"))
        told.open(a.options.at("events"));
    const std::vector<Spoil> spoils = read_spoils(option(a, "fault"));
    std::ofstream saved;
    if (a.options.count("save"))
        saved.open(a.options.at("save"), std::ios::binary);
    struct Passed
    {
        double t, now;
        Eigen::Isometry3d pose;
    };
    std::vector<Passed> passed; // for --straight
    PlaceMaker maker(settings);
    std::vector<PlacePtr> places;
    int part = 0;
    const auto calculate = [&](const std::vector<uint8_t>& message, int64_t end)
                    {
                        if (saved.is_open())
                            saved.write(reinterpret_cast<const char*>(message.data()), message.size());
                        live.add(message.data(), message.size(), 0);
                        live.take_messages();
                        const Step& s = live.last();
                        record.add(s, 0, nullptr);
                        part += s.state == State::Lost;
                        if (a.options.count("places"))
                            if (const PlacePtr p = maker.add(s, part, (end - START) * 1e-9))
                                places.push_back(p);
                        table.add((end - START) * 1e-9, live);
                        for (size_t k = 0; k < s.poses.size(); k++)
                        {
                            Eigen::Vector3d p;
                            const double t = (s.times[k] - START) * 1e-9;
                            if (a.options.count("straight") && k % 10 == 0)
                                passed.push_back({ t, live.now(), s.poses[k] });
                            if (k % 10 == 0 && at(t, p))
                                record.add_truth(s.poses[k].translation(), p);
                            if (way.is_open())
                            {
                                const Eigen::Vector3d x = s.poses[k].translation();
                                const Eigen::Quaterniond q(s.poses[k].linear());
                                way << t << ' ' << x.x() << ' ' << x.y() << ' ' << x.z() << ' ' << q.x() << ' ' << q.y() << ' ' << q.z() << ' ' << q.w() << '\n';
                            }
                        }
                        for (const auto& e : nlohmann::json::parse(live.take_events()))
                        {
                            if (e["phase"] == "begin")
                                events[e["kind"]]++;
                            told << (end - START) * 1e-9 << ',' << e["kind"].get<std::string>() << ',' << e["phase"].get<std::string>() << ',' << e["value"] << '\n';
                        }
                    };
    Chunker chunker(static_cast<int>(settings.number("calculation", "samples_per_chunk")), static_cast<float>(settings.finest_thinning()),
                    [&](Chunk&& c) { calculate(write_chunk(c), c.motion.back().t); }); // through the message that the phone gets
    std::ifstream f(a.file, std::ios::binary);
    if (!f)
        throw std::runtime_error("cannot read " + a.file);
    const double from = number(a, "from", 0);
#pragma pack(push, 1)
    struct
    {
        uint64_t t;
        uint8_t kind;
        uint16_t size;
    } head;
    struct
    {
        int32_t x, y, z;
        uint8_t bright, tag;
    } p;
#pragma pack(pop)
    std::vector<char> body;
    char kind[4] = {};
    f.read(kind, 4);
    size_t looked_at = 4; // a pipe cannot go back
    const auto next = [&](void* to, size_t size)
    {
        std::memcpy(to, kind, looked_at);
        f.read(static_cast<char*>(to) + looked_at, size - looked_at);
        looked_at = 0;
        return static_cast<bool>(f);
    };
    if (!std::memcmp(kind, "MLC1", 4) || !std::memcmp(kind, "MLG1", 4))
    {
        std::vector<uint8_t> message(8);
        while (next(message.data(), 8))
        {
            uint32_t size;
            std::memcpy(&size, message.data() + 4, 4);
            message.resize(8 + std::min<size_t>(size, 10'000'000));
            if (!f.read(reinterpret_cast<char*>(message.data() + 8), message.size() - 8))
                break;
            calculate(message, message[2] == 'C' ? read_chunk(message.data(), message.size()).motion.back().t : 0);
            message.resize(8);
        }
    }
    else while (next(&head, sizeof head))
    {
        body.resize(head.size);
        if (!f.read(body.data(), head.size))
            break;
        int64_t t = static_cast<int64_t>(head.t) + START;
        const double at_s = head.t * 1e-9;
        if (at_s < from)
            continue;
        bool missing = false, cover = false, blind = false, fewer = false;
        double turned = 0, turning = 0; // rad, rad/s
        for (const Spoil& f : spoils)
        {
            const double since = at_s - f.begin;
            if (since < 0)
                continue;
            const bool now = since < f.length;
            missing |= now && (f.kind == "gap" || f.kind == (head.kind == 0 ? "nomotion" : "nopoints"));
            cover |= now && f.kind == "cover";
            blind |= now && f.kind == "blind";
            fewer |= now && f.kind == "thin";
            if (f.kind == "clock")
                t += static_cast<int64_t>(f.length * 1e9);
            if (f.kind == "turn")
                turned += 200 * M_PI / 180 * std::min(since, f.length), turning += now ? 200 * M_PI / 180 : 0;
        }
        if (missing)
            continue;
        // what the scanner would have seen and felt, had it been turned further about its own axis
        const Eigen::Matrix3f back = Eigen::AngleAxisf(static_cast<float>(-turned), Eigen::Vector3f::UnitZ()).toRotationMatrix();
        if (head.kind == 0 && head.size >= 24)
        {
            Motion m{ t };
            std::memcpy(m.gyro.data(), body.data(), 12);
            std::memcpy(m.force.data(), body.data() + 12, 12);
            Eigen::Map<Eigen::Vector3f> gyro(m.gyro.data()), force(m.force.data());
            gyro = back * gyro + Eigen::Vector3f(0, 0, static_cast<float>(turning));
            force = back * force;
            chunker.add(m);
        }
        else if (head.kind == 1)
            for (size_t i = 0; i < head.size / sizeof p; i++)
            {
                std::memcpy(&p, body.data() + i * sizeof p, sizeof p);
                // 96 points in a packet; the simulator and make_replay.py assume 100,000 per second
                Eigen::Vector3f at = back * Eigen::Vector3f(p.x * 0.001f, p.y * 0.001f, p.z * 0.001f);
                if (cover && !at.isZero())
                    at *= (0.05f + 0.15f * (i % 16) / 15) / at.norm();
                if (blind || (fewer && i % 10))
                    at.setZero();
                chunker.add(RawPoint{ t + static_cast<int64_t>(i) * 10'000, at.x(), at.y(), at.z(), static_cast<uint8_t>(p.bright >> 3) });
            }
    }
    if (a.options.count("places"))
    {
        const auto data = write_places(places);
        std::ofstream(a.options.at("places"), std::ios::binary).write(reinterpret_cast<const char*>(data.data()), data.size());
    }
    const Loops& loops = live.loops();
    std::printf("%zu places, %.0f m; came back to an old one %zu times, last gap %.0f cm; search took %.1f s of processor time\n", loops.places().size(),
                loops.places().empty() ? 0 : loops.places().back()->walked, loops.loops().size(), loops.gap() * 100, loops.searched_s());
    if (a.options.count("straight"))
    {
        live.loop(Live::Loop::Straighten);
        std::ofstream out(a.options.at("straight"));
        out.precision(9);
        out << std::fixed;
        for (const Passed& p : passed)
        {
            const Eigen::Isometry3d m = loops.straight().at(p.now) * p.pose;
            const Eigen::Vector3d x = m.translation();
            const Eigen::Quaterniond q(m.linear());
            out << p.t << ' ' << x.x() << ' ' << x.y() << ' ' << x.z() << ' ' << q.x() << ' ' << q.y() << ' ' << q.z() << ' ' << q.w() << '\n';
        }
    }
    nlohmann::json n = record.numbers();
    n["map_cells"] = live.last().map_cells;
    print(settings.text("quality"), n);
    for (const auto& [kind, count] : events)
        std::printf("  reported: %s, %d times\n", kind.c_str(), count);
    memory();
    return 0;
}

int speed(const Arguments& a)
{
    Trial trial(a.settings.dump());
    const Settings settings(a.settings.dump());
    trial.prepare(static_cast<int>(number(a, "jobs", 8)));
    for (const std::string& preset : Settings::presets())
        print(preset, nlohmann::json::parse(trial.race(preset, Cave::BEGIN + Cave::LAP)));
    const auto chamber = nlohmann::json::parse(trial.chamber(settings.all()["trial"]["paced"], 20, static_cast<int>(number(a, "jobs", 8))));
    print("large chamber", chamber);
    std::printf("  %d points in a chunk\n", chamber["points"].get<int>());
    const double seconds = number(a, "minutes", 0.5) * 60, slice = settings.number("trial", "slice_s");
    for (double done = 0; done < seconds; done += slice)
        trial.pace(settings.text("quality"), std::min(slice, seconds - done), 0);
    const auto n = nlohmann::json::parse(trial.total());
    if (n["chunks"] != 0)
    {
        print("real speed", n);
        std::printf("  behind %d times, at most %.1f s; changes of preset: %s\n", n["behind_events"].get<int>(), n["behind_most_s"].get<double>(),
                    n["changes"].dump().c_str());
    }
    memory();
    return 0;
}

int faults(const Arguments& a)
{
    struct Case
    {
        const char* name;
        Fault fault;
        bool straight;
        double seconds;
        const char* expected;
    };
    const Case cases[] = {
        { "none, ring", {}, false, 200, "" },
        { "none, straight", {}, true, 80, "" },
        { "smooth tube", { Fault::Smooth, 0, 0 }, true, 80, "direction" }, // begins when the scanner enters it
        { "fast turn", { Fault::Turn, 30, 1.6 }, false, 60, "turn" },
        { "covered 4 s", { Fault::Cover, 30, 4 }, false, 60, "covered" },
        { "no echo 4 s", { Fault::Blind, 30, 4 }, false, 60, "covered" },
        { "gap 1 s", { Fault::Gap, 30, 1 }, false, 60, "gap" },
        { "gap 5 s", { Fault::Gap, 30, 5 }, false, 60, "gap" },
        { "gap 12 s", { Fault::Gap, 30, 12 }, false, 60, "gap" },
        { "clock", { Fault::Clock, 30, 3600 }, false, 60, "clock" },
        { "clock back", { Fault::Clock, 30, -600 }, false, 60, "clock" },
        { "tilt 2 degrees", { Fault::Tilt, 30, 2 }, false, 60, "" },
        { "tilt 6 degrees", { Fault::Tilt, 30, 6 }, false, 60, "tilt" },
        // a small drift is mostly corrected by the old walls, so it need not be reported
        { "drift 25 cm", { Fault::Shift, 90, 0.25 }, false, 180, "any" },
        { "drift 50 cm", { Fault::Shift, 90, 0.5 }, false, 180, "any" },
        { "drift 80 cm", { Fault::Shift, 90, 0.8 }, false, 180, "any" },
        { "drift 120 cm", { Fault::Shift, 90, 1.2 }, false, 180, "walls" },
    };
    int missing = 0;
    for (const Case& c : cases)
    {
        if (!option(a, "only").empty() && option(a, "only") != c.name)
            continue;
        nlohmann::json changes = a.settings;
        if (!changes.contains("quality"))
            changes["quality"] = "balanced"; // "automatic" would make the result depend on what else this machine is doing
        const Settings settings(changes.dump());
        Table table(option(a, "numbers"));
        Cave cave(settings.finest_thinning(), c.straight, c.fault);
        std::atomic<float> progress{ 0 };
        const std::atomic<bool> stop{ false };
        cave.prepare(c.seconds, 8, progress, stop);
        Live live(settings);
        Record record;
        std::string said;
        int loops = 0;
        double gap = 0;
        const bool any = !std::strcmp(c.expected, "any");
        bool found = !*c.expected || any;
        for (int64_t i = 0; i < c.seconds * 10; i++)
        {
            const double t = i * 0.1;
            if (c.fault.kind == Fault::Gap && t >= c.fault.begin && t < c.fault.begin + c.fault.length)
                continue;
            live.add(cave.chunk(i), 0);
            live.take_messages();
            table.add(t, live);
            record.add(live.last(), c.fault.kind == Fault::Clock && t >= c.fault.begin ? 1000 + c.fault.length : 1000, &cave);
            for (const auto& e : nlohmann::json::parse(live.take_events()))
                if (e["kind"] == "loop") // good news, no fault
                    loops += e["phase"] == "begin", gap = std::max(gap, e["value"].get<double>());
                else if (e["phase"] == "begin")
                {
                    char text[80];
                    std::snprintf(text, sizeof text, "  %s at %.1f s (%.2f)", e["kind"].get<std::string>().c_str(), t + 0.1, e["value"].get<double>());
                    said += text;
                    found |= e["kind"] == c.expected;
                }
        }
        // a gap and a clock jump are told once, not also as something else
        const bool once = c.fault.kind == Fault::Gap || c.fault.kind == Fault::Clock;
        // nothing repeats in the straight passage, and the ring comes back to its start after 99 s
        const bool closed = c.straight ? loops == 0 : c.seconds < 150 || (loops > 0 && (c.fault.kind == Fault::None ? gap < 0.1 : gap < c.fault.length + 0.3));
        const bool wrong = !closed || !found || (!*c.expected && !said.empty()) || (once && std::count(said.begin(), said.end(), '(') != 1);
        missing += wrong;
        std::printf("%s %-14s caused at %.0f s:%s\n     ", wrong ? "FAIL" : "ok  ", c.name, c.fault.begin, said.empty() ? "  nothing reported" : said.c_str());
        if (loops)
            std::printf("came back to an old place, told %d times, at most %.0f cm off\n     ", loops, gap * 100);
        print("", record.numbers());
        std::fflush(stdout);
    }
    return missing ? 1 : 0;
}
//! What has arrived and is not calculated yet. A thread reads, so that the calculation knows how far it is behind.
class Arrived
{
public:
    void read(std::istream& in)
    {
        std::vector<uint8_t> message(8);
        while (in.read(reinterpret_cast<char*>(message.data()), 8))
        {
            uint32_t size;
            std::memcpy(&size, message.data() + 4, 4);
            if (size > 10'000'000)
                break; // not a message
            message.resize(8 + size);
            if (!in.read(reinterpret_cast<char*>(message.data() + 8), size))
                break;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                changed_.wait(lock, [&] { return waiting_.size() < 300; }); // half a minute; the rest waits in the service, which says what it has to leave out
                waiting_.push_back(message);
            }
            changed_.notify_all();
            message.resize(8);
        }
        const std::lock_guard<std::mutex> lock(mutex_);
        ended_ = true;
        changed_.notify_all();
    }
    enum class Next
    {
        Message,
        Silence, // nothing for a second
        End
    };
    Next next(std::vector<uint8_t>& message, size_t& behind)
    {
        std::unique_lock<std::mutex> lock(mutex_);
        changed_.wait_for(lock, std::chrono::seconds(1), [&] { return ended_ || !waiting_.empty(); });
        if (ended_) // whoever wanted the rest is gone
            return Next::End;
        if (waiting_.empty())
            return Next::Silence;
        message = std::move(waiting_.front());
        waiting_.pop_front();
        behind = waiting_.size();
        changed_.notify_all();
        return Next::Message;
    }

private:
    std::mutex mutex_;
    std::condition_variable changed_;
    std::deque<std::vector<uint8_t>> waiting_;
    bool ended_ = false;
};

//! Android's scale, which the choice of the preset is made for: 1 warm, 3 too hot.
int heat(const std::string& file)
{
    long t = 0;
    std::ifstream(file) >> t;
    return t >= 78'000 ? 3 : t >= 70'000 ? 1 : 0;
}

int follow(const Arguments& a)
{
    const Settings settings(a.settings.dump());
    Live live(settings);
    const double length = settings.number("calculation", "samples_per_chunk") * 0.005; // s
    const auto put = [](const std::vector<uint8_t>& out) { return std::fwrite(out.data(), 1, out.size(), stdout) == out.size() && !std::fflush(stdout); };
    Arrived arrived;
    std::thread([&] { arrived.read(std::cin); }).detach();
    std::vector<uint8_t> message, place; // the last MPP1
    const std::string file = option(a, "heat");
    double looked = -10;
    std::string preset;
    for (bool good = put(live.take_messages()); good;)
    {
        size_t behind = 0;
        const Arrived::Next next = arrived.next(message, behind);
        if (next == Arrived::Next::End)
            break;
        if (next == Arrived::Next::Silence)
        {
            if (place.empty())
                place = { 'M', 'P', 'P', '1', 48, 0, 0, 0 }, place.resize(56), place[8 + 8 + 8 + 12 + 12 + 3] = 0x3F, place[8 + 8 + 8 + 12 + 12 + 2] = 0x80; // no turn: w is 1
            std::memset(place.data() + 16, 0, 4); // waiting for the lidar
            good = put(place);
            continue;
        }
        const double now = std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
        if (!file.empty() && now - looked > 5)
            live.heat(heat(file)), looked = now;
        live.add(message.data(), message.size(), behind * length);
        live.take_events();
        const std::vector<uint8_t> out = live.take_messages();
        for (size_t i = 0; i + 8 <= out.size();)
        {
            uint32_t size;
            std::memcpy(&size, out.data() + i + 4, 4);
            if (!std::memcmp(out.data() + i, "MPP1", 4))
                place.assign(out.begin() + i, out.begin() + i + 8 + size);
            i += 8 + size;
        }
        good = put(out);
        if (const auto n = nlohmann::json::parse(live.numbers()); n.contains("preset") && n["preset"] != preset)
            std::fprintf(stderr, "preset %s%s%s\n", (preset = n["preset"]).c_str(), n.value("reason", "").empty() ? "" : ": ", n.value("reason", "").c_str());
    }
    std::_Exit(0); // the reading thread may still wait
}
} // namespace

int main(int n, char** v)
{
    std::setvbuf(stdout, nullptr, _IOLBF, 0);
    std::cout.setstate(std::ios::failbit); // HDMapping writes there; this program uses printf
    try
    {
        const Arguments a = read(n, v);
        if (a.command == "play" && !a.file.empty())
            return play(a);
        if (a.command == "pairs" && !a.files.empty())
            return pairs(a.files, Settings(a.settings.dump()), option(a, "table"), static_cast<int>(number(a, "jobs", 4)), static_cast<int>(number(a, "every", 1)));
        nlohmann::json waits = a.settings; // for commands whose places come faster than while walking
        waits["loops"]["beside"] = false;
        if (a.command == "again" && !a.files.empty())
            return again(a.files, Settings(waits.dump()), static_cast<int>(number(a, "every", 3)), number(a, "tilt", 0), number(a, "aside", 0));
        if (a.command == "drift" && !a.file.empty())
            return drift(a.file, Settings(waits.dump()), number(a, "turn", 0), number(a, "up", 0), number(a, "wave", 0));
        if (a.command == "speed")
            return speed(a);
        if (a.command == "faults")
            return faults(a);
        if (a.command == "follow")
            return follow(a);
        if (a.command == "settings")
            return std::printf("%s\n", Settings(a.settings.dump()).all().dump(2).c_str()) < 0;
        std::fprintf(stderr, "usage: mandeye-odometry play FILE.replay | speed | faults | settings | follow   (see the top of tool/main.cpp)\n");
        return 2;
    }
    catch (const std::exception& e)
    {
        std::fprintf(stderr, "%s\n", e.what());
        return 1;
    }
}

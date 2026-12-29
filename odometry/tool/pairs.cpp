// How well a place is found again: every pair of places of some recordings, near ones and far ones.
#include "pairs.h"

#include "loops.h"

#include <chrono>
#include <cstdio>
#include <fstream>
#include <thread>

using namespace live;

namespace
{
std::vector<PlacePtr> some(const std::vector<PlacePtr>& all, int from, int to)
{
    std::vector<PlacePtr> out;
    for (int i = std::max(0, from); i <= std::min<int>(to, static_cast<int>(all.size()) - 1); i++)
        out.push_back(all[i]);
    return out;
}
} // namespace

int pairs(const std::vector<std::string>& files, const Settings& settings, const std::string& table, int jobs, int every)
{
    std::vector<std::vector<PlacePtr>> all;
    for (const std::string& f : files)
    {
        std::ifstream in(f, std::ios::binary);
        const std::vector<char> data((std::istreambuf_iterator<char>(in)), {});
        all.push_back(read_places(reinterpret_cast<const uint8_t*>(data.data()), data.size()));
        size_t walls = 0;
        for (const auto& p : all.back())
            walls += p->walls.size();
        std::printf("map %zu: %zu places, %.0f m, %zu walls, %.2f MB\n", all.size(), all.back().size(), all.back().empty() ? 0 : all.back().back()->walked, walls, data.size() / 1e6);
    }
    struct Task
    {
        int a, i, b, j;
        double apart;
    };
    std::vector<Task> tasks;
    unsigned seed = 1;
    for (int a = 0; a < static_cast<int>(all.size()); a++)
        for (int i = 4; i < static_cast<int>(all[a].size()); i += every)
            for (int b = 0; b < static_cast<int>(all.size()); b++)
                for (int j = 0; j < static_cast<int>(all[b].size()); j++)
                {
                    if (a == b && j > i - 12)
                        break;
                    const double apart = a == b ? (all[a][i]->pose.translation() - all[b][j]->pose.translation()).norm() : 1000;
                    seed = seed * 1103515245 + 12345;
                    if (apart < 3 || (apart > 8 && (seed >> 16) % 25 == 0))
                        tasks.push_back({ a, i, b, j, apart });
                }
    std::printf("%zu pairs\n", tasks.size());
    std::vector<std::string> lines(tasks.size());
    std::atomic<size_t> next{ 0 };
    std::atomic<int64_t> spent{ 0 };
    std::atomic<int> count[2][3]{}; // near or far; not, perhaps, surely found
    std::atomic<int> wrong[3]{};
    std::vector<std::thread> threads;
    for (int k = 0; k < jobs; k++)
        threads.emplace_back([&]
                             {
                                 const std::atomic<bool> stop{ false };
                                 for (size_t n; (n = next++) < tasks.size();)
                                 {
                                     const Task& t = tasks[n];
                                     const Around now(some(all[t.a], t.i - 4, t.i), all[t.a][t.i]->pose.translation()), before(some(all[t.b], t.j - 2, t.j + 2), all[t.b][t.j]->pose.translation());
                                     timespec c0, c1;
                                     clock_gettime(CLOCK_THREAD_CPUTIME_ID, &c0);
                                     const auto f = fit(now, before, Range{}, stop);
                                     clock_gettime(CLOCK_THREAD_CPUTIME_ID, &c1);
                                     const double ms = (c1.tv_sec - c0.tv_sec) * 1e3 + (c1.tv_nsec - c0.tv_nsec) * 1e-6;
                                     spent += static_cast<int64_t>(ms * 1000);
                                     if (!f)
                                         continue;
                                     // where "now" lies in "before", by the way itself
                                     const Eigen::Vector3d truth = all[t.a][t.i]->pose.translation() - all[t.b][t.j]->pose.translation();
                                     const Eigen::AngleAxisd turn(f->move.linear());
                                     const double yaw = std::atan2(f->move.linear()(1, 0), f->move.linear()(0, 0)) * 180 / M_PI;
                                     const double error = t.a == t.b ? (f->move.translation() - truth).norm() : 1000;
                                     const Same own = same(Around(some(all[t.a], t.i - 1, t.i), now.middle()), Around(some(all[t.a], t.i - 4, t.i - 3), now.middle()));
                                     const Look::How how = judge(f, own, settings).how;
                                     count[t.apart > 3][how]++;
                                     wrong[how] += error > 0.6;
                                     char line[300];
                                     std::snprintf(line, sizeof line, "%d,%d,%d,%d,%.2f,%.3f,%.3f,%.3f,%.4f,%.3f,%.4f,%.2f,%.2f,%.3f,%.1f,%zu,%zu,%.4f,%.3f", t.a, t.i, t.b, t.j, t.apart, f->share, f->back, f->through, f->hold, f->second,
                                                   f->off, f->tilt, yaw, error, ms, now.walls().size(), before.walls().size(), own.off, own.share);
                                     lines[n] = line;
                                 }
                             });
    for (auto& t : threads)
        t.join();
    std::ofstream out(table);
    out << "a,i,b,j,apart,share,back,through,hold,second,off,tilt,yaw,error,ms,now,before,own_off,own_share\n";
    for (const std::string& l : lines)
        if (!l.empty())
            out << l << "\n";
    std::printf("near: %d not found, %d perhaps, %d surely. Far: %d not, %d perhaps, %d surely. More than 60 cm wrong: %d perhaps, %d surely\n", count[0][0].load(), count[0][1].load(), count[0][2].load(),
                count[1][0].load(), count[1][1].load(), count[1][2].load(), wrong[1].load(), wrong[2].load());
    std::printf("%.0f ms of processor time for a pair\n", spent / 1e3 / std::max<size_t>(1, tasks.size()));
    return 0;
}

int drift(const std::string& file, const Settings& settings, double turn, double up, double wave)
{
    std::ifstream in(file, std::ios::binary);
    const std::vector<char> data((std::istreambuf_iterator<char>(in)), {});
    const std::vector<PlacePtr> truth = read_places(reinterpret_cast<const uint8_t*>(data.data()), data.size());
    Loops loops(settings);
    std::vector<PlacePtr> bent;
    std::vector<double> yaw;
    Eigen::Vector3d at = Eigen::Vector3d::Zero();
    int told = 0, wrong = 0, seen = 0;
    double told_off = 0, wrong_most = 0;
    const auto error = [&](bool most)
    {
        double sum = 0, worst = 0;
        for (size_t k = 0; k < bent.size(); k++)
        {
            const double e = (loops.straight().at(bent[k]->now) * bent[k]->pose.translation() - truth[k]->pose.translation()).norm();
            sum += e, worst = std::max(worst, e);
        }
        return 100 * (most ? worst : sum / bent.size());
    };
    double before = 0, before_most = 0;
    std::string gaps;
    for (size_t k = 0; k < truth.size(); k++)
    {
        const double w = truth[k]->walked, angle = (turn * w / 100 + wave * std::sin(w / 15)) * M_PI / 180;
        if (k == 0)
            at = truth[0]->pose.translation();
        else
        {
            const Eigen::Vector3d d = truth[k]->pose.translation() - truth[k - 1]->pose.translation();
            at += Eigen::AngleAxisd(yaw.back(), Eigen::Vector3d::UnitZ()) * d + Eigen::Vector3d(0, 0, up * d.norm() / 100);
        }
        yaw.push_back(angle);
        auto p = std::make_shared<Place>(*truth[k]);
        const Eigen::Matrix3f r = Eigen::AngleAxisf(static_cast<float>(angle), Eigen::Vector3f::UnitZ()).toRotationMatrix();
        for (Wall& v : p->walls)
            v = Wall(r * v.at(), r * v.normal());
        p->pose.linear() = r.cast<double>() * p->pose.linear();
        p->pose.translation() = at;
        bent.push_back(p);
        loops.add(p, p->now);
        for (; seen < static_cast<int>(loops.loops().size()); seen++)
        {
            const Loop& l = loops.loops()[seen];
            const Eigen::Vector3d right = Eigen::AngleAxisd(yaw[l.before], Eigen::Vector3d::UnitZ()) * (truth[l.now]->pose.translation() - truth[l.before]->pose.translation());
            const double off = (l.move.translation() - right).norm();
            wrong += off > 0.5, wrong_most = std::max(wrong_most, off);
        }
        if (const auto gap = loops.closed())
        {
            told++;
            char text[60];
            std::snprintf(text, sizeof text, " %.0f(%.0f)", *gap * 100, (bent[k]->pose.translation() - truth[k]->pose.translation()).norm() * 100);
            gaps += text;
            told_off = *gap;
        }
    }
    before = error(false), before_most = error(true);
    const bool can = loops.straighten();
    std::printf("%zu places, %.0f m: loops %zu, wrong %d, worst off by %.0f cm; told %d, gap (drift there) in cm:%s\n", truth.size(), truth.back()->walked, loops.loops().size(), wrong, wrong_most * 100, told, gaps.c_str());
    std::printf("  way off, mean/most cm: %.1f / %.1f, straightened %d: %.1f / %.1f; search took %.1f s of processor time\n", before, before_most, can, error(false), error(true), loops.searched_s());
    (void)told_off;
    return wrong;
}

int again(const std::vector<std::string>& files, const Settings& settings, int every, double tilt, double aside)
{
    std::vector<std::vector<PlacePtr>> all;
    for (const std::string& f : files)
    {
        std::ifstream in(f, std::ios::binary);
        const std::vector<char> data((std::istreambuf_iterator<char>(in)), {});
        all.push_back(read_places(reinterpret_cast<const uint8_t*>(data.data()), data.size()));
    }
    // the first is the earlier map; the others begin at each of their places in turn, turned and moved away
    const bool self = all.size() == 1; // the earlier map is what one recording saw before, and it begins again where it comes back there
    if (self)
        all.push_back(all[0]);
    int found = 0, not_found = 0, wrong = 0, runs = 0, withdrawn = 0, near = 0;
    double after = 0, off_most = 0, seconds = 0, way = 0;
    for (size_t b = 1; b < all.size(); b++)
        for (int from = 0; from + 25 < static_cast<int>(all[b].size()); from += every)
        {
            Loops loops(settings);
            std::vector<PlacePtr> old = all[0];
            if (self)
            {
                old.resize(std::max(0, from - 15));
                near += std::any_of(old.begin(), old.end(), [&](const PlacePtr& p) { return (p->pose.translation() - all[b][from]->pose.translation()).norm() < 1.5; });
            }
            loops.earlier(old);
            const Eigen::Quaterniond turned = Eigen::AngleAxisd(from * 2.4, Eigen::Vector3d::UnitZ()) *
                Eigen::AngleAxisd(tilt * M_PI / 180, Eigen::Vector3d(std::cos(from), std::sin(from), 0));
            const Eigen::Vector3d away(30, -20, 5);
            bool was = false;
            int k = from;
            for (; k < std::min<int>(from + 40, static_cast<int>(all[b].size())); k++)
            {
                auto p = std::make_shared<Place>(*all[b][k]);
                p->now -= all[b][from]->now - 1, p->walked -= all[b][from]->walked, p->part = 0;
                const Eigen::Matrix3f r = turned.toRotationMatrix().cast<float>();
                for (Wall& v : p->walls)
                    v = Wall(r * v.at(), r * v.normal());
                p->pose = turned * p->pose;
                p->pose.translation() += away;
                loops.add(p, p->now);
                if (!was && loops.earlier() == Loops::Earlier::Found)
                    was = true, after += p->walked;
            }
            runs++;
            seconds += loops.searched_s(), way += loops.places().back()->walked;
            const bool now = loops.earlier() == Loops::Earlier::Found;
            found += now, not_found += !was, withdrawn += was && !now;
            if (now) // only right if both files share their map
            {
                const auto& last = loops.places().back();
                const double off = (loops.straight().at(last->now) * last->pose.translation() - all[b][k - 1]->pose.translation() - Eigen::Vector3d(0, aside, -0.1 * std::abs(aside))).norm();
                wrong += off > 1;
                if (off <= 1)
                    off_most = std::max(off_most, off);
            }
        }
    std::printf("%d beginnings, %d of them at an old place: recognised %d after %.1f m, not %d, taken back %d; more than 1 m wrong %d, the others at most %.0f cm; %.0f ms of processor time per metre\n", runs, near, found, after / std::max(1, found + withdrawn),
                not_found, withdrawn, wrong, off_most * 100, seconds * 1000 / std::max(1.0, way));
    return wrong;
}

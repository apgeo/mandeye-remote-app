#include "trial.h"

#include <chrono>
#include <thread>

namespace live
{
namespace
{
int64_t now_ns()
{
    return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

nlohmann::json spread(std::vector<float> v)
{
    if (v.empty())
        return nullptr;
    std::sort(v.begin(), v.end());
    const auto at = [&](double part) { return v[static_cast<size_t>(part * (v.size() - 1))]; };
    return { { "median", at(0.5) }, { "p95", at(0.95) }, { "worst", v.back() } };
}

std::string with_quality(const nlohmann::json& settings, const std::string& quality)
{
    nlohmann::json changed = settings;
    changed["quality"] = quality;
    return changed.dump();
}
} // namespace

std::pair<double, double> compare(const std::vector<Eigen::Vector3d>& a, const std::vector<Eigen::Vector3d>& b)
{
    if (a.size() < 10)
        return { -1, -1 };
    const auto view = [](const auto& v) { return Eigen::Map<const Eigen::Matrix3Xd>(v.front().data(), 3, static_cast<Eigen::Index>(v.size())); };
    const Eigen::Matrix4d fit = Eigen::umeyama(view(a), view(b), false);
    double sum = 0, most = 0;
    for (size_t i = 0; i < a.size(); i++)
    {
        const double d = (fit.topLeftCorner<3, 3>() * a[i] + fit.topRightCorner<3, 1>() - b[i]).norm();
        sum += d;
        most = std::max(most, d);
    }
    return { sum / a.size(), most };
}

void Record::add(const Step& step, double truth_offset_s, const Cave* cave)
{
    if (step.state == State::Lost)
        lost_++;
    if (!step.placed)
        return;
    wall_.push_back(static_cast<float>(step.wall_ms));
    cpu_.push_back(static_cast<float>(step.cpu_ms));
    matched_.push_back(static_cast<float>(step.matched));
    covered_ += (step.times.back() - step.times.front()) * 1e-9 * step.times.size() / (step.times.size() - 1);
    unsettled_ += !step.settled;
    if (cave)
        add_truth(step.poses.back().translation(), cave->truth(step.times.back() * 1e-9 - truth_offset_s).translation());
}

void Record::add_truth(const Eigen::Vector3d& ours, const Eigen::Vector3d& truth)
{
    ours_.push_back(ours);
    truth_.push_back(truth);
}

nlohmann::json Record::numbers() const
{
    double wall = 0, cpu = 0, matched = 0;
    for (size_t i = 0; i < wall_.size(); i++)
        wall += wall_[i], cpu += cpu_[i], matched += matched_[i];
    const auto [mean, most] = compare(ours_, truth_);
    nlohmann::json out{ { "chunks", wall_.size() }, { "ms", spread(wall_) }, { "cpu_ms", spread(cpu_) }, { "faster", wall > 0 ? covered_ * 1000 / wall : 0 },
                        { "faster_cpu", cpu > 0 ? covered_ * 1000 / cpu : 0 }, { "seconds", covered_ }, { "lost", lost_ }, { "unsettled", unsettled_ },
                        { "matched", wall_.empty() ? 0 : matched / wall_.size() } };
    if (mean >= 0)
        out["error_m"] = { { "mean", mean }, { "most", most } };
    return out;
}

Trial::Trial(const std::string& settings)
    : settings_(settings),
      cave_([&]
            {
                double finest = 1;
                for (const std::string& p : Settings::presets())
                    finest = std::min(finest, settings_.preset(p).thin_m);
                return finest;
            }())
{
}

void Trial::prepare(int threads)
{
    cave_.prepare(Cave::BEGIN + Cave::LAP, threads, progress_, stop_);
}

std::string Trial::race(const std::string& preset, double seconds)
{
    return race(cave_, preset, seconds);
}

std::string Trial::chamber(const std::string& preset, double seconds, int threads)
{
    // Not kept: with so many points it needs a lot of memory.
    Cave cave(Settings(with_quality(settings_.all(), preset)).finest_thinning(), false, {}, true);
    progress_ = 0;
    cave.prepare(seconds, threads, progress_, stop_);
    return race(cave, preset, seconds);
}

std::string Trial::race(const Cave& cave, const std::string& preset, double seconds) const
{
    const Settings s(with_quality(settings_.all(), preset));
    Live live(s);
    Record record;
    size_t points = 0, chunks = 0;
    const auto thinning = static_cast<float>(s.finest_thinning());
    for (int64_t i = 0; i < seconds * 10 && !stop_; i++)
    {
        Chunk c = cave.chunk(i);
        if (thinning > c.thin * 1.01) // the scanner's work, therefore not timed
            thin(c.points, thinning), c.thin = thinning;
        points += c.points.size(), chunks++;
        live.add(c, 0);
        live.take_messages();
        record.add(live.last(), 1000, &cave);
    }
    nlohmann::json out = record.numbers();
    out["preset"] = preset;
    out["points"] = points / std::max<size_t>(1, chunks);
    out["map_cells"] = live.last().map_cells;
    return out.dump();
}

std::string Trial::pace(const std::string& preset, double seconds, int heat)
{
    if (!live_)
    {
        live_ = std::make_unique<Live>(Settings(with_quality(settings_.all(), preset)));
        begun_ = now_ns();
    }
    const auto thinning = static_cast<float>(Settings(with_quality(settings_.all(), preset)).finest_thinning());
    Record slice;
    live_->heat(heat);
    double most = 0;
    for (int64_t end = next_ + static_cast<int64_t>(seconds * 10); next_ < end && !stop_; next_++)
    {
        Chunk c = cave_.chunk(next_);
        if (thinning > c.thin * 1.01)
            thin(c.points, thinning), c.thin = thinning;
        const int64_t due = begun_ + (next_ + 1) * 100'000'000; // a chunk is there when its last point is
        if (const int64_t early = due - now_ns(); early > 0)
            std::this_thread::sleep_for(std::chrono::nanoseconds(early));
        const double waiting = std::max<int64_t>(0, now_ns() - due) * 1e-9;
        const std::string before = live_->preset();
        live_->add(c, waiting);
        live_->take_messages();
        if (live_->preset() != before)
            changes_.push_back({ { "s", (next_ + 1) / 10.0 }, { "to", live_->preset() } });
        const double behind = std::max<int64_t>(0, now_ns() - due) * 1e-9;
        most = std::max(most, behind);
        if (behind > settings_.number("automatic", "behind_s") && !was_behind_)
            behind_++, was_behind_ = true;
        else if (behind < 0.5)
            was_behind_ = false;
        slice.add(live_->last(), 1000, nullptr);
        all_.add(live_->last(), 1000, &cave_);
    }
    most_behind_ = std::max(most_behind_, most);
    nlohmann::json out = slice.numbers();
    out["preset"] = live_->preset();
    out["behind_s"] = most;
    out["at_s"] = next_ / 10.0;
    return out.dump();
}

std::string Trial::total() const
{
    nlohmann::json out = all_.numbers();
    out["behind_events"] = behind_;
    out["behind_most_s"] = most_behind_;
    out["changes"] = changes_;
    if (live_)
        out["map_cells"] = live_->last().map_cells;
    return out.dump();
}
} // namespace live

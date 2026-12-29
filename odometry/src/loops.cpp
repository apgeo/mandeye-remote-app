#include "loops.h"

#include <array>
#include <ctime>
#include <sys/resource.h>

namespace live
{
using Eigen::Isometry3d;
using Eigen::Vector3d;

namespace
{
constexpr int WINDOW = 4; // so many places before the last one belong to what is seen now
constexpr int SIDE = 2; // so many on both sides of the earlier one

Around around(const std::vector<PlacePtr>& places, int from, int to, int middle)
{
    std::vector<PlacePtr> some;
    for (int i = std::max(0, from); i <= std::min<int>(to, static_cast<int>(places.size()) - 1); i++)
        if (places[i]->part == places[middle]->part) // or they may not fit each other
            some.push_back(places[i]);
    return Around(some, places[middle]->pose.translation());
}

//! The end of what is seen now against its beginning: the lidar's noise and the kind of walls set the limit, and what looks alike does not reach it.
std::optional<Same> own(const std::vector<PlacePtr>& places, int n)
{
    if (n < WINDOW || places[n - WINDOW]->part != places[n]->part)
        return std::nullopt;
    return same(around(places, n - 1, n, n), around(places, n - WINDOW, n - WINDOW + 1, n));
}

double tilt(const Eigen::Matrix3d& turn) // degrees
{
    return std::acos(std::clamp(turn(2, 2), -1.0, 1.0)) * 180 / M_PI;
}

//! Where the loop puts a place of its later visit, in the map as calculated.
Vector3d put(const Loop& loop, const std::vector<PlacePtr>& places, const Vector3d& p)
{
    return places[loop.before]->pose.translation() + loop.move * (p - places[loop.now]->pose.translation());
}
} // namespace

namespace
{
//! How much wall there is at which distance and height, the same however the scanner is turned.
using Shape = std::array<float, 8 * 6 * 3>;
Shape shape(const Place& p)
{
    static constexpr float FAR[] = { 1, 2, 3, 4, 6, 8, 11 }, HIGH[] = { -1, -0.3f, 0.3f, 1, 2.5f };
    Shape s{};
    for (const Wall& w : p.walls)
    {
        const Eigen::Vector3f at = w.at(), n = w.normal();
        const auto a = std::upper_bound(std::begin(FAR), std::end(FAR), std::hypot(at.x(), at.y())) - std::begin(FAR), b = std::upper_bound(std::begin(HIGH), std::end(HIGH), at.z()) - std::begin(HIGH);
        s[(a * 6 + b) * 3 + (n.z() > 0.7f ? 0 : n.z() < -0.7f ? 1 : 2)] += 1;
    }
    for (float& v : s)
        v = std::sqrt(v / std::max<size_t>(1, p.walls.size()));
    return s;
}
} // namespace

Look judge(const std::optional<Fit>& f, const std::optional<Same>& own, const Settings& s, bool earlier)
{
    if (!f)
        return { Look::No, "Too few walls in reach. Stand where more can be seen." };
    const auto l = [&](const char* name) { return s.number("loops", name); };
    const double share = (f->share + f->back) / 2, wide = earlier ? l("earlier_tilt_deg") : 0;
    const auto good = [&](const char* least, const char* most_through, const char* most_second, const char* most_tilt, const char* most_off, const char* hold, const char* own_off, const char* own_share)
    { return (!own || (f->off <= l(own_off) * own->off && share >= l(own_share) * own->share)) && share >= l(least) && f->through <= l(most_through) && f->second <= l(most_second) && f->tilt <= std::max(wide, l(most_tilt)) && f->off <= l(most_off) && f->hold >= l(hold); };
    if (own && good("sure_share", "sure_through", "sure_second", "sure_tilt_deg", "sure_off_m", "sure_hold", "sure_own_off", "sure_own_share"))
        return { Look::Sure, "" };
    const bool perhaps = good("perhaps_share", "perhaps_through", "perhaps_second", "perhaps_tilt_deg", "perhaps_off_m", "perhaps_hold", "perhaps_own_off", "perhaps_own_share");
    std::string why = "Not recognised. Go a few metres along the old way, in the middle of the passage, and check again.";
    if (f->hold < l("sure_hold"))
        why = "The walls here are too smooth. Check at a corner or a junction.";
    else if (share >= l("sure_share") && f->second > l("sure_second"))
        why = "This place looks like others. Check again a few metres farther on.";
    return { perhaps ? Look::Perhaps : Look::No, why };
}

Loops::Loops(const Settings& s)
    : settings_(s), on_(s.all()["loops"]["on"]), beside_(s.all()["loops"]["beside"]), least_(s.number("loops", "way_least_m")), drift_(s.number("loops", "drift_m")),
      drift_share_(s.number("loops", "drift_share")), pause_(s.number("loops", "pause_m")), again_(s.number("loops", "again_m")), agree_(s.number("loops", "agree_m")),
      offer_(s.number("loops", "offer_m")), most_(static_cast<size_t>(s.number("loops", "places_most"))), undo_(static_cast<size_t>(s.number("loops", "undo_most"))), maker_(s)
{
}

Loops::~Loops()
{
    stop_ = true;
    if (job_.valid())
        job_.wait();
}

void Loops::earlier(const std::vector<PlacePtr>& places)
{
    if (!on_ || places.empty() || !places_.empty())
        return;
    const Place& last = *places.back();
    for (const PlacePtr& p : places)
    {
        auto old = std::make_shared<Place>(*p);
        old->now -= last.now + 1000;
        old->walked -= last.walked;
        old->part = -1;
        places_.push_back(old);
    }
    old_ = static_cast<int>(places_.size());
    earlier_ = Earlier::Looking;
    said_ = "Comparing with the earlier map ...";
}

void Loops::add(const Step& step, int part, double now)
{
    if (!on_)
        return;
    add(maker_.add(step, part, now), now);
}

void Loops::add(PlacePtr p, double now)
{
    now_ = now;
    if (p)
    {
        if (places_.size() - old_ >= most_) // still needed to spread what is missing, but no longer to be searched
        {
            auto bare = std::make_shared<Place>(*p);
            bare->walls = {};
            p = bare;
        }
        places_.push_back(p);
        fresh_ = true;
    }
    if (job_.valid() && job_.wait_for(std::chrono::seconds(0)) == std::future_status::ready)
        take(job_.get(), now);
    if (!job_.valid())
        begin(now);
}

void Loops::check(bool start)
{
    check_ = start ? Check::Start : Check::Near;
    const bool none = static_cast<int>(places_.size()) == old_;
    check_since_ = none ? 0 : places_.back()->walked;
    said_ = "Looking around ...";
    fresh_ = true;
    if (!on_ || none)
    {
        check_ = Check::None;
        said_ = "There is no way yet.";
    }
}

std::vector<Loops::Candidate> Loops::candidates(int now, bool wide) const
{
    const Place& n = *places_[std::min<size_t>(now, places_.size() - 1)];
    std::vector<Candidate> out;
    if (check_ == Check::Start)
    {
        for (int j = old_; j <= old_ + 4 && j < now - 2 * SIDE; j += 2)
        {
            Candidate c{ j, {} };
            c.range.side_most = 5;
            out.push_back(c);
        }
        return out;
    }
    const Isometry3d here = straight().at(n.now) * n.pose;
    struct Near
    {
        int j;
        double apart, most;
    };
    std::vector<Near> near;
    for (int j = 0; j < static_cast<int>(places_.size()); j++)
    {
        const Place& p = *places_[j];
        const bool old = j < old_;
        const double way = n.walked - (old ? 0 : p.walked);
        if (old && earlier_ != Earlier::Found)
            continue;
        if (!old && way < least_)
            break;
        const double most = (drift_ + drift_share_ * (way + 100 * (n.part - std::max(0, p.part)))) * (wide ? 2 : 1), apart = (straight().at(p.now) * p.pose.translation() - here.translation()).norm();
        if (apart < most + 2 && !p.walls.empty())
            near.push_back({ j, apart, most });
    }
    std::stable_sort(near.begin(), near.end(), [](const Near& a, const Near& b) { return a.apart < b.apart; });
    for (const Near& k : near)
    {
        if (std::any_of(out.begin(), out.end(), [&](const Candidate& o) { return std::abs(o.before - k.j) < 5; }))
            continue;
        const Place& p = *places_[k.j];
        const Isometry3d a = straight().at(p.now), b = straight().at(n.now);
        const Eigen::Matrix3d turn = a.linear().transpose() * b.linear();
        Candidate c{ k.j, {} };
        c.range.at = a.linear().transpose() * (here.translation() - a * p.pose.translation());
        c.range.yaw = yaw_of(turn) * 180 / M_PI;
        c.range.level = k.j < old_ ? lean_ : level_of(turn);
        c.range.yaw_most = std::min(180.0, 6 + 10 * k.most);
        c.range.side_most = std::min(8.0, k.most + 0.5);
        c.range.height_most = std::min(4.0, 0.5 + k.most / 2);
        out.push_back(c);
        if (out.size() == 3)
            break;
    }
    return out;
}

void Loops::begin(double now)
{
    const bool looking = earlier_ == Earlier::Looking && check_ == Check::None;
    const int mine = static_cast<int>(places_.size()) - old_;
    if (looking ? now < next_ || (!fresh_ && (mine > 0 || now < first_look_)) : !fresh_ || mine < WINDOW + 1 || (check_ == Check::None && (now < next_ || (places_.back()->walked < quiet_until_ && !confirming()))))
        return;
    std::vector<PlacePtr> places = places_;
    if (check_ != Check::None || looking) // also what is around right now
        if (const PlacePtr p = maker_.look(); p && p->walls.size() >= 100)
            places.push_back(p);
    if (looking && static_cast<int>(places.size()) == old_)
        return;
    fresh_ = false;
    if (mine == 0) // standing before the start shows the same again and again
        first_look_ = 2 * now;
    std::vector<Candidate> c;
    if (!looking)
        c = candidates(static_cast<int>(places.size()) - 1, check_ == Check::Near);
    if (c.empty() && !looking)
    {
        if (check_ != Check::None)
        {
            said_ = check_ == Check::Start ? "The way is still too short." : "No earlier part of the way is near.";
            check_ = Check::None;
        }
        return;
    }
    if (beside_)
        job_ = std::async(std::launch::async, [this, places = std::move(places), c = std::move(c), old = old_]() mutable
                          {
#ifdef __linux__
                              setpriority(PRIO_PROCESS, 0, 10); // there it means this thread; the way itself comes first
#endif
                              return search(std::move(places), std::move(c), old, settings_, stop_);
                          });
    else
        take(search(std::move(places), std::move(c), old_, settings_, stop_), now);
}

Loops::Result Loops::search(std::vector<PlacePtr> places, std::vector<Candidate> candidates, int old, const Settings& s, const std::atomic<bool>& stop)
{
    timespec begun, ended;
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &begun);
    Result out;
    const int n = static_cast<int>(places.size()) - 1;
    const double agree = s.number("loops", "agree_m");
    const Around now = around(places, n - WINDOW, n, n);
    const std::optional<Same> self = own(places, n);
    const bool looking = candidates.empty();
    if (looking) // anywhere in the earlier map; where it looks alike, at its beginning and at its end
    {
        const Shape here = shape(*places[n]);
        std::vector<std::pair<float, int>> like;
        for (int j = 0; j < old; j++)
        {
            const Shape there = shape(*places[j]);
            float sum = j == 0 || j == old - 1 ? 1 : 0;
            for (size_t k = 0; k < here.size(); k++)
                sum += here[k] * there[k];
            like.emplace_back(-sum, j);
        }
        std::sort(like.begin(), like.end());
        for (const auto& [sum, j] : like)
            if (std::none_of(candidates.begin(), candidates.end(), [j = j](const Candidate& o) { return std::abs(o.before - j) < 3; }))
                if (candidates.push_back({ j, {} }); candidates.size() >= 12)
                    break;
    }
    double best = -1;
    for (const Candidate& c : candidates)
    {
        const auto f = fit(now, around(places, c.before - SIDE, c.before + SIDE, c.before), c.range, stop);
        if (stop)
            return out;
        const Look look = judge(f, self, s, looking);
        const double sure = f ? (f->share + f->back) / 2 * (1 - f->second) : 0;
        if (sure > best)
            best = sure, out.why = look.why;
        if (look.how != Look::No)
            out.hits.push_back({ { n, c.before, f->move, sure }, look });
    }
    std::stable_sort(out.hits.begin(), out.hits.end(), [](const Hit& a, const Hit& b) { return a.look.how != b.look.how ? a.look.how > b.look.how : a.loop.sure > b.loop.sure; });
    if (out.hits.size() > 1)
    {
        // as good somewhere else?
        Hit& first = out.hits.front();
        const Vector3d here = put(first.loop, places, places[n]->pose.translation());
        for (const Hit& h : out.hits)
            if ((put(h.loop, places, places[n]->pose.translation()) - here).norm() > 1 && h.loop.sure > 0.6 * first.loop.sure)
                first.look.how = Look::Perhaps;
        out.hits.resize(1);
    }
    // Who came back along the old way has seen more of it: what was around some metres ago must fit there, too.
    for (Hit& h : out.hits)
        for (int other = n - WINDOW - 1; other > n - 3 * WINDOW && other >= 0 && !h.twice; other -= 2)
        {
            if (places[other]->part != places[n]->part)
                break;
            const Vector3d there = put(h.loop, places, places[other]->pose.translation());
            int near = -1;
            double apart = 3;
            for (int j = 0; j < other - 3 * WINDOW; j++)
                if (const double d = (places[j]->pose.translation() - there).norm(); d < apart && places[j]->part == places[h.loop.before]->part)
                    apart = d, near = j;
            if (near < 0)
                continue;
            Range r;
            r.at = there - places[near]->pose.translation();
            r.yaw = yaw_of(h.loop.move.linear()) * 180 / M_PI, r.yaw_most = 12;
            if (h.loop.before < old)
                r.level = level_of(h.loop.move.linear()); // now it is known
            r.side_most = 2.5, r.height_most = 2;
            const auto f = fit(around(places, other - WINDOW, other, other), around(places, near - SIDE, near + SIDE, near), r, stop);
            const Look look = judge(f, own(places, other), s);
            if (look.how == Look::No)
                continue;
            const bool same = (f->move.translation() - r.at).norm() < agree && std::abs(std::remainder(yaw_of(f->move.linear()) - yaw_of(h.loop.move.linear()), 2 * M_PI)) < 0.03;
            h.twice = same;
            if (!same && look.how == Look::Sure)
            {
                h.look = { Look::No, "This place looks like others. Check again a few metres farther on." };
                out.why = h.look.why;
                break;
            }
        }
    std::erase_if(out.hits, [](const Hit& h) { return h.look.how == Look::No; });
    clock_gettime(CLOCK_THREAD_CPUTIME_ID, &ended);
    out.seconds = (ended.tv_sec - begun.tv_sec) + (ended.tv_nsec - begun.tv_nsec) * 1e-9;
    return out;
}

void Loops::take(Result&& result, double now)
{
    searched_ += result.seconds;
    if (beside_)
        next_ = now + (earlier_ == Earlier::Looking ? 1 : 3) * result.seconds; // a quarter of one core at most; half of it in the first metres
    if (static_cast<int>(places_.size()) == old_) // only the place that is still growing: too little to be sure
    {
        said_ = result.hits.empty() ? "Not recognised here yet. That may come while walking." : "This looks right. Walk on, to be sure.";
        return;
    }
    if (earlier_ == Earlier::Found && check_ == Check::None && !confirm(result))
        return; // these looks were at the wrong map
    const bool looking = earlier_ == Earlier::Looking && check_ == Check::None;
    const double walked = places_.back()->walked;
    bool done = false;
    for (Hit& h : result.hits)
    {
        const int last = static_cast<int>(places_.size()) - 1;
        if (h.loop.now > last) // the place that is still growing
        {
            const Isometry3d raw = Eigen::Translation3d(places_[h.loop.before]->pose.translation()) * h.loop.move * Eigen::Translation3d(-maker_.look()->pose.translation());
            h.loop.now = last;
            h.loop.move.translation() = raw * places_[last]->pose.translation() - places_[h.loop.before]->pose.translation();
        }
        std::erase_if(perhaps_, [&](const Hit& o) { return h.loop.now - o.loop.now > 3 * WINDOW; });
        int agree = h.twice, sure = h.look.how == Look::Sure;
        for (const Hit& o : perhaps_)
        {
            const Vector3d p = places_[h.loop.now]->pose.translation();
            if (h.loop.now - o.loop.now < WINDOW - 1 || (put(h.loop, places_, p) - put(o.loop, places_, p)).norm() > agree_ ||
                std::abs(std::remainder(yaw_of(h.loop.move.linear()) - yaw_of(o.loop.move.linear()), 2 * M_PI)) > 0.03 ||
                tilt(h.loop.move.linear() * o.loop.move.linear().transpose()) > settings_.number("loops", "perhaps_tilt_deg"))
                continue;
            agree++, sure += o.look.how == Look::Sure;
        }
        // a lean that is more than usual asks for more: what only looks alike leans in any way
        const int needed = h.loop.before < old_ && earlier_ == Earlier::Looking && tilt(h.loop.move.linear()) > settings_.number("loops", "sure_tilt_deg") ? 2 : 1;
        if (agree >= needed && sure >= needed)
        {
            if (h.loop.before < old_ && earlier_ == Earlier::Looking)
                recognised(h.loop);
            else
                close(h);
            done = true;
        }
        else
            perhaps_.push_back(h);
    }
    if (looking && !done)
    {
        if (walked > settings_.number("loops", "earlier_give_up_m"))
        {
            earlier_ = Earlier::Not;
            said_ = "The earlier map was not recognised here. This is a new map.";
        }
        else
            said_ = result.hits.empty() ? "Not recognised yet. Walk on along the old way." : "This looks right. Walk on a few metres, to be sure.";
    }
    if (check_ == Check::None || done)
        return;
    if (!result.hits.empty() && walked - check_since_ < 10)
        said_ = "This looks right. Walk on a few metres, to be sure.";
    else
    {
        said_ = result.why.empty() ? "Not sure enough. Go a few metres along the old way and check again." : result.why;
        check_ = Check::None;
    }
}

void Loops::recognised(const Loop& loop)
{
    loops_.push_back(loop);
    perhaps_.clear();
    Straight base(places_, loops_, settings_, old_);
    versions_ = { { now_, base } }; // nothing to undo: without it there is no common map
    show(base);
    earlier_ = Earlier::Found;
    recognised_at_ = places_.back()->walked;
    lean_ = level_of(loop.move.linear());
    against_ = 0;
    remade_ = true;
    said_ = "Recognised. The way goes on in the earlier map.";
}

//! In the first metres after it was recognised every look counts for or against it.
bool Loops::confirm(const Result& result)
{
    if (!confirming())
        return true;
    const double since = places_.back()->walked - recognised_at_;
    if (result.hits.empty())
    {
        const Vector3d here = straight().at(places_.back()->now) * places_.back()->pose.translation();
        const bool there = std::any_of(places_.begin(), places_.begin() + old_, [&](const PlacePtr& p) { return (p->pose.translation() - here).norm() < 1; });
        against_ += there;
    }
    else if (const Loop& l = result.hits.front().loop; l.before < old_)
    {
        const bool fits = apart(l) <= 0.5 + 0.05 * since;
        against_ = fits ? 0 : against_ + 2;
        if (fits)
            lean_ = level_of(l.move.linear());
    }
    if (against_ < 4)
        return true;
    loops_.clear();
    perhaps_.clear();
    versions_ = { { now_, {} } };
    show({});
    gap_ = 0;
    earlier_ = Earlier::Not;
    remade_ = true;
    said_ = "The earlier map does not fit after all. This is a new map.";
    return false;
}

void Loops::show(const Straight& straight)
{
    shown_.back().second = shown_.back().second.during(shown_.back().first, now_);
    shown_.emplace_back(now_, straight);
}

double Loops::apart(const Loop& l) const
{
    const Vector3d p = places_[l.now]->pose.translation();
    return (straight().at(places_[l.now]->now) * p - straight().at(places_[l.before]->now) * put(l, places_, p)).norm();
}

void Loops::close(const Hit& hit)
{
    loops_.push_back(hit.loop);
    if (hit.loop.before < old_)
        lean_ = level_of(hit.loop.move.linear());
    perhaps_.clear();
    const double walked = places_[hit.loop.now]->walked, gap = apart(hit.loop);
    gap_ = gap >= offer_ ? gap : 0;
    quiet_until_ = walked + pause_;
    if (check_ != Check::None || walked - told_at_ >= again_ || gap > told_gap_ + 0.3)
        closed_ = gap, told_at_ = walked, told_gap_ = gap;
    check_ = Check::None;
    said_ = "";
}

bool Loops::straighten()
{
    if (loops_.empty())
        return false;
    Straight next(places_, loops_, settings_, old_);
    if (next.nothing())
        return false;
    show(next);
    versions_.emplace_back(now_, std::move(next));
    if (versions_.size() > undo_ + 1)
        versions_.erase(versions_.begin() + 1);
    gap_ = 0, told_gap_ = 0;
    return true;
}

bool Loops::undo()
{
    if (versions_.size() < 2)
        return false;
    versions_.pop_back();
    show(versions_.back().second);
    gap_ = loops_.empty() ? 0 : apart(loops_.back());
    if (gap_ < offer_)
        gap_ = 0;
    return true;
}

Vector3d Loops::moved(double now, const Vector3d& place) const
{
    auto then = shown_.begin();
    for (auto it = shown_.begin(); it != shown_.end() && it->first < now; ++it) // at the same moment it was not straightened yet
        then = it;
    return straight().at(now) * (then->second.at(now).inverse() * place);
}
} // namespace live

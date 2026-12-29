#include "automatic.h"

#include <algorithm>

namespace live
{
Automatic::Automatic(const Settings& s)
{
    const auto v = [&](const char* name) { return s.number("automatic", name); };
    fixed_ = s.text("quality") != "automatic";
    if (fixed_)
        names_ = { s.text("quality") };
    else
    {
        const auto& all = Settings::presets();
        names_.assign(std::find(all.begin(), all.end(), s.all()["automatic"]["best"].get<std::string>()), all.end());
        const auto start = std::find(names_.begin(), names_.end(), s.first_preset());
        at_ = start == names_.end() ? 0 : start - names_.begin();
    }
    behind_ = v("behind_s"), down_ = v("load_down"), up_ = v("load_up"), wait_down_ = v("wait_down_s");
    wait_up_ = wait_up_first_ = v("wait_up_s"), wait_up_most_ = v("wait_up_most_s"), heat_down_ = v("heat_down"), heat_up_ = v("heat_up");
}

bool Automatic::change(size_t to, const char* reason, double now)
{
    at_ = to;
    reason_ = reason;
    changed_ = now;
    busy_since_ = free_since_ = -1;
    load_ = -1;
    return true;
}

bool Automatic::add(double now, double load, double waiting, int heat)
{
    if (fixed_)
        return false;
    load_ = load_ < 0 ? load : load_ + (load - load_) * 0.05; // over about 2 s
    const bool hot = heat >= heat_down_;
    // While catching up after a WiFi gap much is waiting too, and the load tells whether that is a reason to worry.
    const bool busy = load_ > down_ || (waiting > behind_ && load_ > up_);
    if (!busy && !hot)
        busy_since_ = -1;
    else if (busy_since_ < 0)
        busy_since_ = now;
    if (busy_since_ >= 0 && now - busy_since_ >= wait_down_)
    {
        if (at_ + 1 >= names_.size())
            return false;
        // The better preset did not last: wait longer before the next attempt, or it goes up and down for hours.
        if (now - went_up_ < 2 * wait_up_)
            wait_up_ = std::min(2 * wait_up_, wait_up_most_);
        else
            wait_up_ = wait_up_first_;
        return change(at_ + 1, hot ? "heat" : "behind", now);
    }
    if (load_ < up_ && waiting < behind_ / 2 && heat <= heat_up_)
    {
        if (free_since_ < 0)
            free_since_ = now;
    }
    else
        free_since_ = -1;
    if (at_ > 0 && free_since_ >= 0 && now - free_since_ >= wait_up_)
    {
        went_up_ = now;
        return change(at_ - 1, "room", now);
    }
    return false;
}
} // namespace live

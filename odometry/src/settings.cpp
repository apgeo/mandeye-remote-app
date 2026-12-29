#include "settings.h"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace live
{
namespace
{
// Checked with real recordings, see "Limits checked with real recordings" in docs/live-odometry.md. Names ending in _m, _s, _mps, _dps carry their unit. "share" is 0 to 1.
const char* const DEFAULTS = R"({
  "version": 1,
  "where": "scanner",
  "quality": "automatic",
  "presets": {
    "precise":  { "thin_m": 0.10, "grid_near_m": 0.15, "grid_far_m": 0.5, "repetitions": 30, "good_enough": 1e-5,
                  "wide_from": 7800, "wide_points": 10000, "wide_near_m": 0.6, "wide_far_m": 1.0 },
    "balanced": { "thin_m": 0.10, "grid_near_m": 0.2, "grid_far_m": 0.5, "repetitions": 15, "good_enough": 1e-4,
                  "wide_from": 7800, "wide_points": 6000, "wide_near_m": 0.6, "wide_far_m": 1.0 },
    "fast":     { "thin_m": 0.20, "grid_near_m": 0.2, "grid_far_m": 0.5, "repetitions": 15, "good_enough": 1e-4,
                  "wide_from": 5000, "wide_points": 3000, "wide_near_m": 1.0, "wide_far_m": 2.0 }
  },
  "automatic": {
    "start": "balanced", "best": "precise",
    "behind_s": 3, "load_down": 0.8, "load_up": 0.35, "wait_down_s": 5, "wait_up_s": 60, "wait_up_most_s": 900,
    "heat_down": 3, "heat_up": 1
  },
  "calculation": {
    "threads": 1, "time_limit_s": 0.25, "samples_per_chunk": 20, "points_least": 100, "near_m": 0.3, "far_m": 70,
    "settle_s": 3, "level_s": 2, "rest_dps": 3, "gyro_error_most_dps": 20, "correct_gyro": true,
    "map_radius_m": 40, "map_cells_most": 400000, "map_clean_every_m": 5, "recent_points": 1000000, "recent_grid_m": 0.05,
    "wide_load": 0.9, "wide_after_s": 0.5, "narrow_after_s": 2, "bridge_s": 0.5, "new_part_after_s": 1.5, "new_part_unmatched_s": 1.5,
    "move_sigma_m": 0.0005, "turn_sigma_deg": 0.01, "damping": 10, "tilt_gain": 0.5
  },
  "rest": { "within_s": 1, "spread_dps": 5, "shake_g": 0.05, "creep_m": 0.03, "creep_deg": 2, "enough_s": 3, "again_s": 12, "hints": true },
  "loops": {
    "on": true, "beside": true, "automatic": false,
    "place_every_m": 1, "wall_m": 0.25, "reach_m": 15, "places_most": 3000,
    "way_least_m": 20, "drift_m": 1.5, "drift_share": 0.05, "agree_m": 0.25, "pause_m": 5, "again_m": 30, "offer_m": 0.1,
    "earlier_give_up_m": 20, "earlier_confirm_m": 15, "earlier_tilt_deg": 5, "undo_most": 5,
    "error_m": 0.01, "error_up_m": 0.01, "error_deg": 0.1,
    "sure_share": 0.35, "sure_through": 0.25, "sure_second": 0.55, "sure_tilt_deg": 1, "sure_off_m": 0.025, "sure_hold": 0.05, "sure_own_off": 1.4, "sure_own_share": 0.7,
    "perhaps_share": 0.28, "perhaps_through": 0.3, "perhaps_second": 0.8, "perhaps_tilt_deg": 1.5, "perhaps_off_m": 0.03, "perhaps_hold": 0.03, "perhaps_own_off": 1.8, "perhaps_own_share": 0.6
  },
  "stream": { "retry_s": 1.5, "silent_s": 6, "waiting_most_s": 130, "linger_s": 120 },
  "shown": { "grid_m": 0.08, "points_most": 4000000, "earlier_grid_m": 0.15 },
  "maps": { "keep": 10, "megabytes": 100 },
  "checks": {
    "lost":      { "on": true, "speed_mps": 4, "matched_share": 0.1,
                   "min_s": 0, "clear_s": 1, "repeat_s": 20, "show": true, "sound": true, "vibrate": true, "notify": true },
    "weak":      { "on": true, "matched_share": 0.35, "off_wall_m": 0.03, "grace_s": 3, "grace_m": 0.5,
                   "min_s": 1, "clear_s": 2, "repeat_s": 30, "show": true, "sound": true, "vibrate": false, "notify": false },
    "direction": { "on": true, "hold": 0.045,
                   "min_s": 1.5, "clear_s": 2, "repeat_s": 60, "show": true, "sound": false, "vibrate": false, "notify": false },
    "turn":      { "on": true, "turn_dps": 120,
                   "min_s": 0.3, "clear_s": 2, "repeat_s": 20, "show": true, "sound": true, "vibrate": false, "notify": false },
    "covered":   { "on": true, "near_m": 0.3, "near_share": 0.5, "empty_share": 0.85,
                   "min_s": 1.5, "clear_s": 2, "repeat_s": 20, "show": true, "sound": true, "vibrate": false, "notify": false },
    "gap":       { "on": true, "gap_s": 0.3, "missed_packets": 50,
                   "min_s": 0, "clear_s": 5, "repeat_s": 60, "show": true, "sound": true, "vibrate": true, "notify": true },
    "stopped":   { "on": true,
                   "min_s": 10, "clear_s": 1, "repeat_s": 120, "show": true, "sound": true, "vibrate": true, "notify": true },
    "clock":     { "on": true, "jump_s": 600,
                   "min_s": 0, "clear_s": 5, "repeat_s": 60, "show": true, "sound": true, "vibrate": true, "notify": true },
    "walls":     { "on": true, "apart_m": 0.1, "apart_most_m": 1.5, "grid_m": 0.2, "not_seen_for_s": 30, "window_s": 6, "votes_least": 60,
                   "cells_most": 300000,
                   "min_s": 1, "clear_s": 5, "repeat_s": 60, "show": true, "sound": true, "vibrate": false, "notify": false },
    "tilt":      { "on": true, "tilt_deg": 3, "window_s": 8,
                   "min_s": 2, "clear_s": 2, "repeat_s": 60, "show": true, "sound": true, "vibrate": true, "notify": true },
    "methods":   { "on": true, "window_s": 15, "apart_m": 0.4, "apart_share": 0.05,
                   "min_s": 2, "clear_s": 5, "repeat_s": 60, "show": true, "sound": true, "vibrate": false, "notify": false },
    "loop":      { "on": true, "clear_s": 15, "show": true, "sound": false, "vibrate": false, "notify": false },
    "behind":    { "on": true, "behind_s": 20,
                   "min_s": 2, "clear_s": 5, "repeat_s": 120, "show": true, "sound": false, "vibrate": false, "notify": false }
  },
  "trial": { "minutes": 30, "race_s": 60, "paced": "balanced", "slice_s": 15 }
})";

struct Limits
{
    const char* name;
    double low, high;
};
// Every number needs an entry (the tests look). Wide enough to try things out; outside, the calculation cannot work, never ends,
// says nothing or without pause, or the phone runs out of memory.
const Limits LIMITS[] = {
    { "version", 1, 1 },
    // presets
    { "thin_m", 0.01, 1 }, { "grid_near_m", 0.05, 2 }, { "grid_far_m", 0.1, 5 }, { "repetitions", 1, 1000 }, { "good_enough", 1e-12, 1 },
    { "wide_from", 0, 1000000 }, { "wide_points", 1000, 1000000 }, { "wide_near_m", 0.05, 5 }, { "wide_far_m", 0.1, 10 }, { "wide_load", 0, 5 }, { "wide_after_s", 0, 3600 }, { "narrow_after_s", 0, 3600 },
    // automatic
    { "load_down", 0.05, 5 }, { "load_up", 0.01, 5 }, { "wait_down_s", 0.5, 600 }, { "wait_up_s", 1, 3600 }, { "wait_up_most_s", 1, 36000 },
    { "heat_down", 1, 7 }, { "heat_up", 0, 6 },
    // calculation
    { "threads", 1, 16 }, { "time_limit_s", 0.01, 10 }, { "samples_per_chunk", 5, 32 }, { "points_least", 20, 5000 }, { "near_m", 0, 10 }, { "far_m", 1, 130 },
    { "settle_s", 0, 60 }, { "level_s", 0, 60 }, { "rest_dps", 0, 100 }, { "gyro_error_most_dps", 0, 200 }, { "map_radius_m", 5, 200 }, { "map_cells_most", 10000, 2000000 }, { "map_clean_every_m", 0.5, 100 },
    { "recent_points", 0, 5000000 }, { "recent_grid_m", 0.01, 1 }, { "bridge_s", 0.05, 5 }, { "new_part_after_s", 0.1, 10 },
    { "new_part_unmatched_s", 0.1, 60 }, { "move_sigma_m", 1e-6, 1 }, { "turn_sigma_deg", 1e-6, 10 }, { "damping", 1, 1000 }, { "tilt_gain", 0, 10 },
    // rest
    { "within_s", 0.3, 10 }, { "spread_dps", 0.1, 100 }, { "shake_g", 0.001, 1 }, { "creep_m", 0.005, 1 }, { "creep_deg", 0.1, 45 }, { "enough_s", 0.5, 60 }, { "again_s", 1, 120 },
    // loops
    { "place_every_m", 0.2, 20 }, { "wall_m", 0.1, 2 }, { "reach_m", 3, 100 }, { "places_most", 50, 20000 }, { "way_least_m", 5, 1000 }, { "drift_m", 0.2, 10 }, { "drift_share", 0, 0.5 },
    { "agree_m", 0.02, 2 }, { "pause_m", 1, 1000 }, { "again_m", 0, 10000 }, { "offer_m", 0, 10 }, { "earlier_give_up_m", 2, 1000 }, { "earlier_confirm_m", 0, 1000 }, { "earlier_tilt_deg", 0.1, 45 }, { "undo_most", 1, 100 }, { "error_m", 1e-4, 1 }, { "error_up_m", 1e-4, 1 }, { "error_deg", 1e-4, 10 },
    { "sure_share", 0, 1 }, { "sure_through", 0, 1 }, { "sure_second", 0, 1 }, { "sure_tilt_deg", 0.1, 90 }, { "sure_off_m", 0.001, 0.08 }, { "sure_hold", 0, 0.34 }, { "sure_own_off", 0.5, 100 }, { "sure_own_share", 0, 2 },
    { "perhaps_share", 0, 1 }, { "perhaps_through", 0, 1 }, { "perhaps_second", 0, 1 }, { "perhaps_tilt_deg", 0.1, 90 }, { "perhaps_off_m", 0.001, 0.08 }, { "perhaps_hold", 0, 0.34 }, { "perhaps_own_off", 0.5, 100 }, { "perhaps_own_share", 0, 2 },
    // stream, shown
    { "retry_s", 0.2, 60 }, { "silent_s", 1, 60 }, { "waiting_most_s", 5, 300 }, { "linger_s", 0, 7200 }, { "grid_m", 0.02, 2 }, { "points_most", 1000, 8000000 }, { "earlier_grid_m", 0.05, 5 }, { "keep", 0, 1000 }, { "megabytes", 1, 10000 },
    // checks
    { "min_s", 0, 60 }, { "clear_s", 0, 60 }, { "repeat_s", 5, 3600 }, { "speed_mps", 0.5, 50 }, { "matched_share", 0, 1 }, { "off_wall_m", 0.01, 2 },
    { "grace_s", 0, 60 }, { "grace_m", 0, 20 }, { "hold", 0, 0.34 }, { "turn_dps", 10, 5000 }, { "near_share", 0, 1 }, { "empty_share", 0, 1 }, { "gap_s", 0.02, 60 },
    { "missed_packets", 1, 65535 }, { "jump_s", 5, 1e9 }, { "apart_m", 0.02, 100 }, { "apart_most_m", 0.1, 10 }, { "not_seen_for_s", 5, 600 },
    { "window_s", 1, 300 }, { "votes_least", 5, 10000 }, { "cells_most", 1000, 2000000 }, { "apart_share", 0, 1 }, { "tilt_deg", 0.5, 90 }, { "behind_s", 0.5, 600 },
    // trial
    { "minutes", 0, 600 }, { "race_s", 0, 600 }, { "slice_s", 1, 60 },
};

[[noreturn]] void wrong(const std::string& where, const std::string& what)
{
    throw std::runtime_error(where + ": " + what);
}

void merge(nlohmann::json& into, const nlohmann::json& from, const std::string& where)
{
    if (!from.is_object())
        wrong(where.empty() ? "settings" : where, "must be a group in { }");
    for (const auto& [name, value] : from.items())
    {
        const std::string here = where.empty() ? name : where + "." + name;
        if (!into.contains(name))
            wrong(here, "is not known");
        nlohmann::json& old = into[name];
        if (old.is_object())
            merge(old, value, here);
        else if (old.is_number())
        {
            if (!value.is_number())
                wrong(here, "must be a number");
            const Limits* l = std::find_if(std::begin(LIMITS), std::end(LIMITS), [&](const Limits& one) { return name == one.name; });
            if (l == std::end(LIMITS))
                wrong(here, "has no limits in settings.cpp");
            const double v = value.get<double>();
            if (!(v >= l->low && v <= l->high))
                wrong(here, "must be between " + nlohmann::json(l->low).dump() + " and " + nlohmann::json(l->high).dump());
            old = value;
        }
        else if (old.type() != value.type())
            wrong(here, old.is_boolean() ? "must be true or false" : "must be a text");
        else
            old = value;
    }
}

void one_of(const nlohmann::json& value, const std::string& where, const std::vector<std::string>& allowed)
{
    std::string list;
    for (const std::string& a : allowed)
    {
        if (value == a)
            return;
        list += (list.empty() ? "" : ", ") + a;
    }
    wrong(where, "must be one of " + list);
}
} // namespace

const std::vector<std::string>& Settings::presets()
{
    static const std::vector<std::string> names{ "precise", "balanced", "fast" };
    return names;
}

Settings::Settings(const std::string& text) : all_(nlohmann::json::parse(DEFAULTS))
{
    if (!text.empty())
    {
        const nlohmann::json given = nlohmann::json::parse(text, nullptr, false);
        if (given.is_discarded())
            wrong("settings", "this is not JSON. Check commas and brackets");
        merge(all_, given, "");
    }
    if (all_["version"] != 1)
        wrong("version", "only 1 is known");
    const auto less = [&](const char* group, const char* one, const char* other)
    {
        const nlohmann::json& g = all_[nlohmann::json::json_pointer(group)];
        if (!(g[one].get<double>() < g[other].get<double>()))
        {
            std::string where = std::string(group).substr(1) + "." + one;
            std::replace(where.begin(), where.end(), '/', '.');
            wrong(where, "must be less than " + std::string(other) + ", which is " + g[other].dump());
        }
    };
    less("/calculation", "near_m", "far_m");
    less("/automatic", "load_up", "load_down");
    less("/automatic", "heat_up", "heat_down");
    const nlohmann::json& walls = all_["checks"]["walls"];
    if (walls["apart_most_m"].get<double>() > 50 * walls["grid_m"].get<double>()) // that many places are looked at for every point
        wrong("checks.walls.apart_most_m", "must be at most 50 times grid_m, which is " + walls["grid_m"].dump());
    // Nothing may be compared with itself, and the places must fit into the memory of a phone: each has up to about (reach / wall)^2 walls of 9 bytes.
    const nlohmann::json& loops = all_["loops"];
    const auto number_of = [&](const char* name) { return loops[name].get<double>(); };
    if (number_of("way_least_m") < 8 * number_of("place_every_m"))
        wrong("loops.way_least_m", "must be at least 8 times place_every_m, which is " + loops["place_every_m"].dump());
    const double walls_each = std::pow(number_of("reach_m") / number_of("wall_m"), 2);
    if (walls_each > 40000)
        wrong("loops.wall_m", "must be at least a 200th of reach_m, which is " + loops["reach_m"].dump());
    if (walls_each * number_of("places_most") > 4e7)
        wrong("loops.places_most", "must be at most " + std::to_string(static_cast<int>(4e7 / walls_each)) + " with this reach_m and wall_m");
    one_of(all_["where"], "where", { "phone", "scanner", "both" });
    std::vector<std::string> names = presets();
    one_of(all_["automatic"]["start"], "automatic.start", names);
    one_of(all_["automatic"]["best"], "automatic.best", names);
    names.push_back("automatic");
    one_of(all_["quality"], "quality", names);
    one_of(all_["trial"]["paced"], "trial.paced", names);
}

Preset Settings::preset(const std::string& name) const
{
    const auto& p = all_.at("presets").at(name);
    return { p.at("thin_m"), p.at("grid_near_m"), p.at("grid_far_m"), static_cast<int>(p.at("repetitions").get<double>()), p.at("good_enough"),
             static_cast<int>(p.at("wide_from").get<double>()), static_cast<int>(p.at("wide_points").get<double>()), p.at("wide_near_m"), p.at("wide_far_m") };
}

double Settings::finest_thinning() const
{
    if (text("quality") != "automatic")
        return preset(text("quality")).thin_m;
    double finest = 1;
    const auto& names = presets();
    for (auto it = std::find(names.begin(), names.end(), all_["automatic"]["best"].get<std::string>()); it != names.end(); ++it)
        finest = std::min(finest, preset(*it).thin_m);
    return finest;
}

std::string Settings::first_preset() const
{
    const std::string quality = text("quality");
    return quality == "automatic" ? all_["automatic"]["start"].get<std::string>() : quality;
}
} // namespace live

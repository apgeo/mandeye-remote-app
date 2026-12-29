// Every value that may need tuning. They live in one JSON text, so that they can be changed without a new build.
#pragma once
#include <nlohmann/json.hpp>
#include <string>
#include <vector>

namespace live
{
struct Preset
{
    double thin_m, grid_near_m, grid_far_m;
    int repetitions;
    double good_enough;
    // The same for a large room, where thinning leaves nearly all points: fewer of them, and larger cells, or a cell would have too few.
    // Such a room begins where a chunk has more than wide_from points after thinning and the calculation cannot keep up, and ends with a quarter less points.
    int wide_from, wide_points;
    double wide_near_m, wide_far_m;
};

class Settings
{
public:
    //! @param text changes to the defaults, also partial; empty: none. Throws std::runtime_error with a plain message for
    //! unknown names, wrong kinds and values outside their limits.
    explicit Settings(const std::string& text = "");

    const nlohmann::json& all() const { return all_; }
    //! number("calculation", "near_m")
    double number(const char* group, const char* name) const { return all_.at(group).at(name).get<double>(); }
    double check(const char* kind, const char* name) const { return all_.at("checks").at(kind).at(name).get<double>(); }
    std::string text(const char* name) const { return all_.at(name).get<std::string>(); }
    Preset preset(const std::string& name) const;
    //! From exact to fast; "automatic" moves along it.
    static const std::vector<std::string>& presets();
    //! What the scanner has to send so that every preset in use can be served.
    double finest_thinning() const;
    //! The first preset to use: the chosen one, or where "automatic" begins.
    std::string first_preset() const;
    bool is_automatic() const { return text("quality") == "automatic"; }

private:
    nlohmann::json all_;
};
} // namespace live

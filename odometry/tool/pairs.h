#pragma once
#include "settings.h"

#include <string>
#include <vector>

//! Tries to find every place of these maps (see --places) from every other place. @param table CSV with one line for each pair; no coordinates
int pairs(const std::vector<std::string>& files, const live::Settings& settings, const std::string& table, int jobs, int every);
//! Bends the way of such a map, looks for loops as while walking, and straightens it. @param turn degrees in 100 m  @param up m in 100 m  @param wave degrees to and fro
int drift(const std::string& file, const live::Settings& settings, double turn, double up, double wave);
//! The first map is the earlier one. Begins in the others at every place in turn and looks whether that is recognised. One map only: begins where it comes back to itself.
//! @param tilt degrees, by which the others are tilted  @param aside m, how far to the side of the first they really began, as in simulator/make_replay.py
int again(const std::vector<std::string>& files, const live::Settings& settings, int every, double tilt, double aside);

// HDMapping's batch function mentions its run report. The live odometry never makes one: these bodies only satisfy the linker.
#include "run_report.h"

RunReport::Scope::Scope(RunReport* r, Stage) : report(r), exceptions(0) {}
RunReport::Scope::~Scope() = default;
void RunReport::pause(bool) {}
void RunReport::fail(const std::string&) {}
void RunReport::spillSize(std::uint64_t, bool) {}
RunReport::~RunReport() = default;

#include <cstring>

#include "test_harness.h"

// Usage: firered_vad_unit_tests [name-substring]
int main(int argc, char** argv) {
  const char* filter = argc > 1 ? argv[1] : nullptr;
  int run = 0, failed_tests = 0;
  for (const auto& t : testing::registry()) {
    if (filter && !strstr(t.name, filter)) continue;
    int before = testing::failures();
    t.fn();
    ++run;
    bool ok = testing::failures() == before;
    if (!ok) ++failed_tests;
    printf("[%s] %s\n", ok ? "  OK  " : "FAILED", t.name);
  }
  printf("%d tests, %d failed\n", run, failed_tests);
  return (run == 0 || failed_tests) ? 1 : 0;
}

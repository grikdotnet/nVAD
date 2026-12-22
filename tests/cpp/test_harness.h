// Minimal unit test harness: no external dependencies.
// TEST(name) registers a test; CHECK* macros record failures and continue.
#ifndef FIRERED_TEST_HARNESS_H_
#define FIRERED_TEST_HARNESS_H_

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

namespace testing {

struct TestCase {
  const char* name;
  void (*fn)();
};

inline std::vector<TestCase>& registry() {
  static std::vector<TestCase> tests;
  return tests;
}

inline int& failures() {
  static int count = 0;
  return count;
}

struct Registrar {
  Registrar(const char* name, void (*fn)()) { registry().push_back({name, fn}); }
};

// Directory for temporary files written by tests.
inline std::string temp_dir() {
  const char* dir = getenv("TMPDIR");
#ifdef _WIN32
  if (!dir || !*dir) dir = getenv("TEMP");
#endif
  std::string d = (dir && *dir) ? dir : "/tmp";
  if (d.back() != '/') d += '/';
  return d;
}

}  // namespace testing

#define TEST(name)                                              \
  static void test_##name();                                    \
  static testing::Registrar registrar_##name(#name, test_##name); \
  static void test_##name()

#define CHECK(cond)                                                      \
  do {                                                                   \
    if (!(cond)) {                                                       \
      fprintf(stderr, "  %s:%d: CHECK(%s) failed\n", __FILE__, __LINE__, \
              #cond);                                                    \
      ++testing::failures();                                             \
    }                                                                    \
  } while (0)

#define CHECK_EQ(a, b)                                                     \
  do {                                                                     \
    auto va_ = (a);                                                        \
    auto vb_ = (b);                                                        \
    if (!(va_ == vb_)) {                                                   \
      fprintf(stderr, "  %s:%d: CHECK_EQ(%s, %s) failed: %g vs %g\n",      \
              __FILE__, __LINE__, #a, #b, (double)va_, (double)vb_);       \
      ++testing::failures();                                               \
    }                                                                      \
  } while (0)

#define CHECK_NEAR(a, b, tol)                                                  \
  do {                                                                         \
    double va_ = (a);                                                          \
    double vb_ = (b);                                                          \
    if (!(std::fabs(va_ - vb_) <= (tol))) {                                    \
      fprintf(stderr, "  %s:%d: CHECK_NEAR(%s, %s, %s) failed: %.9g vs %.9g\n", \
              __FILE__, __LINE__, #a, #b, #tol, va_, vb_);                     \
      ++testing::failures();                                                   \
    }                                                                          \
  } while (0)

#endif  // FIRERED_TEST_HARNESS_H_

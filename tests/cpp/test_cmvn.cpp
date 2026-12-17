#include <stdio.h>

#include <string>
#include <vector>

#include "cmvn.h"
#include "test_harness.h"

#ifndef FIRERED_SOURCE_DIR
#error "FIRERED_SOURCE_DIR must point to the repository root"
#endif

namespace {

std::string write_floats(const std::string& name, const std::vector<float>& v) {
  std::string path = testing::temp_dir() + name;
  FILE* fp = fopen(path.c_str(), "wb");
  fwrite(v.data(), sizeof(float), v.size(), fp);
  fclose(fp);
  return path;
}

}  // namespace

TEST(cmvn_load_binary_vector_reads_float32_values) {
  std::string path = write_floats("firered_cmvn_test.bin", {1.5f, -2.0f, 3.25f});
  std::vector<float> v;
  CHECK(vad::load_binary_vector(path.c_str(), v));
  CHECK_EQ(v.size(), (size_t)3);
  CHECK_EQ(v[0], 1.5f);
  CHECK_EQ(v[1], -2.0f);
  CHECK_EQ(v[2], 3.25f);
  remove(path.c_str());
}

TEST(cmvn_load_binary_vector_rejects_missing_file) {
  std::vector<float> v;
  std::string path = testing::temp_dir() + "firered_no_such_cmvn.bin";
  CHECK(!vad::load_binary_vector(path.c_str(), v));
}

TEST(cmvn_load_binary_vector_rejects_partial_float) {
  std::string path = testing::temp_dir() + "firered_cmvn_partial.bin";
  FILE* fp = fopen(path.c_str(), "wb");
  fwrite("\0\0\0\0\0\0", 1, 6, fp);  // 1.5 floats
  fclose(fp);
  std::vector<float> v;
  CHECK(!vad::load_binary_vector(path.c_str(), v));
  remove(path.c_str());
}

TEST(cmvn_model_statistics_have_80_dimensions) {
  std::vector<float> means, istd;
  CHECK(vad::load_binary_vector(FIRERED_SOURCE_DIR "/model/cmvn_means.bin", means));
  CHECK(vad::load_binary_vector(FIRERED_SOURCE_DIR "/model/cmvn_istd.bin", istd));
  CHECK_EQ(means.size(), (size_t)80);
  CHECK_EQ(istd.size(), (size_t)80);
  for (float s : istd) CHECK(s > 0.0f);
}

TEST(cmvn_apply_normalizes_each_dimension) {
  std::vector<float> means = {1.0f, 10.0f}, istd = {2.0f, 0.5f};
  std::vector<float> feat = {3.0f, 14.0f,   // frame 0
                             1.0f, 0.0f};   // frame 1
  vad::apply_cmvn(means, istd, feat, 2, 2);
  CHECK_EQ(feat[0], 4.0f);
  CHECK_EQ(feat[1], 2.0f);
  CHECK_EQ(feat[2], 0.0f);
  CHECK_EQ(feat[3], -5.0f);
}

TEST(cmvn_apply_skips_when_statistics_are_too_short) {
  std::vector<float> means = {1.0f}, istd = {2.0f};
  std::vector<float> feat = {3.0f, 4.0f};
  vad::apply_cmvn(means, istd, feat, 1, 2);
  CHECK_EQ(feat[0], 3.0f);
  CHECK_EQ(feat[1], 4.0f);
}

// Tests of the feature gain (src/feature_gain.h) and of the fbank property
// that the gain relies on.
#include <algorithm>
#include <cmath>
#include <utility>
#include <vector>

#include "feature_gain.h"
#include "frontend/fbank.h"
#include "test_harness.h"

namespace {

const int kBins = 80, kRate = 16000, kFrameLen = 400, kShift = 160;
const double kFullScale = 32768.0;
const float kLogFloor = logf(1e-20f);

// Number of samples that give `frames` fbank frames.
size_t SamplesFor(int frames) {
  return frames <= 0 ? 0 : (size_t)kFrameLen + (size_t)(frames - 1) * kShift;
}

// Sine whose frame RMS level is `level_dbfs` (the full-scale unit is
// 32768, the sample scale of WavReader). The result has `frames` frames.
// `phase_start` is the index of the first sample, so passages can be joined.
// `freq` 440 Hz gives whole cycles in a 400-sample frame (exact RMS); 100 Hz gives
// a period of 160 samples, so every frame has the same samples.
std::vector<float> Sine(double level_dbfs, int frames, size_t phase_start = 0,
                        double freq = 440.0) {
  std::vector<float> v(SamplesFor(frames));
  const double amplitude = kFullScale * std::pow(10.0, level_dbfs / 20.0) * std::sqrt(2.0);
  for (size_t i = 0; i < v.size(); ++i)
    v[i] = (float)(amplitude * std::sin(2.0 * M_PI * freq * (double)(i + phase_start) / kRate));
  return v;
}

// Passages {level_dbfs, frames} joined in order; each passage adds frames * 160
// samples, and the last one also keeps the 240 samples of the last frame.
std::vector<float> Steps(const std::vector<std::pair<double, int>>& passages) {
  std::vector<float> v;
  size_t total = 0;
  for (const auto& p : passages) total += (size_t)p.second * kShift;
  v.reserve(total + (kFrameLen - kShift));
  for (const auto& p : passages) {
    std::vector<float> s = Sine(p.first, p.second + 2, v.size());
    v.insert(v.end(), s.begin(), s.begin() + (size_t)p.second * kShift);
  }
  // Tail: continue the last passage so the last frame is complete.
  std::vector<float> tail = Sine(passages.back().first, 3, v.size());
  v.insert(v.end(), tail.begin(), tail.begin() + (kFrameLen - kShift));
  return v;
}

std::vector<float> Zeros(int frames) { return std::vector<float>(SamplesFor(frames), 0.0f); }

std::vector<float> WhiteNoise(double level_dbfs, size_t n, unsigned seed = 11) {
  std::vector<float> v(n);
  const double amplitude = kFullScale * std::pow(10.0, level_dbfs / 20.0) * std::sqrt(3.0);
  for (size_t i = 0; i < n; ++i) {
    seed = seed * 1664525u + 1013904223u;
    v[i] = (float)(amplitude * ((seed >> 8) / 8388608.0 - 1.0));
  }
  return v;
}

// Frame RMS values (float scale) for passages {level_dbfs, frames}.
std::vector<double> Levels(const std::vector<std::pair<double, int>>& passages) {
  std::vector<double> rms;
  for (const auto& p : passages)
    rms.insert(rms.end(), p.second, std::pow(10.0, p.first / 20.0));
  return rms;
}

const double kShiftMs = 10.0;
const double kLn10 = std::log(10.0);

// Index (counted from 1) of the first frame, from `from` on, whose gain error
// in dB, |gain_db - final_db|, is at most initial_error / e.
int FramesToOneOverE(const std::vector<double>& log_gains, size_t from, double final_db,
                     double initial_error_db) {
  for (size_t i = from; i < log_gains.size(); ++i) {
    double error = std::fabs(log_gains[i] * 20.0 / kLn10 - final_db);
    if (error <= initial_error_db / std::exp(1.0)) return (int)(i - from) + 1;
  }
  return -1;
}

}  // namespace

// Premise of the design: adding 2*ln(g) to the log-mel bins of a frame equals
// multiplying the frame's samples by g. Measured largest difference: 9.57e-07 (limit 1e-3).
TEST(feature_gain_fbank) {
  std::vector<float> x = Sine(-30.0, 200);
  std::vector<float> n = WhiteNoise(-50.0, x.size());
  for (size_t i = 0; i < x.size(); ++i) x[i] += n[i];

  vad::Fbank base(kBins, kRate, kFrameLen, kShift);
  std::vector<float> fx;
  int frames = base.Compute(x, &fx);
  CHECK_EQ(frames, 200);

  double largest = 0.0;
  const double gains[] = {0.5, 2.0};
  for (double g : gains) {
    std::vector<float> y(x);
    for (float& s : y) s = (float)(s * g);
    vad::Fbank scaled(kBins, kRate, kFrameLen, kShift);
    std::vector<float> fy;
    CHECK_EQ(scaled.Compute(y, &fy), frames);
    const double offset = 2.0 * std::log(g);
    int compared = 0;
    for (size_t i = 0; i < fx.size(); ++i) {
      if (fx[i] <= kLogFloor || fy[i] <= kLogFloor) continue;
      largest = std::max(largest, std::fabs((double)fy[i] - ((double)fx[i] + offset)));
      ++compared;
    }
    CHECK(compared > (int)fx.size() / 2);
  }
  fprintf(stderr, "  feature_gain_fbank: largest difference %.3g\n", largest);
  CHECK(largest <= 1e-3);
}

TEST(feature_gain_rms) {
  // A sine of amplitude A has level A / sqrt(2) (440 Hz: whole cycles per frame).
  for (double db : {-60.0, -30.0, -6.0}) {
    std::vector<double> rms = vad::FrameRms(Sine(db, 20), 20, kFrameLen, kShift);
    CHECK_EQ(rms.size(), (size_t)20);
    for (double r : rms) CHECK_NEAR(r, std::pow(10.0, db / 20.0), 1e-6);
  }
  // Same level in the interior of each passage of a stepped signal.
  std::vector<double> stepped =
      vad::FrameRms(Steps({{-20.0, 30}, {-40.0, 30}}), 60, kFrameLen, kShift);
  CHECK_NEAR(stepped[10], 0.1, 1e-6);
  CHECK_NEAR(stepped[50], 0.01, 1e-6);
  // A constant offset does not change the level (integer samples: exact in float).
  std::vector<float> base = Sine(-30.0, 20), shifted;
  for (float& v : base) v = std::round(v);
  for (float v : base) shifted.push_back(v + 2000.0f);
  std::vector<double> a = vad::FrameRms(base, 20, kFrameLen, kShift);
  std::vector<double> b = vad::FrameRms(shifted, 20, kFrameLen, kShift);
  for (int i = 0; i < 20; ++i) CHECK_NEAR(a[i], b[i], 1e-9);
  // Zeros give 0.
  for (double r : vad::FrameRms(Zeros(10), 10, kFrameLen, kShift)) CHECK_EQ(r, 0.0);
}

TEST(feature_gain_settings) {
  vad::FeatureGainSettings d;
  CHECK_EQ(d.target_db, -23.0);
  CHECK_EQ(d.silence_threshold_db, -70.0);
  CHECK_EQ(d.attack_ms, 100.0);
  CHECK_EQ(d.release_ms, 500.0);
  CHECK_EQ(d.max_gain_db, 30.0);
  CHECK(vad::ValidateFeatureGainSettings(d));

  vad::FeatureGainSettings s = d;
  s.target_db = 0.1;
  CHECK(!vad::ValidateFeatureGainSettings(s));
  s = d; s.silence_threshold_db = s.target_db;
  CHECK(!vad::ValidateFeatureGainSettings(s));
  s = d; s.silence_threshold_db = -10.0;
  CHECK(!vad::ValidateFeatureGainSettings(s));
  s = d; s.attack_ms = 0;
  CHECK(!vad::ValidateFeatureGainSettings(s));
  s = d; s.release_ms = 0;
  CHECK(!vad::ValidateFeatureGainSettings(s));
  s = d; s.max_gain_db = -0.1;
  CHECK(!vad::ValidateFeatureGainSettings(s));

  const double bad[] = {NAN, INFINITY, -INFINITY};
  for (double v : bad) {
    for (int field = 0; field < 5; ++field) {
      s = d;
      double* fields[] = {&s.target_db, &s.silence_threshold_db, &s.attack_ms,
                          &s.release_ms, &s.max_gain_db};
      *fields[field] = v;
      CHECK(!vad::ValidateFeatureGainSettings(s));
    }
  }

  s = d; s.target_db = 0.0;
  CHECK(vad::ValidateFeatureGainSettings(s));
  s = d; s.max_gain_db = 0.0;
  CHECK(vad::ValidateFeatureGainSettings(s));
  s = d; s.silence_threshold_db = std::nextafter(d.target_db, -INFINITY);
  CHECK(vad::ValidateFeatureGainSettings(s));
}

TEST(feature_gain_target) {
  const vad::FeatureGainSettings s;
  // Level above target: no gain at all.
  for (double g : vad::FrameLogGains(Levels({{-10.0, 100}}), s, kShiftMs)) CHECK_EQ(g, 0.0);
  // 40 dB below target: capped at +30 dB.
  for (double g : vad::FrameLogGains(Levels({{-63.0, 100}}), s, kShiftMs))
    CHECK_NEAR(g, 30.0 * kLn10 / 20.0, 1e-9);
  // Zeros: no gain.
  std::vector<double> zeros = vad::FrameRms(Zeros(50), 50, kFrameLen, kShift);
  for (double g : vad::FrameLogGains(zeros, s, kShiftMs)) CHECK_EQ(g, 0.0);
  // Quiet, silence, quiet: the silence keeps the gain state.
  std::vector<double> rms = Levels({{-40.0, 100}, {-120.0, 30}, {-40.0, 100}});
  std::vector<double> g = vad::FrameLogGains(rms, s, kShiftMs);
  CHECK(g[99] > 0.0);
  CHECK_NEAR(g[130], g[99], 1e-12);
  for (int i = 100; i < 130; ++i) CHECK_EQ(g[i], 0.0);
}

TEST(feature_gain_smoothing) {
  const vad::FeatureGainSettings s;
  // +20 dB step: the gain (20 dB) must fall to 0 dB with the attack time.
  std::vector<double> up = vad::FrameLogGains(Levels({{-43.0, 400}, {-23.0, 200}}), s, kShiftMs);
  CHECK_NEAR(up[399] * 20.0 / kLn10, 20.0, 1e-6);
  int attack_frames = FramesToOneOverE(up, 400, 0.0, 20.0);
  CHECK(std::abs(attack_frames - (int)(s.attack_ms / kShiftMs)) <= 1);
  // -20 dB step: the gain must rise from 0 dB to 20 dB with the release time.
  std::vector<double> down = vad::FrameLogGains(Levels({{-23.0, 400}, {-43.0, 400}}), s, kShiftMs);
  CHECK_NEAR(down[399], 0.0, 1e-12);
  int release_frames = FramesToOneOverE(down, 400, 20.0, 20.0);
  CHECK(std::abs(release_frames - (int)(s.release_ms / kShiftMs)) <= 1);
}

TEST(feature_gain_initial) {
  const vad::FeatureGainSettings s;
  // Constant level 20 dB below target from the start: frame 0 is already at +20 dB.
  std::vector<double> g = vad::FrameLogGains(Levels({{-43.0, 100}}), s, kShiftMs);
  CHECK_NEAR(g[0], kLn10, 1e-6);
  // 1 s of zeros first: the first non-silent frame is at +20 dB.
  g = vad::FrameLogGains(Levels({{-120.0, 100}, {-43.0, 100}}), s, kShiftMs);
  CHECK_EQ(g[99], 0.0);
  CHECK_NEAR(g[100], kLn10, 1e-6);
  // Only frames within release_ms of the first non-silent frame count: loud
  // frames after that window do not change the initial gain.
  g = vad::FrameLogGains(Levels({{-43.0, 60}, {-10.0, 100}}), s, kShiftMs);
  CHECK_NEAR(g[0], kLn10, 1e-6);
  // Loud frames inside the window lower the initial gain.
  g = vad::FrameLogGains(Levels({{-43.0, 30}, {-10.0, 100}}), s, kShiftMs);
  CHECK(g[0] < kLn10 - 1e-3);
}

TEST(feature_gain_apply) {
  const vad::FeatureGainSettings s;
  const int frames = 120, dim = 4;
  // Quiet passage (gain applied), then loud passage (gain decays to 0 only
  // slowly, so use silence for the exact-zero frames).
  std::vector<float> samples = Sine(-43.0, frames);
  std::fill(samples.begin() + 60 * kShift, samples.end(), 0.0f);
  std::vector<float> features(frames * dim);
  for (size_t i = 0; i < features.size(); ++i) features[i] = 0.25f * (float)(i % 17) - 3.0f;
  const std::vector<float> original = features;

  std::vector<double> rms = vad::FrameRms(samples, frames, kFrameLen, kShift);
  std::vector<double> gains = vad::FrameLogGains(rms, s, kShiftMs);
  vad::ApplyFeatureGain(samples, kFrameLen, kShift, s, features, frames, dim);
  CHECK_EQ(features.size(), original.size());
  int boosted = 0, untouched = 0;
  for (int t = 0; t < frames; ++t) {
    const float offset = (float)(2.0 * gains[t]);
    for (int d = 0; d < dim; ++d) {
      CHECK_EQ(features[t * dim + d], original[t * dim + d] + offset);
      if (offset == 0.0f) {
        CHECK(features[t * dim + d] == original[t * dim + d]);
      }
    }
    if (offset == 0.0f) ++untouched; else ++boosted;
  }
  CHECK(boosted > 30);
  CHECK(untouched > 30);
}

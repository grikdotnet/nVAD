#include <algorithm>
#include <cmath>
#include <vector>

#include "frontend/fbank.h"
#include "test_harness.h"

namespace {

// Settings used by src/firered_vad.cpp.
const int kBins = 80, kRate = 16000, kFrameLen = 400, kShift = 160;
const float kLogFloor = logf(1e-20f);

vad::Fbank make_fbank(bool use_log = true) {
  return vad::Fbank(kBins, kRate, kFrameLen, kShift, use_log);
}

std::vector<float> noise(int n, float amplitude, unsigned seed = 7) {
  std::vector<float> v(n);
  for (int i = 0; i < n; ++i) {
    seed = seed * 1664525u + 1013904223u;
    v[i] = amplitude * ((seed >> 8) / 8388608.0f - 1.0f);
  }
  return v;
}

std::vector<float> tone(int n, float freq, float amplitude) {
  std::vector<float> v(n);
  for (int i = 0; i < n; ++i) v[i] = amplitude * sinf(2.0f * M_PI * freq * i / kRate);
  return v;
}

bool frame_is_floor(const std::vector<float>& feat, int frame) {
  for (int j = 0; j < kBins; ++j)
    if (feat[frame * kBins + j] != kLogFloor) return false;
  return true;
}

}  // namespace

TEST(fbank_upper_power_of_two) {
  CHECK_EQ(vad::Fbank::UpperPowerOfTwo(1), 1);
  CHECK_EQ(vad::Fbank::UpperPowerOfTwo(400), 512);
  CHECK_EQ(vad::Fbank::UpperPowerOfTwo(512), 512);
  CHECK_EQ(vad::Fbank::UpperPowerOfTwo(513), 1024);
}

TEST(fbank_mel_scale_values_and_inverse) {
  CHECK_NEAR(vad::Fbank::MelScale(0.0f), 0.0, 1e-6);
  CHECK_NEAR(vad::Fbank::MelScale(700.0f), 1127.0 * log(2.0), 1e-3);
  const float freqs[] = {20.0f, 440.0f, 1000.0f, 4000.0f, 8000.0f};
  for (float f : freqs)
    CHECK_NEAR(vad::Fbank::InverseMelScale(vad::Fbank::MelScale(f)), f, 1e-2);
}

TEST(fbank_frame_count) {
  vad::Fbank fbank = make_fbank();
  std::vector<float> feat;
  CHECK_EQ(fbank.Compute(std::vector<float>(399, 0.0f), &feat), 0);
  CHECK_EQ(fbank.Compute(std::vector<float>(400, 0.0f), &feat), 1);
  CHECK_EQ(fbank.Compute(std::vector<float>(559, 0.0f), &feat), 1);
  CHECK_EQ(fbank.Compute(std::vector<float>(560, 0.0f), &feat), 2);
  // 2 s at 16 kHz, the same count as tests/test_run.py expects.
  CHECK_EQ(fbank.Compute(std::vector<float>(32000, 0.0f), &feat), 198);
  CHECK_EQ(feat.size(), (size_t)198 * kBins);
  CHECK_EQ(fbank.num_bins(), kBins);
}

TEST(fbank_silence_gives_log_floor) {
  vad::Fbank fbank = make_fbank();
  std::vector<float> feat;
  int frames = fbank.Compute(std::vector<float>(1600, 0.0f), &feat);
  for (int i = 0; i < frames; ++i) CHECK(frame_is_floor(feat, i));
}

TEST(fbank_constant_signal_is_removed_as_dc_offset) {
  vad::Fbank fbank = make_fbank();
  std::vector<float> feat;
  int frames = fbank.Compute(std::vector<float>(1600, 1000.0f), &feat);
  for (int i = 0; i < frames; ++i) CHECK(frame_is_floor(feat, i));
}

TEST(fbank_tone_peaks_in_matching_mel_bin) {
  const float freqs[] = {300.0f, 1000.0f, 3000.0f, 6000.0f};
  float mel_low = vad::Fbank::MelScale(20.0f);
  float mel_delta = (vad::Fbank::MelScale(kRate / 2.0f) - mel_low) / (kBins + 1);
  for (float f : freqs) {
    vad::Fbank fbank = make_fbank();
    std::vector<float> feat;
    int frames = fbank.Compute(tone(4000, f, 10000.0f), &feat);
    // Bin b is centred on mel_low + (b + 1) * mel_delta.
    int want = (int)std::lround((vad::Fbank::MelScale(f) - mel_low) / mel_delta) - 1;
    for (int i = 1; i < frames; ++i) {
      const float* row = feat.data() + i * kBins;
      int peak = std::max_element(row, row + kBins) - row;
      CHECK(std::abs(peak - want) <= 1);
    }
  }
}

TEST(fbank_doubling_amplitude_adds_log_4) {
  vad::Fbank a = make_fbank(), b = make_fbank();
  std::vector<float> wave = noise(3200, 1000.0f), loud(wave);
  for (float& s : loud) s *= 2.0f;
  std::vector<float> fa, fb;
  int frames = a.Compute(wave, &fa);
  CHECK_EQ(b.Compute(loud, &fb), frames);
  for (size_t i = 0; i < fa.size(); ++i) CHECK_NEAR(fb[i] - fa[i], log(4.0), 1e-3);
}

TEST(fbank_without_log_returns_mel_energy) {
  vad::Fbank log_fbank = make_fbank(true), lin_fbank = make_fbank(false);
  std::vector<float> wave = noise(1600, 1000.0f), log_feat, lin_feat;
  log_fbank.Compute(wave, &log_feat);
  lin_fbank.Compute(wave, &lin_feat);
  for (size_t i = 0; i < lin_feat.size(); ++i) {
    CHECK(lin_feat[i] > 0.0f);
    CHECK_NEAR(logf(lin_feat[i]), log_feat[i], 1e-4);
  }
}

TEST(fbank_frame_only_sees_its_own_samples) {
  // Noise in samples [1600, 1760) lies only inside frames 8, 9 and 10.
  std::vector<float> wave(3200, 0.0f);
  std::vector<float> burst = noise(160, 1000.0f);
  std::copy(burst.begin(), burst.end(), wave.begin() + 1600);
  vad::Fbank fbank = make_fbank();
  std::vector<float> feat;
  int frames = fbank.Compute(wave, &feat);
  for (int i = 0; i < frames; ++i) CHECK_EQ(frame_is_floor(feat, i), i < 8 || i > 10);
}

TEST(fbank_repeated_compute_is_identical) {
  // Pre-emphasis keeps a state between frames and Compute calls, but the state
  // only changes sample 0 of a frame, and the Povey window is 0 there. So the
  // output does not depend on earlier audio (same as Kaldi, which uses
  // x[0] -= 0.97 * x[0] for each frame).
  vad::Fbank fbank = make_fbank();
  vad::Fbank fresh = make_fbank();
  std::vector<float> first, second, third, from_fresh;
  fbank.Compute(noise(1600, 1000.0f, 1), &first);
  fbank.Compute(noise(1600, 1000.0f, 2), &second);
  fbank.Compute(noise(1600, 1000.0f, 1), &third);
  fresh.Compute(noise(1600, 1000.0f, 1), &from_fresh);
  CHECK(first != second);
  CHECK(first == third);
  CHECK(first == from_fresh);
}

// Adaptive feature gain: raises the level of quiet input toward a target level
// by adding 2*ln(gain) to the log-mel features of each frame (before CMVN).
// Adding 2*ln(g) to every log-mel bin equals multiplying the frame's samples
// by g, so the audio itself is never changed.
//
// The math follows the experiment program experiments/agc/firered_vad_agc.cpp
// (boost only, no look-ahead). Settings are in the units of the command line
// (dB); levels use the float scale (int16 value / 32768).
#ifndef FIRERED_FEATURE_GAIN_H_
#define FIRERED_FEATURE_GAIN_H_

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <vector>

namespace vad {

struct FeatureGainSettings {
  double target_db = -23.0;            // target frame level, dBFS (RMS)
  double silence_threshold_db = -70.0; // frames below this level get gain 1, dBFS
  double attack_ms = 100.0;            // time constant when the gain decreases
  double release_ms = 500.0;           // time constant when the gain increases
  double max_gain_db = 30.0;           // gain cap, dB
};

// True when all values are finite and in range: target <= 0 dBFS,
// silence_threshold < target, attack_ms > 0, release_ms > 0, max_gain >= 0.
inline bool ValidateFeatureGainSettings(const FeatureGainSettings& s) {
  if (!std::isfinite(s.target_db) || !std::isfinite(s.silence_threshold_db) ||
      !std::isfinite(s.attack_ms) || !std::isfinite(s.release_ms) ||
      !std::isfinite(s.max_gain_db))
    return false;
  return s.target_db <= 0.0 && s.silence_threshold_db < s.target_db &&
         s.attack_ms > 0.0 && s.release_ms > 0.0 && s.max_gain_db >= 0.0;
}

// RMS of each frame after removing the frame mean, on the float scale.
// samples holds int16-scale values; frame i covers [i*frame_shift,
// i*frame_shift + frame_len).
inline std::vector<double> FrameRms(const std::vector<float>& samples, int num_frames,
                                    int frame_len, int frame_shift) {
  std::vector<double> rms(num_frames > 0 ? num_frames : 0);
  for (int i = 0; i < num_frames; ++i) {
    const float* x = samples.data() + (size_t)i * frame_shift;
    double mean = 0;
    for (int j = 0; j < frame_len; ++j) mean += x[j];
    mean /= frame_len;
    double energy = 0;
    for (int j = 0; j < frame_len; ++j) {
      double d = x[j] - mean;
      energy += d * d;
    }
    rms[i] = std::sqrt(energy / frame_len) / 32768.0;
  }
  return rms;
}

// Returns ln(gain) per frame. Silent frames get 0 and do not change the state.
// Boost only: the gain is limited to [1, max_gain]. The state is smoothed in
// the log domain (attack when the target falls below it, release otherwise) and
// starts from the RMS of the non-silent frames within release_ms of the first
// non-silent frame.
inline std::vector<double> FrameLogGains(const std::vector<double>& rms,
                                         const FeatureGainSettings& s,
                                         double frame_shift_ms) {
  const int n = (int)rms.size();
  std::vector<double> out(n, 0.0);
  const double target = std::pow(10.0, s.target_db / 20.0);
  const double silence = std::pow(10.0, s.silence_threshold_db / 20.0);
  const double log_max = s.max_gain_db * std::log(10.0) / 20.0;
  const double log_min = 0.0;  // boost only

  int first = -1;
  for (int i = 0; i < n; ++i)
    if (rms[i] >= silence) { first = i; break; }
  if (first < 0) return out;

  const int warmup_frames = std::max(1, (int)std::ceil(s.release_ms / frame_shift_ms));
  double energy = 0;
  int count = 0;
  for (int i = first; i < n && i < first + warmup_frames; ++i) {
    if (rms[i] < silence) continue;
    energy += rms[i] * rms[i];
    ++count;
  }
  const double rms_warmup = std::sqrt(energy / count);
  double L = std::max(std::min(std::log(target / rms_warmup), log_max), log_min);

  const double a_attack = std::exp(-frame_shift_ms / s.attack_ms);
  const double a_release = std::exp(-frame_shift_ms / s.release_ms);
  for (int i = 0; i < n; ++i) {
    if (rms[i] < silence) continue;
    const double Lt = std::max(std::min(std::log(target / rms[i]), log_max), log_min);
    const double a = Lt < L ? a_attack : a_release;
    L = a * L + (1 - a) * Lt;
    out[i] = L;
  }
  return out;
}

// Adds 2*ln(gain_t) to all feat_dim bins of each frame t. Frames with gain 1
// (offset exactly 0) are not touched, so they stay bit-identical.
inline void ApplyFeatureGain(const std::vector<float>& samples, int frame_len,
                             int frame_shift, const FeatureGainSettings& settings,
                             std::vector<float>& features, int num_frames, int feat_dim) {
  const double frame_shift_ms = 1000.0 * frame_shift / 16000.0;
  const std::vector<double> rms = FrameRms(samples, num_frames, frame_len, frame_shift);
  const std::vector<double> log_gain = FrameLogGains(rms, settings, frame_shift_ms);
  for (int t = 0; t < num_frames; ++t) {
    const float offset = (float)(2.0 * log_gain[t]);
    if (offset == 0.0f) continue;
    float* f = features.data() + (size_t)t * feat_dim;
    for (int d = 0; d < feat_dim; ++d) f[d] += offset;
  }
}

}  // namespace vad

#endif  // FIRERED_FEATURE_GAIN_H_

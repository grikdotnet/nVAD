#include <cmath>
#include <vector>

#include "frontend/fft.h"
#include "test_harness.h"

namespace {

struct FftTables {
  std::vector<int> bitrev;
  std::vector<float> sintbl;
  explicit FftTables(int n) : bitrev(n), sintbl(n + n / 4) {
    vad::make_bitrev(n, bitrev.data());
    vad::make_sintbl(n, sintbl.data());
  }
};

// Deterministic pseudo-random values in [-1, 1).
std::vector<float> noise(int n, unsigned seed) {
  std::vector<float> v(n);
  for (int i = 0; i < n; ++i) {
    seed = seed * 1664525u + 1013904223u;
    v[i] = (seed >> 8) / 8388608.0f - 1.0f;
  }
  return v;
}

// Forward DFT by definition: X[k] = sum x[t] * exp(-2*pi*i*k*t/n).
void naive_dft(const std::vector<float>& re, const std::vector<float>& im,
               std::vector<double>* out_re, std::vector<double>* out_im) {
  int n = re.size();
  out_re->assign(n, 0.0);
  out_im->assign(n, 0.0);
  for (int k = 0; k < n; ++k) {
    for (int t = 0; t < n; ++t) {
      double a = -2.0 * M_PI * k * t / n;
      (*out_re)[k] += re[t] * cos(a) - im[t] * sin(a);
      (*out_im)[k] += re[t] * sin(a) + im[t] * cos(a);
    }
  }
}

void check_matches_naive_dft(int n) {
  FftTables tables(n);
  std::vector<float> re = noise(n, 1), im = noise(n, 2);
  std::vector<double> want_re, want_im;
  naive_dft(re, im, &want_re, &want_im);

  CHECK_EQ(vad::fft(tables.bitrev.data(), tables.sintbl.data(), re.data(),
                    im.data(), n),
           0);
  double tol = 1e-4 * n;
  for (int k = 0; k < n; ++k) {
    CHECK_NEAR(re[k], want_re[k], tol);
    CHECK_NEAR(im[k], want_im[k], tol);
  }
}

}  // namespace

TEST(fft_bitrev_table_for_8_points) {
  FftTables tables(8);
  const int want[8] = {0, 4, 2, 6, 1, 5, 3, 7};
  for (int i = 0; i < 8; ++i) CHECK_EQ(tables.bitrev[i], want[i]);
}

TEST(fft_sine_table_holds_sin_of_2pi_i_over_n) {
  const int n = 512;
  FftTables tables(n);
  for (int i = 0; i < n + n / 4; ++i) {
    CHECK_NEAR(tables.sintbl[i], sin(2.0 * M_PI * i / n), 1e-5);
  }
}

TEST(fft_matches_naive_dft_8_points) { check_matches_naive_dft(8); }

TEST(fft_matches_naive_dft_512_points) { check_matches_naive_dft(512); }

TEST(fft_of_unit_impulse_is_flat) {
  const int n = 64;
  FftTables tables(n);
  std::vector<float> re(n, 0.0f), im(n, 0.0f);
  re[0] = 1.0f;
  vad::fft(tables.bitrev.data(), tables.sintbl.data(), re.data(), im.data(), n);
  for (int k = 0; k < n; ++k) {
    CHECK_NEAR(re[k], 1.0, 1e-6);
    CHECK_NEAR(im[k], 0.0, 1e-6);
  }
}

TEST(fft_of_cosine_peaks_at_its_bin) {
  const int n = 512, bin = 32;
  FftTables tables(n);
  std::vector<float> re(n), im(n, 0.0f);
  for (int t = 0; t < n; ++t) re[t] = cos(2.0 * M_PI * bin * t / n);
  vad::fft(tables.bitrev.data(), tables.sintbl.data(), re.data(), im.data(), n);
  for (int k = 0; k < n; ++k) {
    double mag = std::hypot(re[k], im[k]);
    double want = (k == bin || k == n - bin) ? n / 2.0 : 0.0;
    CHECK_NEAR(mag, want, 1e-2);
  }
}

TEST(fft_negative_length_is_inverse_transform) {
  const int n = 256;
  FftTables tables(n);
  std::vector<float> re = noise(n, 3), im = noise(n, 4);
  std::vector<float> orig_re = re, orig_im = im;
  vad::fft(tables.bitrev.data(), tables.sintbl.data(), re.data(), im.data(), n);
  vad::fft(tables.bitrev.data(), tables.sintbl.data(), re.data(), im.data(), -n);
  for (int i = 0; i < n; ++i) {
    CHECK_NEAR(re[i], orig_re[i], 1e-5);
    CHECK_NEAR(im[i], orig_im[i], 1e-5);
  }
}

TEST(fft_zero_length_is_noop) {
  float x = 1.0f, y = 2.0f;
  CHECK_EQ(vad::fft(nullptr, nullptr, &x, &y, 0), 0);
  CHECK_EQ(x, 1.0f);
  CHECK_EQ(y, 2.0f);
}

// Copyright (c) 2016 Network
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

//! Radix-2 FFT. A port of the C++ version: the order and the precision of the
//! operations are kept, because they define the rounding of the features.

use std::f64::consts::PI;

/// Tables for one transform length, which must be a power of two and at least 4.
pub struct Fft {
    /// Bit reversal table.
    bitrev: Vec<usize>,
    /// sin(2 pi i / n) for i in 0..n + n/4.
    sintbl: Vec<f32>,
}

fn make_sintbl(n: usize) -> Vec<f32> {
    let mut sintbl = vec![0f32; n + n / 4];
    let (n2, n4, n8) = (n / 2, n / 4, n / 8);
    let mut t = (PI / n as f64).sin() as f32;
    let mut dc = 2.0 * t * t;
    let mut ds = (dc * (2.0 - dc)).sqrt();
    t = 2.0 * dc;
    let mut c = 1f32;
    let mut s = 0f32;
    sintbl[n4] = c;
    sintbl[0] = s;
    for i in 1..n8 {
        c -= dc;
        dc += t * c;
        s += ds;
        ds -= t * s;
        sintbl[i] = s;
        sintbl[n4 - i] = c;
    }
    if n8 != 0 {
        sintbl[n8] = 0.5f64.sqrt() as f32;
    }
    for i in 0..n4 {
        sintbl[n2 - i] = sintbl[i];
    }
    for i in 0..n2 + n4 {
        sintbl[i + n2] = -sintbl[i];
    }
    sintbl
}

fn make_bitrev(n: usize) -> Vec<usize> {
    let mut bitrev = vec![0; n];
    let mut j = 0;
    for entry in bitrev.iter_mut().take(n - 1) {
        *entry = j;
        let mut k = n / 2;
        while k <= j {
            j -= k;
            k /= 2;
        }
        j += k;
    }
    bitrev[n - 1] = j;
    bitrev
}

impl Fft {
    pub fn new(n: usize) -> Self {
        assert!(n.is_power_of_two() && n >= 4, "invalid FFT length {n}");
        Fft { bitrev: make_bitrev(n), sintbl: make_sintbl(n) }
    }

    /// Transforms real parts `x` and imaginary parts `y` in place.
    pub fn forward(&self, x: &mut [f32], y: &mut [f32]) {
        self.transform(x, y, false);
    }

    /// Inverse transform, divided by the length.
    pub fn inverse(&self, x: &mut [f32], y: &mut [f32]) {
        self.transform(x, y, true);
        let n = x.len() as f32;
        for v in x.iter_mut().chain(y) {
            *v /= n;
        }
    }

    fn transform(&self, x: &mut [f32], y: &mut [f32], inverse: bool) {
        let n = self.bitrev.len();
        assert!(x.len() == n && y.len() == n, "the data must have {n} points");
        let n4 = n / 4;

        for (i, &j) in self.bitrev.iter().enumerate() {
            if i < j {
                x.swap(i, j);
                y.swap(i, j);
            }
        }

        let mut k = 1;
        while k < n {
            let k2 = k + k;
            let d = n / k2;
            let mut h = 0;
            for j in 0..k {
                let c = self.sintbl[h + n4];
                let s = if inverse { -self.sintbl[h] } else { self.sintbl[h] };
                for i in (j..n).step_by(k2) {
                    let ik = i + k;
                    let dx = s * y[ik] + c * x[ik];
                    let dy = c * y[ik] - s * x[ik];
                    x[ik] = x[i] - dx;
                    x[i] += dx;
                    y[ik] = y[i] - dy;
                    y[i] += dy;
                }
                h += d;
            }
            k = k2;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Deterministic pseudo-random values in [-1, 1).
    fn noise(n: usize, mut seed: u32) -> Vec<f32> {
        (0..n)
            .map(|_| {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                (seed >> 8) as f32 / 8388608.0 - 1.0
            })
            .collect()
    }

    #[track_caller]
    fn check_near(got: f64, want: f64, tolerance: f64) {
        assert!((got - want).abs() <= tolerance, "got {got}, want {want}");
    }

    /// Forward DFT by definition: X\[k\] = sum x\[t\] * exp(-2*pi*i*k*t/n).
    fn naive_dft(re: &[f32], im: &[f32]) -> (Vec<f64>, Vec<f64>) {
        let n = re.len();
        let (mut out_re, mut out_im) = (vec![0.0; n], vec![0.0; n]);
        for k in 0..n {
            for t in 0..n {
                let a = -2.0 * PI * k as f64 * t as f64 / n as f64;
                let (r, i) = (re[t] as f64, im[t] as f64);
                out_re[k] += r * a.cos() - i * a.sin();
                out_im[k] += r * a.sin() + i * a.cos();
            }
        }
        (out_re, out_im)
    }

    fn check_matches_naive_dft(n: usize) {
        let (mut re, mut im) = (noise(n, 1), noise(n, 2));
        let (want_re, want_im) = naive_dft(&re, &im);
        Fft::new(n).forward(&mut re, &mut im);
        let tolerance = 1e-4 * n as f64;
        for k in 0..n {
            check_near(re[k] as f64, want_re[k], tolerance);
            check_near(im[k] as f64, want_im[k], tolerance);
        }
    }

    #[test]
    fn bitrev_table_for_8_points() {
        assert_eq!(Fft::new(8).bitrev, [0, 4, 2, 6, 1, 5, 3, 7]);
    }

    #[test]
    fn sine_table_holds_sin_of_2pi_i_over_n() {
        let n = 512;
        let fft = Fft::new(n);
        assert_eq!(fft.sintbl.len(), n + n / 4);
        for (i, &value) in fft.sintbl.iter().enumerate() {
            check_near(value as f64, (2.0 * PI * i as f64 / n as f64).sin(), 1e-5);
        }
    }

    #[test]
    fn matches_naive_dft_8_points() {
        check_matches_naive_dft(8);
    }

    #[test]
    fn matches_naive_dft_512_points() {
        check_matches_naive_dft(512);
    }

    #[test]
    fn unit_impulse_is_flat() {
        let n = 64;
        let (mut re, mut im) = (vec![0f32; n], vec![0f32; n]);
        re[0] = 1.0;
        Fft::new(n).forward(&mut re, &mut im);
        for k in 0..n {
            check_near(re[k] as f64, 1.0, 1e-6);
            check_near(im[k] as f64, 0.0, 1e-6);
        }
    }

    #[test]
    fn cosine_peaks_at_its_bin() {
        let (n, bin) = (512, 32);
        let mut re: Vec<f32> =
            (0..n).map(|t| (2.0 * PI * (bin * t) as f64 / n as f64).cos() as f32).collect();
        let mut im = vec![0f32; n];
        Fft::new(n).forward(&mut re, &mut im);
        for k in 0..n {
            let magnitude = (re[k] as f64).hypot(im[k] as f64);
            let want = if k == bin || k == n - bin { n as f64 / 2.0 } else { 0.0 };
            check_near(magnitude, want, 1e-2);
        }
    }

    #[test]
    fn inverse_transform_restores_the_input() {
        let n = 256;
        let (original_re, original_im) = (noise(n, 3), noise(n, 4));
        let (mut re, mut im) = (original_re.clone(), original_im.clone());
        let fft = Fft::new(n);
        fft.forward(&mut re, &mut im);
        fft.inverse(&mut re, &mut im);
        for i in 0..n {
            check_near(re[i] as f64, original_re[i] as f64, 1e-5);
            check_near(im[i] as f64, original_im[i] as f64, 1e-5);
        }
    }

    /// The C++ version ignored a zero length; here it is a programming error.
    #[test]
    #[should_panic(expected = "invalid FFT length 0")]
    fn zero_length_is_rejected() {
        Fft::new(0);
    }
}

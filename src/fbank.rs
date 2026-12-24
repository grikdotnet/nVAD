//! Log-mel filter bank features. A port of the C++ version: the order and the
//! precision of the operations are kept, because they define the rounding.
//! The input is on the 16-bit sample scale.

use std::f64::consts::TAU;

use crate::fft::Fft;

const LOW_FREQUENCY: f32 = 20.0;
const PRE_EMPHASIS: f32 = 0.97;
const ENERGY_FLOOR: f64 = 1e-20;

/// One triangular mel filter: the first FFT bin and the weights from it on.
#[derive(Clone, Default)]
struct Filter {
    first: usize,
    weights: Vec<f32>,
}

pub struct Fbank {
    frame_length: usize,
    frame_shift: usize,
    use_log: bool,
    fft_points: usize,
    fft: Fft,
    filters: Vec<Filter>,
    window: Vec<f32>,
}

#[cfg(test)]
fn inverse_mel_scale(mel: f32) -> f32 {
    700.0 * ((mel / 1127.0).exp() - 1.0)
}

fn mel_scale(frequency: f32) -> f32 {
    1127.0 * (1.0 + frequency / 700.0).ln()
}

fn mel_filters(bins: usize, sample_rate: usize, fft_points: usize) -> Vec<Filter> {
    let fft_bin_width = sample_rate as f32 / fft_points as f32;
    let mel_low = mel_scale(LOW_FREQUENCY);
    let mel_high = mel_scale(sample_rate as f32 / 2.0);
    let mel_delta = (mel_high - mel_low) / (bins + 1) as f32;
    let mut filters = vec![Filter::default(); bins];
    for (bin, filter) in filters.iter_mut().enumerate() {
        let left = mel_low + bin as f32 * mel_delta;
        let center = mel_low + (bin + 1) as f32 * mel_delta;
        let right = mel_low + (bin + 2) as f32 * mel_delta;
        for i in 0..fft_points / 2 {
            let mel = mel_scale(fft_bin_width * i as f32);
            if mel > left && mel < right {
                if filter.weights.is_empty() {
                    filter.first = i;
                }
                filter.weights.push(if mel <= center {
                    (mel - left) / (center - left)
                } else {
                    (right - mel) / (right - center)
                });
            }
        }
        assert!(!filter.weights.is_empty(), "mel filter {bin} is empty");
    }
    filters
}

fn povey_window(length: usize) -> Vec<f32> {
    let a = TAU / (length - 1) as f64;
    (0..length).map(|i| (0.5 - 0.5 * (a * i as f64).cos()).powf(0.85) as f32).collect()
}

impl Fbank {
    /// `use_log` is false only in tests.
    pub fn new(
        bins: usize,
        sample_rate: usize,
        frame_length: usize,
        frame_shift: usize,
        use_log: bool,
    ) -> Self {
        let fft_points = frame_length.next_power_of_two();
        Fbank {
            frame_length,
            frame_shift,
            use_log,
            fft_points,
            fft: Fft::new(fft_points),
            filters: mel_filters(bins, sample_rate, fft_points),
            window: povey_window(frame_length),
        }
    }

    /// Returns one row of features per frame. The result is empty when the
    /// recording is shorter than one frame.
    pub fn compute(&self, wave: &[f32]) -> Vec<f32> {
        if wave.len() < self.frame_length {
            return Vec::new();
        }
        let frames = 1 + (wave.len() - self.frame_length) / self.frame_shift;
        let mut features = Vec::with_capacity(frames * self.filters.len());
        let mut real = vec![0f32; self.fft_points];
        let mut imaginary = vec![0f32; self.fft_points];
        let mut power = vec![0f32; self.fft_points / 2];

        for samples in wave.windows(self.frame_length).step_by(self.frame_shift) {
            let (data, padding) = real.split_at_mut(self.frame_length);
            data.copy_from_slice(samples);
            padding.fill(0.0);
            imaginary.fill(0.0);

            // Remove the DC offset.
            let mut mean = 0f32;
            for &v in data.iter() {
                mean += v;
            }
            mean /= data.len() as f32;
            for v in data.iter_mut() {
                *v -= mean;
            }

            // Pre-emphasis. Sample 0 has no previous sample, but its value is not
            // important: the window is 0 there.
            let mut previous = 0f32;
            for v in data.iter_mut() {
                let current = *v;
                *v = current - PRE_EMPHASIS * previous;
                previous = current;
            }

            for (v, w) in data.iter_mut().zip(&self.window) {
                *v *= w;
            }

            self.fft.forward(&mut real, &mut imaginary);
            for ((p, re), im) in power.iter_mut().zip(&real).zip(&imaginary) {
                *p = re * re + im * im;
            }

            for filter in &self.filters {
                let mut energy = 0f32;
                for (weight, p) in filter.weights.iter().zip(&power[filter.first..]) {
                    energy += weight * p;
                }
                if self.use_log {
                    if (energy as f64) < ENERGY_FLOOR {
                        energy = ENERGY_FLOOR as f32;
                    }
                    energy = energy.ln();
                }
                features.push(energy);
            }
        }
        features
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Settings used by src/cli.rs.
    const BINS: usize = 80;
    const RATE: usize = 16000;
    const FRAME_LENGTH: usize = 400;
    const SHIFT: usize = 160;

    fn fbank() -> Fbank {
        Fbank::new(BINS, RATE, FRAME_LENGTH, SHIFT, true)
    }

    fn noise(n: usize, amplitude: f32, mut seed: u32) -> Vec<f32> {
        (0..n)
            .map(|_| {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                amplitude * ((seed >> 8) as f32 / 8388608.0 - 1.0)
            })
            .collect()
    }

    fn tone(n: usize, frequency: f32, amplitude: f32) -> Vec<f32> {
        (0..n)
            .map(|i| amplitude * (TAU * (frequency * i as f32) as f64 / RATE as f64).sin() as f32)
            .collect()
    }

    fn is_floor(row: &[f32]) -> bool {
        let floor = 1e-20f32.ln();
        row.iter().all(|&v| v == floor)
    }

    #[track_caller]
    fn check_near(got: f64, want: f64, tolerance: f64) {
        assert!((got - want).abs() <= tolerance, "got {got}, want {want}");
    }

    #[test]
    fn fft_length_is_upper_power_of_two() {
        for (frame_length, want) in [(400, 512), (512, 512), (513, 1024)] {
            let fbank = Fbank::new(40, RATE, frame_length, SHIFT, true);
            assert_eq!(fbank.fft_points, want);
        }
    }

    #[test]
    fn mel_scale_values_and_inverse() {
        check_near(mel_scale(0.0) as f64, 0.0, 1e-6);
        check_near(mel_scale(700.0) as f64, 1127.0 * 2f64.ln(), 1e-3);
        for f in [20.0f32, 440.0, 1000.0, 4000.0, 8000.0] {
            check_near(inverse_mel_scale(mel_scale(f)) as f64, f as f64, 1e-2);
        }
    }

    #[test]
    fn frame_count() {
        let fbank = fbank();
        // 2 s at 16 kHz gives 198 frames, the count that tests/test_run.py expects.
        for (samples, frames) in [(0, 0), (399, 0), (400, 1), (559, 1), (560, 2), (32000, 198)] {
            assert_eq!(fbank.compute(&vec![0.0; samples]).len(), frames * BINS, "{samples}");
        }
    }

    #[test]
    fn silence_gives_log_floor() {
        assert!(is_floor(&fbank().compute(&[0.0; 1600])));
    }

    #[test]
    fn constant_signal_is_removed_as_dc_offset() {
        assert!(is_floor(&fbank().compute(&[1000.0; 1600])));
    }

    #[test]
    fn tone_peaks_in_matching_mel_bin() {
        let mel_low = mel_scale(20.0);
        let mel_delta = (mel_scale(RATE as f32 / 2.0) - mel_low) / (BINS + 1) as f32;
        for f in [300.0, 1000.0, 3000.0, 6000.0] {
            let features = fbank().compute(&tone(4000, f, 10000.0));
            // Bin b is centred on mel_low + (b + 1) * mel_delta.
            let want = ((mel_scale(f) - mel_low) / mel_delta).round() as i64 - 1;
            for row in features.chunks_exact(BINS).skip(1) {
                let peak = (0..BINS).max_by(|&a, &b| row[a].total_cmp(&row[b])).unwrap() as i64;
                assert!((peak - want).abs() <= 1, "{f} Hz: peak in bin {peak}, want {want}");
            }
        }
    }

    #[test]
    fn doubling_amplitude_adds_log_4() {
        let wave = noise(3200, 1000.0, 7);
        let loud: Vec<f32> = wave.iter().map(|s| s * 2.0).collect();
        let (a, b) = (fbank().compute(&wave), fbank().compute(&loud));
        assert_eq!(a.len(), b.len());
        for (a, b) in a.iter().zip(&b) {
            check_near((b - a) as f64, 4f64.ln(), 1e-3);
        }
    }

    #[test]
    fn without_log_returns_mel_energy() {
        let wave = noise(1600, 1000.0, 7);
        let log = fbank().compute(&wave);
        let linear = Fbank::new(BINS, RATE, FRAME_LENGTH, SHIFT, false).compute(&wave);
        assert_eq!(log.len(), linear.len());
        for (linear, log) in linear.iter().zip(&log) {
            assert!(*linear > 0.0);
            check_near(linear.ln() as f64, *log as f64, 1e-4);
        }
    }

    #[test]
    fn frame_only_sees_its_own_samples() {
        // Noise in samples 1600..1760 lies only inside frames 8, 9 and 10.
        let mut wave = vec![0f32; 3200];
        wave[1600..1760].copy_from_slice(&noise(160, 1000.0, 7));
        for (i, row) in fbank().compute(&wave).chunks_exact(BINS).enumerate() {
            assert_eq!(is_floor(row), !(8..=10).contains(&i), "frame {i}");
        }
    }

    #[test]
    fn repeated_compute_is_identical() {
        let fbank = fbank();
        let first = fbank.compute(&noise(1600, 1000.0, 1));
        let second = fbank.compute(&noise(1600, 1000.0, 2));
        let third = fbank.compute(&noise(1600, 1000.0, 1));
        assert_ne!(first, second);
        assert_eq!(first, third);
    }
}

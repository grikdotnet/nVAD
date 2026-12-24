//! Adaptive feature gain: raises the level of quiet input toward a target level
//! by adding 2*ln(gain) to the log-mel features of each frame (before CMVN).
//! Adding 2*ln(g) to every log-mel bin equals multiplying the frame's samples
//! by g, so the audio itself is never changed.
//!
//! Settings are in the units of the command line (dB); levels use the float
//! scale (16-bit value / 32768).

use std::f64::consts::LN_10;

#[derive(Clone, Debug)]
pub struct Settings {
    /// Target frame level, dBFS (RMS).
    pub target_db: f64,
    /// Frames below this level get gain 1, dBFS.
    pub silence_threshold_db: f64,
    /// Time constant when the gain decreases.
    pub attack_ms: f64,
    /// Time constant when the gain increases.
    pub release_ms: f64,
    /// Gain cap, dB.
    pub max_gain_db: f64,
}

impl Default for Settings {
    fn default() -> Self {
        Settings {
            target_db: -23.0,
            silence_threshold_db: -70.0,
            attack_ms: 100.0,
            release_ms: 500.0,
            max_gain_db: 30.0,
        }
    }
}

impl Settings {
    /// True when all values are finite and in range: target <= 0 dBFS,
    /// silence_threshold < target, attack_ms > 0, release_ms > 0, max_gain >= 0.
    pub fn is_valid(&self) -> bool {
        [
            self.target_db,
            self.silence_threshold_db,
            self.attack_ms,
            self.release_ms,
            self.max_gain_db,
        ]
        .iter()
        .all(|v| v.is_finite())
            && self.target_db <= 0.0
            && self.silence_threshold_db < self.target_db
            && self.attack_ms > 0.0
            && self.release_ms > 0.0
            && self.max_gain_db >= 0.0
    }
}

/// RMS of each frame after removing the frame mean, on the float scale.
/// `samples` holds 16-bit scale values.
fn frame_rms(samples: &[f32], frame_length: usize, frame_shift: usize) -> Vec<f64> {
    let rms = |frame: &[f32]| {
        let mut mean = 0f64;
        for &x in frame {
            mean += x as f64;
        }
        mean /= frame_length as f64;
        let mut energy = 0f64;
        for &x in frame {
            let d = x as f64 - mean;
            energy += d * d;
        }
        (energy / frame_length as f64).sqrt() / 32768.0
    };
    samples.windows(frame_length).step_by(frame_shift).map(rms).collect()
}

/// Returns ln(gain) per frame. Silent frames get 0 and do not change the state.
/// Boost only: the gain is limited to [1, max_gain]. The state is smoothed in
/// the log domain (attack when the target falls below it, release otherwise) and
/// starts from the RMS of the non-silent frames within release_ms of the first
/// non-silent frame.
fn frame_log_gains(rms: &[f64], settings: &Settings, frame_shift_ms: f64) -> Vec<f64> {
    let mut out = vec![0f64; rms.len()];
    let target = 10f64.powf(settings.target_db / 20.0);
    let silence = 10f64.powf(settings.silence_threshold_db / 20.0);
    let log_max = settings.max_gain_db * LN_10 / 20.0;
    let wanted = |level: f64| (target / level).ln().clamp(0.0, log_max);

    let Some(first) = rms.iter().position(|&level| level >= silence) else {
        return out;
    };
    let warmup_frames = ((settings.release_ms / frame_shift_ms).ceil() as usize).max(1);
    let mut energy = 0f64;
    let mut count = 0;
    for &level in rms[first..].iter().take(warmup_frames) {
        if level < silence {
            continue;
        }
        energy += level * level;
        count += 1;
    }
    let mut state = wanted((energy / count as f64).sqrt());

    let attack = (-frame_shift_ms / settings.attack_ms).exp();
    let release = (-frame_shift_ms / settings.release_ms).exp();
    for (out, &level) in out.iter_mut().zip(rms) {
        if level < silence {
            continue;
        }
        let goal = wanted(level);
        let a = if goal < state { attack } else { release };
        state = a * state + (1.0 - a) * goal;
        *out = state;
    }
    out
}

/// Adds 2*ln(gain) to all features of each frame. Frames with gain 1 are not
/// changed. `features` holds rows of `dimension` values, one row per frame.
pub fn apply(
    samples: &[f32],
    sample_rate: usize,
    frame_length: usize,
    frame_shift: usize,
    settings: &Settings,
    features: &mut [f32],
    dimension: usize,
) {
    let frame_shift_ms = 1000.0 * frame_shift as f64 / sample_rate as f64;
    let rms = frame_rms(samples, frame_length, frame_shift);
    let log_gains = frame_log_gains(&rms, settings, frame_shift_ms);
    assert_eq!(features.len(), log_gains.len() * dimension, "wrong number of features");
    for (row, log_gain) in features.chunks_exact_mut(dimension).zip(log_gains) {
        let offset = (2.0 * log_gain) as f32;
        if offset == 0.0 {
            continue;
        }
        for f in row {
            *f += offset;
        }
    }
}

#[cfg(test)]
mod tests {
    use std::f64::consts::{E, PI};

    use super::*;
    use crate::fbank::Fbank;

    const BINS: usize = 80;
    const RATE: usize = 16000;
    const FRAME_LENGTH: usize = 400;
    const SHIFT: usize = 160;
    const SHIFT_MS: f64 = 10.0;

    #[track_caller]
    fn check_near(got: f64, want: f64, tolerance: f64) {
        assert!((got - want).abs() <= tolerance, "got {got}, want {want}");
    }

    fn from_db(db: f64) -> f64 {
        10f64.powf(db / 20.0)
    }

    /// Number of samples that give `frames` frames.
    fn samples_for(frames: usize) -> usize {
        FRAME_LENGTH + (frames - 1) * SHIFT
    }

    /// 440 Hz sine whose frame RMS level is `level_db` (whole cycles in a frame of
    /// 400 samples give an exact RMS). `start` is the index of the first sample, so
    /// passages can be joined.
    fn sine(level_db: f64, frames: usize, start: usize) -> Vec<f32> {
        let amplitude = 32768.0 * from_db(level_db) * 2f64.sqrt();
        (start..start + samples_for(frames))
            .map(|i| (amplitude * (2.0 * PI * 440.0 * i as f64 / RATE as f64).sin()) as f32)
            .collect()
    }

    /// Passages (level_db, frames) joined in order. The last passage continues for
    /// 240 samples, so the last frame is complete.
    fn steps(passages: &[(f64, usize)]) -> Vec<f32> {
        let mut samples = Vec::new();
        for &(level, frames) in passages {
            let passage = sine(level, frames + 2, samples.len());
            samples.extend_from_slice(&passage[..frames * SHIFT]);
        }
        let tail = sine(passages.last().unwrap().0, 3, samples.len());
        samples.extend_from_slice(&tail[..FRAME_LENGTH - SHIFT]);
        samples
    }

    fn white_noise(level_db: f64, n: usize) -> Vec<f32> {
        let amplitude = 32768.0 * from_db(level_db) * 3f64.sqrt();
        let mut seed = 11u32;
        (0..n)
            .map(|_| {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                (amplitude * ((seed >> 8) as f64 / 8388608.0 - 1.0)) as f32
            })
            .collect()
    }

    fn rms(samples: &[f32]) -> Vec<f64> {
        frame_rms(samples, FRAME_LENGTH, SHIFT)
    }

    /// ln(gain) for passages of frames with a constant level (level_db, frames).
    fn log_gains(passages: &[(f64, usize)]) -> Vec<f64> {
        let levels: Vec<f64> =
            passages.iter().flat_map(|&(db, frames)| vec![from_db(db); frames]).collect();
        frame_log_gains(&levels, &Settings::default(), SHIFT_MS)
    }

    /// Number of frames until the gain error is at most `initial_error_db` / e.
    fn frames_to_one_over_e(log_gains: &[f64], final_db: f64, initial_error_db: f64) -> f64 {
        let error = |g: &f64| (g * 20.0 / LN_10 - final_db).abs();
        let index = log_gains.iter().position(|g| error(g) <= initial_error_db / E).unwrap();
        (index + 1) as f64
    }

    /// Premise of the design: adding 2*ln(g) to the log-mel bins of a frame equals
    /// multiplying the frame's samples by g.
    #[test]
    fn offset_equals_scaled_samples() {
        let floor = 1e-20f32.ln();
        let mut x = sine(-30.0, 200, 0);
        for (x, n) in x.iter_mut().zip(white_noise(-50.0, samples_for(200))) {
            *x += n;
        }
        let fbank = Fbank::new(BINS, RATE, FRAME_LENGTH, SHIFT, true);
        let base = fbank.compute(&x);
        assert_eq!(base.len(), 200 * BINS);

        let mut largest = 0f64;
        for g in [0.5f64, 2.0] {
            let y: Vec<f32> = x.iter().map(|&s| (s as f64 * g) as f32).collect();
            let scaled = fbank.compute(&y);
            assert_eq!(scaled.len(), base.len());
            let mut compared = 0;
            for (&a, &b) in base.iter().zip(&scaled) {
                if a <= floor || b <= floor {
                    continue;
                }
                largest = largest.max((b as f64 - (a as f64 + 2.0 * g.ln())).abs());
                compared += 1;
            }
            assert!(compared > base.len() / 2);
        }
        assert!(largest <= 1e-3, "largest difference {largest}");
    }

    #[test]
    fn rms_levels() {
        // A sine of amplitude A has level A / sqrt(2).
        for db in [-60.0, -30.0, -6.0] {
            let levels = rms(&sine(db, 20, 0));
            assert_eq!(levels.len(), 20);
            levels.iter().for_each(|&r| check_near(r, from_db(db), 1e-6));
        }
        // Same level in the interior of each passage of a stepped signal.
        let stepped = rms(&steps(&[(-20.0, 30), (-40.0, 30)]));
        assert_eq!(stepped.len(), 60);
        check_near(stepped[10], 0.1, 1e-6);
        check_near(stepped[50], 0.01, 1e-6);
        // A constant offset does not change the level (integer samples: exact in f32).
        let base: Vec<f32> = sine(-30.0, 20, 0).iter().map(|v| v.round()).collect();
        let shifted: Vec<f32> = base.iter().map(|v| v + 2000.0).collect();
        for (a, b) in rms(&base).iter().zip(rms(&shifted)) {
            check_near(*a, b, 1e-9);
        }
        // Zeros give 0.
        assert_eq!(rms(&vec![0.0; samples_for(10)]), [0.0; 10]);
    }

    #[test]
    fn settings() {
        let d = Settings::default();
        assert_eq!(d.target_db, -23.0);
        assert_eq!(d.silence_threshold_db, -70.0);
        assert_eq!(d.attack_ms, 100.0);
        assert_eq!(d.release_ms, 500.0);
        assert_eq!(d.max_gain_db, 30.0);
        assert!(d.is_valid());

        type Field = fn(&mut Settings) -> &mut f64;
        let target: Field = |s| &mut s.target_db;
        let silence: Field = |s| &mut s.silence_threshold_db;
        let attack: Field = |s| &mut s.attack_ms;
        let release: Field = |s| &mut s.release_ms;
        let max_gain: Field = |s| &mut s.max_gain_db;
        let valid_with = |field: Field, value: f64| {
            let mut settings = Settings::default();
            *field(&mut settings) = value;
            settings.is_valid()
        };

        assert!(!valid_with(target, 0.1));
        assert!(!valid_with(silence, d.target_db));
        assert!(!valid_with(silence, -10.0));
        assert!(!valid_with(attack, 0.0));
        assert!(!valid_with(release, 0.0));
        assert!(!valid_with(max_gain, -0.1));
        for value in [f64::NAN, f64::INFINITY, f64::NEG_INFINITY] {
            for field in [target, silence, attack, release, max_gain] {
                assert!(!valid_with(field, value));
            }
        }

        assert!(valid_with(target, 0.0));
        assert!(valid_with(max_gain, 0.0));
        assert!(valid_with(silence, d.target_db.next_down()));
    }

    #[test]
    fn target() {
        // Level above target: no gain at all.
        assert_eq!(log_gains(&[(-10.0, 100)]), [0.0; 100]);
        // 40 dB below target: capped at +30 dB.
        for g in log_gains(&[(-63.0, 100)]) {
            check_near(g, 30.0 * LN_10 / 20.0, 1e-9);
        }
        // Zeros: no gain.
        let zeros = rms(&vec![0.0; samples_for(50)]);
        assert_eq!(frame_log_gains(&zeros, &Settings::default(), SHIFT_MS), [0.0; 50]);
        // Quiet, silence, quiet: the silence keeps the gain state.
        let g = log_gains(&[(-40.0, 100), (-120.0, 30), (-40.0, 100)]);
        assert!(g[99] > 0.0);
        check_near(g[130], g[99], 1e-12);
        assert_eq!(g[100..130], [0.0; 30]);
    }

    #[test]
    fn smoothing() {
        let s = Settings::default();
        // +20 dB step: the gain (20 dB) must fall to 0 dB with the attack time.
        let up = log_gains(&[(-43.0, 400), (-23.0, 200)]);
        check_near(up[399] * 20.0 / LN_10, 20.0, 1e-6);
        check_near(frames_to_one_over_e(&up[400..], 0.0, 20.0), s.attack_ms / SHIFT_MS, 1.0);
        // -20 dB step: the gain must rise from 0 dB to 20 dB with the release time.
        let down = log_gains(&[(-23.0, 400), (-43.0, 400)]);
        check_near(down[399], 0.0, 1e-12);
        check_near(frames_to_one_over_e(&down[400..], 20.0, 20.0), s.release_ms / SHIFT_MS, 1.0);
    }

    #[test]
    fn initial_gain() {
        // Constant level 20 dB below target from the start: frame 0 is already at +20 dB.
        check_near(log_gains(&[(-43.0, 100)])[0], LN_10, 1e-6);
        // 1 s of silence first: the first non-silent frame is at +20 dB.
        let g = log_gains(&[(-120.0, 100), (-43.0, 100)]);
        assert_eq!(g[99], 0.0);
        check_near(g[100], LN_10, 1e-6);
        // Only frames within release_ms of the first non-silent frame count: loud
        // frames after that window do not change the initial gain.
        check_near(log_gains(&[(-43.0, 60), (-10.0, 100)])[0], LN_10, 1e-6);
        // Loud frames inside the window lower the initial gain.
        assert!(log_gains(&[(-43.0, 30), (-10.0, 100)])[0] < LN_10 - 1e-3);
    }

    #[test]
    fn apply_adds_the_offset() {
        let (frames, dimension) = (120, 4);
        // Quiet passage (gain applied), then silence (offset exactly 0).
        let mut samples = sine(-43.0, frames, 0);
        samples[60 * SHIFT..].fill(0.0);
        let original: Vec<f32> =
            (0..frames * dimension).map(|i| 0.25 * (i % 17) as f32 - 3.0).collect();
        let settings = Settings::default();
        let gains = frame_log_gains(&rms(&samples), &settings, SHIFT_MS);

        let mut features = original.clone();
        apply(&samples, RATE, FRAME_LENGTH, SHIFT, &settings, &mut features, dimension);
        let (mut boosted, mut untouched) = (0, 0);
        for (t, gain) in gains.iter().enumerate() {
            let offset = (2.0 * gain) as f32;
            for i in t * dimension..(t + 1) * dimension {
                assert_eq!(features[i], original[i] + offset);
            }
            if offset == 0.0 { untouched += 1 } else { boosted += 1 }
        }
        assert_eq!(gains.len(), frames);
        assert!(boosted > 30);
        assert!(untouched > 30);
    }
}

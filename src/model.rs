//! The embedded model files and the call of the inference engine.

use std::fmt::Display;

use tract::prelude::*;

/// Number of features per frame.
pub const FEATURES: usize = 80;

// build.rs checks these files and copies them to OUT_DIR.
static MODEL: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/firered_vad_non_stream.nnef.tar"));
pub static CMVN_MEANS: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/cmvn_means.bin"));
pub static CMVN_ISTD: &[u8] = include_bytes!(concat!(env!("OUT_DIR"), "/cmvn_istd.bin"));

pub struct Model {
    runnable: Runnable,
}

fn failed(error: impl Display) -> String {
    format!("model failed: {error:#}")
}

impl Model {
    pub fn load() -> Result<Self, String> {
        let nnef = tract::nnef().map_err(failed)?;
        let model = nnef.load_buffer(MODEL).map_err(failed)?;
        Ok(Model { runnable: model.into_runnable().map_err(failed)? })
    }

    /// Returns one speech probability per frame. `features` holds normalized
    /// rows of FEATURES values.
    pub fn run(&self, features: Vec<f32>) -> Result<Vec<f32>, String> {
        let frames = features.len() / FEATURES;
        let input = Tensor::from_slice(&[1, frames, FEATURES], &features).map_err(failed)?;
        drop(features); // the tensor has its own copy
        let output = self.runnable.run([input]).map_err(failed)?;
        let probabilities = output[0].as_slice::<f32>().map_err(failed)?;
        if probabilities.len() != frames {
            return Err(failed(format!("{} values for {frames} frames", probabilities.len())));
        }
        Ok(probabilities.to_vec())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn returns_one_probability_per_frame() {
        let model = Model::load().unwrap();
        for frames in [1, 19, 20, 21, 100] {
            let features = (0..frames * FEATURES).map(|i| (i as f32 * 0.7).sin()).collect();
            let probabilities = model.run(features).unwrap();
            assert_eq!(probabilities.len(), frames);
            assert!(probabilities.iter().all(|p| (0.0..=1.0).contains(p)), "{probabilities:?}");
        }
    }
}

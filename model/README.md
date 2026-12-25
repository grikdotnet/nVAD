---
license: apache-2.0
language:
  - multilingual
library_name: tract
pipeline_tag: voice-activity-detection
base_model: FireRedTeam/FireRedVAD
tags:
  - voice-activity-detection
  - speech-activity-detection
  - vad
  - nnef
  - tract
  - rust
  - audio
---

# nVAD: FireRedVAD for tract

This repository contains the non-streaming [FireRedVAD](https://huggingface.co/FireRedTeam/FireRedVAD) voice activity detection model, converted to the NNEF format (fp32) for the [tract](https://github.com/sonos/tract) inference engine. The model gives a speech probability for every 10 ms of sound.

The conversion script is [`scripts/convert_model.sh`](https://github.com/grikdotnet/nVAD/blob/main/scripts/convert_model.sh).

## Usage

The [nVAD](https://github.com/grikdotnet/nVAD) project embeds this model into a command-line program:

* a single executable of 15 to 17 MB that includes the tract runtime, the model, and the audio pre-processing;
* no dependencies;
* an adaptive volume gain helps detecting quiet speech.

## Results on quiet recordings

VAD models depend on the speech volume and often miss quiet speech. nVAD raises the level of quiet sound frames before detection. Results for 2.5 hours of quiet meeting recordings from the public AMI dataset, measured with nVAD `v1.0`:

| | Without gain | With gain (default) |
|---|---|---|
| Missed speech | 37% | 7% |
| False positive detections | 0.6% | 2.2% |

The gain is a part of the nVAD program, not of the model files. If you run the model files with your own code, you get the results without gain.

## Use the model files

Run the network in Rust with the crates `tract` (version `=0.23.12`, `default-features = false`) and `anyhow`:

```rust
use tract::prelude::*;

/// `features`: rows of 80 normalized values, one row per frame.
fn speech_probabilities(features: &[f32]) -> anyhow::Result<Vec<f32>> {
    let model = tract::nnef()?.load("firered_vad_non_stream.nnef.tar")?.into_runnable()?;
    let input = Tensor::from_slice(&[1, features.len() / 80, 80], features)?;
    let output = model.run([input])?;
    Ok(output[0].as_slice::<f32>()?.to_vec())
}
```

A Rust implementation of the features is in [`src/fbank.rs`](https://github.com/grikdotnet/nVAD/blob/main/src/fbank.rs), and the normalization is in [`src/cmvn.rs`](https://github.com/grikdotnet/nVAD/blob/main/src/cmvn.rs).

## Limitations

* **No streaming.** The model processes the whole recording at once.
* **Memory grows with the recording length.** A 43-minute recording takes 2.6 seconds and 1.0 GB of RAM on Apple M5, or 7.6 seconds and 654 MiB on Windows with Intel I7 gen. 13.

## Source and license

The original weights are [FireRedTeam/FireRedVAD](https://huggingface.co/FireRedTeam/FireRedVAD), file `VAD/model.pth.tar`, revision `7990aaccc6b7aec1e527743bd30201f2c4a03b8c`. 

License: Apache 2.0. FireRedVAD is Copyright 2026 Xiaohongshu (FireRedTeam). See `LICENSE` and `NOTICE`.

The weights in the NCNN format are in the [FireRedVAD-ncnn](https://huggingface.co/grikdotnet/FireRedVAD-ncnn) repository.

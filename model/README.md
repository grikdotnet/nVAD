---
license: apache-2.0
language:
  - multilingual
library_name: ncnn
pipeline_tag: voice-activity-detection
base_model: FireRedTeam/FireRedVAD
tags:
  - voice-activity-detection
  - speech-activity-detection
  - vad
  - ncnn
  - cpp
  - audio
---

# nVAD: FireRedVAD for NCNN

This repository contains the non-streaming [FireRedVAD](https://huggingface.co/FireRedTeam/FireRedVAD) voice activity detection model, converted to the [NCNN](https://github.com/Tencent/ncnn) format (fp32). The model gives a speech probability for every 10 ms of sound.

The conversion script is [`scripts/convert_model.sh`](https://github.com/grikdotnet/nVAD/blob/main/scripts/convert_model.sh).

## Usage

Chec [nVAD](https://github.com/grikdotnet/nVAD) project embeds this model into a command-line program:

* a single executable of 6.5 MB that includes the NCNN runtime, the model, and the audio pre-processing;
* no dependencies;
* an adaptive volume gain helps detecting quiet speech.

## Results on quiet recordings

VAD models depend on the speech volume and often miss quiet speech. nVAD raises the level of quiet sound frames before detection. Results for 2.5 hours of quiet meeting recordings from the public AMI dataset:

| | Without gain | With gain (default) |
|---|---|---|
| Missed speech | 37% | 7% |
| False positive detections | 0.6% | 2.2% |

The gain is a part of the nVAD program, not of the model files. If you run the model files with your own code, you get the results without gain.

## Use the model files

Run the network in C++:

```cpp
#include <ncnn/net.h>
#include <string.h>
#include <vector>

// features: num_frames rows of 80 normalized values
std::vector<float> speech_probabilities(const std::vector<float>& features, int num_frames)
{
    ncnn::Net net;
    if (net.load_param("firered_vad_non_stream.ncnn.param") != 0) return {};
    if (net.load_model("firered_vad_non_stream.ncnn.bin") != 0) return {};

    ncnn::Mat in(80, num_frames);
    memcpy(in.data, features.data(), sizeof(float) * features.size());

    ncnn::Extractor ex = net.create_extractor();
    ex.input("in0", in);
    ncnn::Mat out;
    if (ex.extract("out0", out) != 0) return {};

    const float* p = out;
    return std::vector<float>(p, p + num_frames);
}
```

A C++ implementation of the features is in [`src/frontend/fbank.h`](https://github.com/grikdotnet/nVAD/blob/main/src/frontend/fbank.h).

## Limitations

* **No streaming.** The model processes the whole recording at once.
* **Memory grows with the recording length.** A 43-minute recording takes 7 seconds and 1.7 GB of RAM.

## Source and license

The original weights are [FireRedTeam/FireRedVAD](https://huggingface.co/FireRedTeam/FireRedVAD), file `VAD/model.pth.tar`, revision `7990aaccc6b7aec1e527743bd30201f2c4a03b8c`. 

License: Apache 2.0. FireRedVAD is Copyright 2026 Xiaohongshu (FireRedTeam). See `LICENSE` and `NOTICE`.

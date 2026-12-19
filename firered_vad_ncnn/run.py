#!/usr/bin/env python3
"""Detect speech segments in a WAV file with FireRedVAD running on NCNN.

Command line:
    python3 -m firered_vad_ncnn.run my.wav [options]

Library:
    from firered_vad_ncnn.run import detect_speech
    segments = detect_speech("my.wav")  # [(start_seconds, end_seconds), ...]
"""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import wave

from firered_vad_ncnn.vad_postprocess import VadPostprocessor


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXECUTABLE = ROOT / "build" / "firered_vad"
FRAMES_PER_SECOND = 100
PROBABILITY_LINE = re.compile(r"^(\d+)\t([+\-0-9.eE]+)$")

# FireRedVAD non-streaming defaults; durations in seconds.
DEFAULT_OPTIONS = {
    "threshold": 0.4,
    "smooth_window": 5,
    "min_speech": 0.2,
    "min_silence": 0.2,
    "max_speech": 20.0,
    "merge_silence": 0.0,
    "padding": 0.0,
}


def read_wav_info(path):
    """Check that the file is 16 kHz mono 16-bit PCM WAV and return its parameters."""
    with wave.open(str(path), "rb") as wav:
        info = {
            "sample_rate_hz": wav.getframerate(),
            "channels": wav.getnchannels(),
            "sample_width_bytes": wav.getsampwidth(),
            "total_samples": wav.getnframes(),
            "duration_seconds": wav.getnframes() / wav.getframerate(),
        }
    actual = (info["sample_rate_hz"], info["channels"], info["sample_width_bytes"])
    if actual != (16_000, 1, 2):
        raise ValueError("expected 16 kHz mono 16-bit PCM WAV, got {}".format(actual))
    return info


def run_ncnn(executable, wav_path, gain=True):
    """Run the inference program and return the speech probability of each 10 ms frame.

    gain=False passes --no-gain: the program then does not raise quiet input.
    """
    command = [str(executable), str(wav_path), "--probabilities-only"]
    if not gain:
        command.append("--no-gain")
    completed = subprocess.run(command, check=True, capture_output=True, text=True)
    probabilities = []
    for line in completed.stdout.splitlines():
        match = PROBABILITY_LINE.match(line)
        if not match:
            continue
        index = int(match.group(1))
        if index != len(probabilities):
            raise RuntimeError("non-contiguous NCNN frame index {}".format(index))
        probabilities.append(float(match.group(2)))
    if not probabilities:
        raise RuntimeError("NCNN emitted no probabilities")
    return probabilities


def postprocess_config(threshold, smooth_window, min_speech, min_silence,
                       max_speech, merge_silence, padding):
    """Validate the options and convert them to VadPostprocessor arguments in frames."""
    if not 0 <= threshold <= 1:
        raise ValueError("threshold must be between 0 and 1, got {}".format(threshold))
    if int(smooth_window) != smooth_window or smooth_window < 1:
        raise ValueError("smooth_window must be an integer >= 1, got {}".format(smooth_window))
    for name, value in (("min_speech", min_speech), ("min_silence", min_silence),
                        ("merge_silence", merge_silence), ("padding", padding)):
        if not value >= 0:
            raise ValueError("{} must be >= 0 seconds, got {}".format(name, value))
    if not max_speech > 0:
        raise ValueError("max_speech must be > 0 seconds, got {}".format(max_speech))

    def frames(seconds):
        return int(round(seconds * FRAMES_PER_SECOND))

    return {
        "smooth_window_size": int(smooth_window),
        "speech_threshold": threshold,
        "min_speech_frames": frames(min_speech),
        "max_speech_frames": max(1, frames(max_speech)),
        "min_silence_frames": frames(min_silence),
        "merge_silence_frames": frames(merge_silence),
        "extend_speech_frames": frames(padding),
    }


def detect_speech(wav_path, executable=DEFAULT_EXECUTABLE, gain=True, **options):
    """Return speech segments as a list of (start_seconds, end_seconds).

    Options (seconds unless noted): threshold (0..1), smooth_window (frames),
    min_speech, min_silence, max_speech, merge_silence, padding.
    Defaults are in DEFAULT_OPTIONS.
    gain (default True): the program raises the level of quiet input before
    detection; gain=False turns that off (program option --no-gain).
    """
    unknown = set(options) - set(DEFAULT_OPTIONS)
    if unknown:
        raise TypeError("unknown options: {}".format(", ".join(sorted(unknown))))
    config = postprocess_config(**dict(DEFAULT_OPTIONS, **options))

    info = read_wav_info(wav_path)
    probabilities = run_ncnn(executable, wav_path, gain)
    expected_frames = 1 + (info["total_samples"] - 400) // 160
    if len(probabilities) != expected_frames:
        raise RuntimeError("expected {} frames, got {}".format(expected_frames, len(probabilities)))

    postprocessor = VadPostprocessor(**config)
    decisions = postprocessor.process(probabilities)
    return postprocessor.to_segments(decisions, info["duration_seconds"])


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python3 -m firered_vad_ncnn.run",
        description="Detect speech segments in a 16 kHz mono 16-bit PCM WAV file. "
        "Prints one segment per line: <start>\\t<end> in seconds.",
    )
    parser.add_argument("wav", type=Path, help="input WAV file")
    parser.add_argument("--executable", type=Path, default=DEFAULT_EXECUTABLE,
                        help="inference program (default: build/firered_vad)")
    parser.add_argument("--gain", action=argparse.BooleanOptionalAction, default=True,
                        help="raise the level of quiet input before detection "
                        "(default: on; --no-gain turns it off)")
    parser.add_argument("--json", action="store_true",
                        help="print JSON with the options and segments instead of text")

    seg = parser.add_argument_group(
        "segmentation (defaults: FireRedVAD non-streaming; durations in seconds)")
    seg.add_argument("--threshold", type=float, default=DEFAULT_OPTIONS["threshold"],
                     help="speech probability threshold, 0 to 1 (default: %(default)s)")
    seg.add_argument("--smooth-window", type=int, default=DEFAULT_OPTIONS["smooth_window"],
                     help="probability smoothing window in 10 ms frames (default: %(default)s)")
    seg.add_argument("--min-speech", type=float, default=DEFAULT_OPTIONS["min_speech"],
                     help="drop speech shorter than this (default: %(default)s)")
    seg.add_argument("--min-silence", type=float, default=DEFAULT_OPTIONS["min_silence"],
                     help="a pause must last this long to end a segment (default: %(default)s)")
    seg.add_argument("--max-speech", type=float, default=DEFAULT_OPTIONS["max_speech"],
                     help="split segments longer than this (default: %(default)s)")
    seg.add_argument("--merge-silence", type=float, default=DEFAULT_OPTIONS["merge_silence"],
                     help="join segments separated by a shorter pause (default: %(default)s)")
    seg.add_argument("--padding", type=float, default=DEFAULT_OPTIONS["padding"],
                     help="extend each segment on both sides (default: %(default)s)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    options = {name: getattr(args, name) for name in DEFAULT_OPTIONS}
    try:
        postprocess_config(**options)
    except ValueError as error:
        parser.error(str(error))

    segments = detect_speech(args.wav, args.executable, gain=args.gain, **options)
    if args.json:
        # One segment per line keeps the output readable.
        rows = ",\n    ".join(json.dumps(list(segment)) for segment in segments)
        sys.stdout.write('{{\n  "wav": {},\n  "options": {},\n  "segments": [{}]\n}}\n'.format(
            json.dumps(str(args.wav)),
            json.dumps(dict(options, gain=args.gain)),
            "\n    " + rows + "\n  " if segments else "",
        ))
    else:
        for start, end in segments:
            print("{:.3f}\t{:.3f}".format(start, end))


if __name__ == "__main__":
    main()

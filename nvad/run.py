#!/usr/bin/env python3
"""Detect speech segments in a WAV file with FireRedVAD running on NCNN.

Command line:
    python3 -m nvad.run my.wav [options]

Library:
    from nvad.run import detect_speech
    segments = detect_speech("my.wav")  # [(start_seconds, end_seconds), ...]
"""

import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

from nvad.vad_postprocess import VadPostprocessor


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXECUTABLE = ROOT / "build" / ("nvad.exe" if sys.platform == "win32" else "nvad")
FRAMES_PER_SECOND = 100
PROBABILITY_LINE = re.compile(r"^(\d+)\t([+\-0-9.eE]+)$")

# WAV encodings the program reads: (format code, bits per sample).
WAVE_FORMAT_PCM = 1
WAVE_FORMAT_IEEE_FLOAT = 3
WAVE_FORMAT_EXTENSIBLE = 0xFFFE
SUPPORTED_ENCODINGS = {(WAVE_FORMAT_PCM, 8), (WAVE_FORMAT_PCM, 16), (WAVE_FORMAT_PCM, 32),
                       (WAVE_FORMAT_IEEE_FLOAT, 32)}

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
    """Read the WAV header, check that the program accepts the file, and return its parameters.

    Accepted, as in the program (src/frontend/wav.h): 16 kHz; PCM 8/16/32-bit
    or IEEE float 32-bit, also inside WAVE_FORMAT_EXTENSIBLE; any number of
    channels. total_samples counts samples per channel.
    """
    with open(path, "rb") as file:
        riff = file.read(12)
        if len(riff) != 12 or riff[:4] != b"RIFF" or riff[8:] != b"WAVE":
            raise ValueError("{}: not a RIFF/WAVE file".format(path))
        fmt = None
        while True:
            header = file.read(8)
            if len(header) != 8:
                raise ValueError("{}: no data chunk".format(path))
            chunk_id, size = header[:4], struct.unpack("<I", header[4:])[0]
            if chunk_id == b"fmt ":
                fmt = file.read(size)
                if size < 16 or len(fmt) != size:
                    raise ValueError("{}: invalid fmt chunk".format(path))
                file.seek(size & 1, 1)
            elif chunk_id == b"data":
                if fmt is None:
                    raise ValueError("{}: data chunk comes before fmt chunk".format(path))
                data_size = size
                break
            else:
                file.seek(size + (size & 1), 1)

    encoding, channels, sample_rate = struct.unpack("<HHI", fmt[:8])
    bits = struct.unpack("<H", fmt[14:16])[0]
    if encoding == WAVE_FORMAT_EXTENSIBLE:
        if len(fmt) < 40:
            raise ValueError("{}: WAVE_FORMAT_EXTENSIBLE fmt chunk is too short".format(path))
        encoding = struct.unpack("<H", fmt[24:26])[0]
    if (encoding, bits) not in SUPPORTED_ENCODINGS:
        raise ValueError("{}: unsupported WAV encoding: format {}, {} bits; "
                         "expected PCM 8/16/32-bit or float 32-bit".format(path, encoding, bits))
    if channels < 1:
        raise ValueError("{}: invalid channel count {}".format(path, channels))
    if sample_rate != 16_000:
        raise ValueError("{}: sample rate is {} Hz, expected 16000 Hz".format(path, sample_rate))
    total_samples = data_size // (bits // 8 * channels)
    return {
        "sample_rate_hz": sample_rate,
        "channels": channels,
        "sample_width_bytes": bits // 8,
        "total_samples": total_samples,
        "duration_seconds": total_samples / sample_rate,
    }


def run_ncnn(executable, wav_path, gain=True):
    """Run the inference program and return the speech probability of each 10 ms frame.

    gain=False passes --no-gain: the program then does not raise quiet input.
    """
    command = [str(executable), str(wav_path), "--probabilities-only"]
    if not gain:
        command.append("--no-gain")
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError("{} failed with status {}: {}".format(
            executable, completed.returncode, completed.stderr.strip()))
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


def detect_speech(wav_path, executable=DEFAULT_EXECUTABLE, gain=True, frames=False, **options):
    """Return speech segments as a list of (start_seconds, end_seconds).

    frames=True returns (start_frame, end_frame) instead: 10 ms frame indices,
    the same as the "frame" column of the program; end_frame is the first frame
    after the segment.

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
    if frames:
        return postprocessor.to_frame_segments(decisions)
    return postprocessor.to_segments(decisions, info["duration_seconds"])


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python3 -m nvad.run",
        description="Detect speech segments in a 16 kHz WAV file "
        "(PCM 8/16/32-bit or float 32-bit; channels are averaged to mono). "
        "Prints one segment per line: <start>\\t<end> in seconds "
        "(or in frames with --frames).",
    )
    parser.add_argument("wav", type=Path, help="input WAV file")
    parser.add_argument("--executable", type=Path, metavar="PATH", default=DEFAULT_EXECUTABLE,
                        help="inference program (default: build/nvad)")
    parser.add_argument("--no-gain", dest="gain", action="store_false",
                        help="do not raise the level of quiet input before detection "
                        "(the gain is on by default)")
    parser.add_argument("--frames", action="store_true",
                        help="print segments as 10 ms frame indices <start>\\t<end> instead of "
                        "seconds; <end> is the first frame after the segment")
    parser.add_argument("--json", action="store_true",
                        help="print JSON with the options and segments instead of text")

    seg = parser.add_argument_group(
        "segmentation (defaults: FireRedVAD non-streaming; durations in seconds)")
    seg.add_argument("--threshold", type=float, metavar="P", default=DEFAULT_OPTIONS["threshold"],
                     help="speech probability threshold, 0 to 1 (default: %(default)s)")
    seg.add_argument("--smooth-window", type=int, metavar="FRAMES",
                     default=DEFAULT_OPTIONS["smooth_window"],
                     help="probability smoothing window in 10 ms frames (default: %(default)s)")
    seg.add_argument("--min-speech", type=float, metavar="SEC",
                     default=DEFAULT_OPTIONS["min_speech"],
                     help="drop speech shorter than this (default: %(default)s)")
    seg.add_argument("--min-silence", type=float, metavar="SEC",
                     default=DEFAULT_OPTIONS["min_silence"],
                     help="a pause must last this long to end a segment (default: %(default)s)")
    seg.add_argument("--max-speech", type=float, metavar="SEC",
                     default=DEFAULT_OPTIONS["max_speech"],
                     help="split segments longer than this (default: %(default)s)")
    seg.add_argument("--merge-silence", type=float, metavar="SEC",
                     default=DEFAULT_OPTIONS["merge_silence"],
                     help="join segments separated by a shorter pause (default: %(default)s)")
    seg.add_argument("--padding", type=float, metavar="SEC",
                     default=DEFAULT_OPTIONS["padding"],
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

    try:
        segments = detect_speech(args.wav, args.executable, gain=args.gain,
                                 frames=args.frames, **options)
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit("error: {}".format(error))
    if args.json:
        # One segment per line keeps the output readable.
        rows = ",\n    ".join(json.dumps(list(segment)) for segment in segments)
        sys.stdout.write('{{\n  "wav": {},\n  "options": {},\n  "segments": [{}]\n}}\n'.format(
            json.dumps(str(args.wav)),
            json.dumps(dict(options, gain=args.gain, frames=args.frames)),
            "\n    " + rows + "\n  " if segments else "",
        ))
    elif args.frames:
        for start, end in segments:
            print("{}\t{}".format(start, end))
    else:
        for start, end in segments:
            print("{:.3f}\t{:.3f}".format(start, end))


if __name__ == "__main__":
    main()

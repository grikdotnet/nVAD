"""Dependency-free port of FireRedVAD's non-streaming VAD postprocessor."""


class VadPostprocessor:
    FRAME_SHIFT_SECONDS = 0.01
    FRAME_LENGTH_SECONDS = 0.025

    def __init__(
        self,
        smooth_window_size=5,
        speech_threshold=0.4,
        min_speech_frames=20,
        max_speech_frames=2000,
        min_silence_frames=20,
        merge_silence_frames=0,
        extend_speech_frames=0,
    ):
        self.smooth_window_size = max(1, smooth_window_size)
        self.speech_threshold = speech_threshold
        self.min_speech_frames = min_speech_frames
        self.max_speech_frames = max_speech_frames
        self.min_silence_frames = min_silence_frames
        self.merge_silence_frames = merge_silence_frames
        self.extend_speech_frames = extend_speech_frames

    def process(self, raw_probabilities):
        if not raw_probabilities:
            return []
        smoothed = self._smooth_probabilities(raw_probabilities)
        binary = [int(probability >= self.speech_threshold) for probability in smoothed]
        decisions = self._state_machine(binary)
        decisions = self._fix_smoothing_start(decisions)
        decisions = self._merge_short_silences(decisions)
        decisions = self._extend_speech(decisions)
        return self._split_long_speech(decisions, raw_probabilities)

    @staticmethod
    def to_frame_segments(decisions):
        """Speech runs as (start_frame, end_frame): end_frame is the first frame
        after the run, so a run covers frames start_frame .. end_frame - 1."""
        segments = []
        speech_start = None
        for frame, decision in enumerate(decisions):
            if decision == 1 and speech_start is None:
                speech_start = frame
            elif decision == 0 and speech_start is not None:
                segments.append((speech_start, frame))
                speech_start = None
        if speech_start is not None:
            segments.append((speech_start, len(decisions)))
        return segments

    def to_segments(self, decisions, wav_duration=None):
        segments = []
        speech_start = None
        for frame, decision in enumerate(decisions):
            if decision == 1 and speech_start is None:
                speech_start = frame
            elif decision == 0 and speech_start is not None:
                segments.append(
                    (speech_start * self.FRAME_SHIFT_SECONDS, frame * self.FRAME_SHIFT_SECONDS)
                )
                speech_start = None
        if speech_start is not None:
            end = len(decisions) * self.FRAME_SHIFT_SECONDS + self.FRAME_LENGTH_SECONDS
            if wav_duration is not None:
                end = min(end, wav_duration)
            segments.append((speech_start * self.FRAME_SHIFT_SECONDS, end))
        return [(round(start, 3), round(end, 3)) for start, end in segments]

    def _smooth_probabilities(self, probabilities):
        if self.smooth_window_size <= 1:
            return list(probabilities)
        smoothed = []
        for index in range(len(probabilities)):
            start = max(0, index - self.smooth_window_size + 1)
            window = probabilities[start : index + 1]
            smoothed.append(sum(window) / len(window))
        return smoothed

    def _state_machine(self, binary):
        decisions = [0] * len(binary)
        state = "silence"
        speech_start = -1
        silence_start = -1
        for frame, is_speech in enumerate(binary):
            if state == "silence":
                if is_speech:
                    state = "possible_speech"
                    speech_start = frame
            elif state == "possible_speech":
                if is_speech:
                    if frame - speech_start >= self.min_speech_frames:
                        state = "speech"
                        decisions[speech_start:frame] = [1] * (frame - speech_start)
                else:
                    state = "silence"
                    speech_start = -1
            elif state == "speech":
                if not is_speech:
                    state = "possible_silence"
                    silence_start = frame
            elif state == "possible_silence":
                if not is_speech:
                    if frame - silence_start >= self.min_silence_frames:
                        state = "silence"
                        speech_start = -1
                else:
                    state = "speech"
                    silence_start = -1
            decisions[frame] = int(state in ("speech", "possible_silence"))
        return decisions

    def _fix_smoothing_start(self, decisions):
        fixed = list(decisions)
        for frame, decision in enumerate(decisions):
            if frame > 0 and decisions[frame - 1] == 0 and decision == 1:
                start = max(0, frame - self.smooth_window_size)
                fixed[start:frame] = [1] * (frame - start)
        return fixed

    def _merge_short_silences(self, decisions):
        if self.merge_silence_frames <= 0:
            return decisions
        merged = list(decisions)
        silence_start = None
        for frame, decision in enumerate(decisions):
            if frame > 0 and decisions[frame - 1] == 1 and decision == 0:
                silence_start = frame
            elif frame > 0 and decisions[frame - 1] == 0 and decision == 1 and silence_start is not None:
                if frame - silence_start < self.merge_silence_frames:
                    merged[silence_start:frame] = [1] * (frame - silence_start)
                silence_start = None
        return merged

    def _extend_speech(self, decisions):
        if self.extend_speech_frames <= 0:
            return decisions
        extended = list(decisions)
        for frame, decision in enumerate(decisions):
            if decision:
                start = max(0, frame - self.extend_speech_frames)
                end = min(len(decisions), frame + self.extend_speech_frames + 1)
                extended[start:end] = [1] * (end - start)
        return extended

    def _split_long_speech(self, decisions, probabilities):
        split = list(decisions)
        for start_seconds, end_seconds in self.to_segments(decisions):
            start = int(start_seconds / self.FRAME_SHIFT_SECONDS)
            end = int(end_seconds / self.FRAME_SHIFT_SECONDS)
            segment_probabilities = probabilities[start:end]
            offset = 0
            while len(segment_probabilities) - offset > self.max_speech_frames:
                window_start = offset + self.max_speech_frames // 2
                window_end = min(len(segment_probabilities), offset + self.max_speech_frames)
                window = segment_probabilities[window_start:window_end]
                minimum = window_start + min(range(len(window)), key=window.__getitem__)
                split[start + minimum] = 0
                offset = minimum + 1
        return split

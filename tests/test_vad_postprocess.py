import unittest

from nvad.vad_postprocess import VadPostprocessor


class VadPostprocessorTest(unittest.TestCase):
    def test_rejects_short_speech_and_short_silence(self):
        processor = VadPostprocessor(
            smooth_window_size=1,
            speech_threshold=0.4,
            min_speech_frames=3,
            max_speech_frames=100,
            min_silence_frames=3,
        )
        probabilities = [0.0, 0.9, 0.9, 0.0, 0.9, 0.9, 0.9, 0.9, 0.0, 0.0, 0.0, 0.0]
        self.assertEqual(processor.process(probabilities), [0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 0])

    def test_trailing_speech_uses_wav_duration(self):
        processor = VadPostprocessor(
            smooth_window_size=1,
            speech_threshold=0.4,
            min_speech_frames=1,
            max_speech_frames=100,
            min_silence_frames=1,
        )
        decisions = processor.process([0.0, 0.8, 0.8])
        self.assertEqual(processor.to_segments(decisions, wav_duration=0.03), [(0.0, 0.03)])

    def test_frame_segments_end_at_first_frame_after_speech(self):
        decisions = [0, 1, 1, 0, 0, 1, 1, 1]
        self.assertEqual(VadPostprocessor.to_frame_segments(decisions), [(1, 3), (5, 8)])
        self.assertEqual(VadPostprocessor.to_frame_segments([0, 0]), [])

    def test_smoothing_recovers_fire_red_start_frames(self):
        processor = VadPostprocessor(
            smooth_window_size=3,
            speech_threshold=0.4,
            min_speech_frames=1,
            max_speech_frames=100,
            min_silence_frames=1,
        )
        decisions = processor.process([0.0, 0.9, 0.9, 0.9, 0.0, 0.0])
        self.assertEqual(decisions[:4], [1, 1, 1, 1])

    def test_splits_long_speech_at_lowest_probability_in_latter_half(self):
        processor = VadPostprocessor(
            smooth_window_size=1,
            speech_threshold=0.4,
            min_speech_frames=1,
            max_speech_frames=4,
            min_silence_frames=1,
        )
        probabilities = [0.9, 0.8, 0.7, 0.41, 0.9, 0.8, 0.7, 0.6]
        decisions = processor.process(probabilities)
        self.assertEqual(decisions[3], 0)


if __name__ == "__main__":
    unittest.main()

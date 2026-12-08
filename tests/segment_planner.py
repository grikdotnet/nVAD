"""Turn raw activity intervals into padded, bounded final segments."""

from vad_eval import normalize_intervals


def plan_segments(
    activity_intervals,
    total_samples,
    max_segment_samples,
    merge_gap_samples,
    padding_samples,
):
    activity = normalize_intervals(activity_intervals, total_samples)
    if not activity:
        return []

    merged = []
    start, end = activity[0]
    for next_start, next_end in activity[1:]:
        gap = next_start - end
        candidate_span = next_end - start
        if gap <= merge_gap_samples and candidate_span <= max_segment_samples:
            end = next_end
        else:
            merged.append((start, end))
            start, end = next_start, next_end
    merged.append((start, end))

    padded = [
        [max(0, start - padding_samples), min(total_samples, end + padding_samples)]
        for start, end in merged
    ]
    for index in range(1, len(padded)):
        if padded[index - 1][1] > padded[index][0]:
            boundary = round((merged[index - 1][1] + merged[index][0]) / 2)
            padded[index - 1][1] = boundary
            padded[index][0] = boundary
    return [tuple(interval) for interval in padded]

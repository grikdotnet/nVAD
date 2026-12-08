"""Sample-exact interval correlation metrics for VAD output."""

import math


DEFAULT_GATES = {
    "precision": 0.98,
    "recall": 0.85,
    "f1": 0.90,
    "silence_recall": 0.50,
    "min_segment_coverage": 0.70,
    "max_endpoint_error_seconds": 1.50,
}


def _clip_intervals(intervals, total_samples):
    normalized = []
    for start, end in intervals:
        if not math.isfinite(start) or not math.isfinite(end):
            raise ValueError("interval endpoints must be finite")
        if start > end:
            raise ValueError("interval start must not exceed end")
        clipped_start = max(0, min(total_samples, int(round(start))))
        clipped_end = max(0, min(total_samples, int(round(end))))
        if clipped_start < clipped_end:
            normalized.append((clipped_start, clipped_end))

    return sorted(normalized)


def normalize_intervals(intervals, total_samples):
    """Validate, clip, sort, and union half-open sample intervals."""
    normalized = _clip_intervals(intervals, total_samples)
    union = []
    for start, end in normalized:
        if union and start <= union[-1][1]:
            union[-1] = (union[-1][0], max(union[-1][1], end))
        else:
            union.append((start, end))
    return union


def _duration(intervals):
    return sum(end - start for start, end in intervals)


def _intersection_duration(left, right):
    total = 0
    i = 0
    j = 0
    while i < len(left) and j < len(right):
        start = max(left[i][0], right[j][0])
        end = min(left[i][1], right[j][1])
        if start < end:
            total += end - start
        if left[i][1] <= right[j][1]:
            i += 1
        else:
            j += 1
    return total


def _safe_ratio(numerator, denominator):
    return numerator / denominator if denominator else 0.0


def evaluate_intervals(
    predictions,
    references,
    total_samples,
    sample_rate,
    gates=None,
):
    """Compare predicted and reference sample intervals and apply quality gates."""
    gates = dict(DEFAULT_GATES if gates is None else gates)
    pred_items = _clip_intervals(predictions, total_samples)
    pred = normalize_intervals(pred_items, total_samples)
    ref_items = _clip_intervals(references, total_samples)
    ref = normalize_intervals(ref_items, total_samples)

    pred_samples = _duration(pred)
    ref_samples = _duration(ref)
    intersection = _intersection_duration(pred, ref)
    union_samples = pred_samples + ref_samples - intersection
    false_positive = pred_samples - intersection
    negative_samples = total_samples - ref_samples
    true_negative = max(0, negative_samples - false_positive)

    precision = _safe_ratio(intersection, pred_samples)
    recall = _safe_ratio(intersection, ref_samples)
    f1 = _safe_ratio(2 * intersection, pred_samples + ref_samples)
    iou = _safe_ratio(intersection, union_samples)
    silence_recall = _safe_ratio(true_negative, negative_samples)

    per_segment = []
    endpoint_errors = []
    for index, (ref_start, ref_end) in enumerate(ref_items):
        overlaps = [
            (max(ref_start, start), min(ref_end, end), start, end)
            for start, end in pred_items
            if max(ref_start, start) < min(ref_end, end)
        ]
        overlap_samples = sum(end - start for start, end, _, _ in overlaps)
        if overlaps:
            predicted_start = min(item[2] for item in overlaps)
            predicted_end = max(item[3] for item in overlaps)
            onset_error = abs(predicted_start - ref_start) / sample_rate
            offset_error = abs(predicted_end - ref_end) / sample_rate
            endpoint_errors.extend([onset_error, offset_error])
        else:
            onset_error = None
            offset_error = None
        per_segment.append(
            {
                "index": index,
                "start_sample": ref_start,
                "end_sample": ref_end,
                "overlap_samples": overlap_samples,
                "coverage": _safe_ratio(overlap_samples, ref_end - ref_start),
                "hit": bool(overlaps),
                "onset_error_seconds": onset_error,
                "offset_error_seconds": offset_error,
            }
        )

    min_coverage = min((segment["coverage"] for segment in per_segment), default=0.0)
    hit_count = sum(segment["hit"] for segment in per_segment)
    max_endpoint_error = max(endpoint_errors, default=0.0)

    fail_reasons = []
    for metric in ("precision", "recall", "f1", "silence_recall"):
        value = locals()[metric]
        if value < gates[metric]:
            fail_reasons.append("{} {:.6f} < {:.6f}".format(metric, value, gates[metric]))
    if hit_count != len(ref_items):
        fail_reasons.append("hit_count {} < {}".format(hit_count, len(ref_items)))
    if min_coverage < gates["min_segment_coverage"]:
        fail_reasons.append(
            "min_segment_coverage {:.6f} < {:.6f}".format(
                min_coverage, gates["min_segment_coverage"]
            )
        )
    if (
        gates["max_endpoint_error_seconds"] is not None
        and max_endpoint_error > gates["max_endpoint_error_seconds"]
    ):
        fail_reasons.append(
            "max_endpoint_error_seconds {:.6f} > {:.6f}".format(
                max_endpoint_error, gates["max_endpoint_error_seconds"]
            )
        )

    return {
        "total_samples": total_samples,
        "reference_samples": ref_samples,
        "predicted_samples": pred_samples,
        "intersection_samples": intersection,
        "false_positive_samples": false_positive,
        "true_negative_samples": true_negative,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "iou": iou,
        "silence_recall": silence_recall,
        "balanced_accuracy": (recall + silence_recall) / 2,
        "outside_seconds": false_positive / sample_rate,
        "hit_count": hit_count,
        "segment_count": len(ref_items),
        "min_segment_coverage": min_coverage,
        "max_endpoint_error_seconds": max_endpoint_error,
        "per_segment": per_segment,
        "gates": gates,
        "passed": not fail_reasons,
        "fail_reasons": fail_reasons,
    }

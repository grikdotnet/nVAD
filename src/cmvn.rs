//! Normalization of the features with the statistics of the training data (CMVN).

/// Reads little-endian float32 values. Returns None when the size is not a
/// multiple of 4 bytes.
pub fn parse(bytes: &[u8]) -> Option<Vec<f32>> {
    let (values, rest) = bytes.as_chunks::<4>();
    rest.is_empty().then(|| values.iter().map(|b| f32::from_le_bytes(*b)).collect())
}

/// Normalizes features in place: f = (f - mean) * istd, per dimension.
/// `features` holds rows of `means.len()` values.
pub fn apply(means: &[f32], istd: &[f32], features: &mut [f32]) {
    assert_eq!(means.len(), istd.len(), "the CMVN statistics have different sizes");
    for row in features.chunks_exact_mut(means.len()) {
        for ((f, mean), istd) in row.iter_mut().zip(means).zip(istd) {
            *f = (*f - mean) * istd;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::{CMVN_ISTD, CMVN_MEANS};

    #[test]
    fn parse_reads_float32_values() {
        let bytes: Vec<u8> = [1.5f32, -2.0, 3.25].iter().flat_map(|v| v.to_le_bytes()).collect();
        assert_eq!(parse(&bytes), Some(vec![1.5, -2.0, 3.25]));
    }

    #[test]
    fn parse_rejects_partial_float() {
        assert_eq!(parse(&[0; 6]), None); // 1.5 floats
    }

    #[test]
    fn model_statistics_have_80_dimensions() {
        let means = parse(CMVN_MEANS).unwrap();
        let istd = parse(CMVN_ISTD).unwrap();
        assert_eq!(means.len(), 80);
        assert_eq!(istd.len(), 80);
        assert!(istd.iter().all(|&s| s > 0.0));
    }

    #[test]
    fn apply_normalizes_each_dimension() {
        let mut features = [3.0, 14.0, 1.0, 0.0]; // two frames
        apply(&[1.0, 10.0], &[2.0, 0.5], &mut features);
        assert_eq!(features, [4.0, 2.0, 0.0, -5.0]);
    }

    #[test]
    #[should_panic(expected = "different sizes")]
    fn apply_rejects_statistics_of_different_sizes() {
        apply(&[1.0, 2.0], &[2.0], &mut [3.0, 4.0]);
    }
}

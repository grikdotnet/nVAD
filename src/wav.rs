//! WAV reader. Supported encodings: PCM 8-bit (unsigned), 16-bit, 32-bit; IEEE
//! float 32-bit; the same inside WAVE_FORMAT_EXTENSIBLE.
//!
//! Samples are returned on the 16-bit scale (-32768..32767) whatever the
//! encoding, because the features and the CMVN statistics assume that scale.
//! The reader accepts any sample rate; the caller checks it.

use std::io::{Read, Seek, SeekFrom};

const FORMAT_PCM: u16 = 1;
const FORMAT_FLOAT: u16 = 3;
const FORMAT_EXTENSIBLE: u16 = 0xFFFE;

#[derive(Debug)]
pub struct Wav {
    pub channels: u16,
    pub sample_rate: u32,
    pub bits_per_sample: u16,
    /// Interleaved samples of all channels.
    pub samples: Vec<f32>,
}

fn le16(bytes: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([bytes[at], bytes[at + 1]])
}

fn le32(bytes: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]])
}

/// Reads up to `size` bytes. A read error counts as the end of the file. Memory
/// is allocated only for bytes that exist, whatever size the header claims.
fn read_bytes(reader: &mut impl Read, size: u64) -> Vec<u8> {
    let mut bytes = Vec::new();
    let _ = reader.take(size).read_to_end(&mut bytes);
    bytes
}

/// Fills the buffer. Returns false when the file ends before that.
fn read_exact(reader: &mut impl Read, buffer: &mut [u8]) -> bool {
    reader.read_exact(buffer).is_ok()
}

impl Wav {
    /// Parses a RIFF/WAVE file. The error is a message for the user.
    pub fn read(reader: &mut (impl Read + Seek)) -> Result<Wav, String> {
        let mut riff = [0; 12];
        if !read_exact(reader, &mut riff) || &riff[..4] != b"RIFF" || &riff[8..] != b"WAVE" {
            return Err("Invalid WAV file format".into());
        }

        let mut fmt: Option<Format> = None;
        loop {
            let mut chunk = [0; 8];
            if !read_exact(reader, &mut chunk) {
                return Err("Failed to find data chunk".into());
            }
            let size = le32(&chunk, 4);
            let mut skip = u64::from(size & 1); // chunks are padded to even size
            match &chunk[..4] {
                b"fmt " => fmt = Some(Format::read(reader, size)?),
                b"data" => {
                    let fmt = fmt.ok_or("data chunk comes before fmt chunk")?;
                    return fmt.read_samples(reader, size);
                }
                _ => skip += u64::from(size), // LIST, fact, ...
            }
            // The largest value of `skip` is 2^32, so it fits into i64. A pipe
            // cannot seek, but works when nothing has to be skipped.
            if skip > 0 && reader.seek(SeekFrom::Current(skip as i64)).is_err() {
                return Err("Failed to seek over chunk".into());
            }
        }
    }

    /// Averages the channels.
    pub fn into_mono(self) -> Vec<f32> {
        let channels = usize::from(self.channels);
        let average = |frame: &[f32]| {
            let mut sum = 0f32;
            for v in frame {
                sum += v;
            }
            sum / channels as f32
        };
        self.samples.chunks_exact(channels).map(average).collect()
    }
}

/// The fields of the fmt chunk.
struct Format {
    encoding: u16,
    channels: u16,
    sample_rate: u32,
    bits_per_sample: u16,
}

impl Format {
    fn read(reader: &mut impl Read, size: u32) -> Result<Format, String> {
        if size < 16 {
            return Err(format!("fmt chunk is too short: {size} bytes"));
        }
        let fmt = read_bytes(reader, size.into());
        if fmt.len() as u64 != u64::from(size) {
            return Err("Truncated fmt chunk".into());
        }
        let mut encoding = le16(&fmt, 0);
        if encoding == FORMAT_EXTENSIBLE {
            // cbSize(2) validBits(2) channelMask(4) subFormat GUID(16): the
            // first two GUID bytes hold the real format code.
            if size < 40 {
                return Err("WAVE_FORMAT_EXTENSIBLE fmt chunk is too short".into());
            }
            encoding = le16(&fmt, 24);
        }
        Ok(Format {
            encoding,
            channels: le16(&fmt, 2),
            sample_rate: le32(&fmt, 4),
            bits_per_sample: le16(&fmt, 14),
        })
    }

    fn read_samples(self, reader: &mut impl Read, size: u32) -> Result<Wav, String> {
        let decode: fn(&[u8]) -> f32 = match (self.encoding, self.bits_per_sample) {
            (FORMAT_PCM, 8) => |b| (i32::from(b[0]) - 128) as f32 * 256.0,
            (FORMAT_PCM, 16) => |b| f32::from(le16(b, 0) as i16),
            (FORMAT_PCM, 32) => |b| le32(b, 0) as i32 as f32 / 65536.0,
            (FORMAT_FLOAT, 32) => |b| f32::from_bits(le32(b, 0)) * 32768.0,
            (encoding, bits) => {
                return Err(format!("unsupported WAV encoding: format {encoding}, {bits} bits"));
            }
        };
        if self.channels == 0 {
            return Err("invalid channel count: 0".into());
        }
        let bytes_per_sample = self.bits_per_sample / 8;
        let block = u32::from(bytes_per_sample) * u32::from(self.channels);
        // A partial sample frame at the end is ignored.
        let expected = u64::from(size - size % block);
        let raw = read_bytes(reader, expected);
        if raw.len() as u64 != expected {
            return Err(format!(
                "Truncated data chunk: expected {expected} bytes, got {}",
                raw.len()
            ));
        }
        Ok(Wav {
            channels: self.channels,
            sample_rate: self.sample_rate,
            bits_per_sample: self.bits_per_sample,
            samples: raw.chunks_exact(bytes_per_sample.into()).map(decode).collect(),
        })
    }
}

#[cfg(test)]
mod tests {
    use std::io::{Cursor, ErrorKind};

    use super::*;

    /// Parts of a WAV file. `extra_chunk` is placed between "fmt " and "data" (for
    /// example a LIST chunk written by many audio tools). `fmt_tail` is appended to
    /// the 16-byte fmt chunk body.
    struct File<'a> {
        channels: u16,
        sample_rate: u32,
        bits: u16,
        samples: &'a [u8],
        extra_chunk: &'a [u8],
        format: u16,
        fmt_tail: &'a [u8],
    }

    const MONO: File = File {
        channels: 1,
        sample_rate: 16000,
        bits: 16,
        samples: &[],
        extra_chunk: &[],
        format: 1,
        fmt_tail: &[],
    };

    impl File<'_> {
        fn bytes(&self) -> Vec<u8> {
            let block = self.channels * self.bits / 8;
            let mut fmt = Vec::new();
            fmt.extend(self.format.to_le_bytes());
            fmt.extend(self.channels.to_le_bytes());
            fmt.extend(self.sample_rate.to_le_bytes());
            fmt.extend((self.sample_rate * u32::from(block)).to_le_bytes());
            fmt.extend(block.to_le_bytes());
            fmt.extend(self.bits.to_le_bytes());
            fmt.extend(self.fmt_tail);

            let mut body = b"WAVE".to_vec();
            body.extend(chunk(b"fmt ", &fmt));
            body.extend(self.extra_chunk);
            body.extend(b"data");
            body.extend((self.samples.len() as u32).to_le_bytes());
            body.extend(self.samples);
            [b"RIFF", &(body.len() as u32).to_le_bytes()[..], &body].concat()
        }

        fn read(&self) -> Result<Wav, String> {
            read(&self.bytes())
        }
    }

    /// A chunk with a header and, for an odd size, a padding byte.
    fn chunk(name: &[u8; 4], body: &[u8]) -> Vec<u8> {
        let mut bytes = [name, &(body.len() as u32).to_le_bytes()[..], body].concat();
        if body.len() % 2 == 1 {
            bytes.push(0);
        }
        bytes
    }

    fn read(bytes: &[u8]) -> Result<Wav, String> {
        Wav::read(&mut Cursor::new(bytes))
    }

    #[track_caller]
    fn check_error(result: Result<Wav, String>, want: &str) {
        assert_eq!(result.unwrap_err(), want);
    }

    fn s16(values: &[i16]) -> Vec<u8> {
        values.iter().flat_map(|v| v.to_le_bytes()).collect()
    }

    fn s32(values: &[i32]) -> Vec<u8> {
        values.iter().flat_map(|v| v.to_le_bytes()).collect()
    }

    fn f32s(values: &[f32]) -> Vec<u8> {
        values.iter().flat_map(|v| v.to_le_bytes()).collect()
    }

    #[test]
    fn reads_16bit_mono() {
        let wav = File { samples: &s16(&[0, 1, -1, 32767, -32768]), ..MONO }.read().unwrap();
        assert_eq!(wav.channels, 1);
        assert_eq!(wav.sample_rate, 16000);
        assert_eq!(wav.bits_per_sample, 16);
        assert_eq!(wav.into_mono(), [0.0, 1.0, -1.0, 32767.0, -32768.0]);
    }

    #[test]
    fn stereo_is_averaged_to_mono() {
        // Interleaved left/right pairs.
        let samples = s16(&[100, 300, -50, 50, 7, 8]);
        let wav = File { channels: 2, samples: &samples, ..MONO }.read().unwrap();
        assert_eq!(wav.channels, 2);
        assert_eq!(wav.into_mono(), [200.0, 0.0, 7.5]);
    }

    #[test]
    fn reads_32bit_integer_samples_on_16bit_scale() {
        let samples = s32(&[100 << 16, -32768 * 65536]);
        let wav = File { bits: 32, samples: &samples, ..MONO }.read().unwrap();
        assert_eq!(wav.samples, [100.0, -32768.0]);
    }

    #[test]
    fn reads_8bit_unsigned_samples_on_16bit_scale() {
        // 8-bit WAV is unsigned with 128 as zero.
        let wav = File { bits: 8, samples: &[128, 255, 0, 129], ..MONO }.read().unwrap();
        assert_eq!(wav.samples, [0.0, 127.0 * 256.0, -32768.0, 256.0]);
    }

    #[test]
    fn reads_float_samples_on_16bit_scale() {
        let samples = f32s(&[0.0, 0.5, -1.0]);
        let wav = File { bits: 32, format: 3, samples: &samples, ..MONO }.read().unwrap();
        assert_eq!(wav.samples, [0.0, 16384.0, -32768.0]);
    }

    #[test]
    fn all_encodings_of_same_signal_match() {
        // The same signal in every encoding gives the same samples (8-bit loses the
        // low byte, so the signal uses multiples of 256).
        let pcm = [0i16, 256, -512, 32512, -32768];
        let as_u8: Vec<u8> = pcm.iter().map(|&s| (s / 256 + 128) as u8).collect();
        let as_s32 = s32(&pcm.map(|s| i32::from(s) * 65536));
        let as_f32 = f32s(&pcm.map(|s| f32::from(s) / 32768.0));
        for file in [
            File { bits: 8, samples: &as_u8, ..MONO },
            File { bits: 16, samples: &s16(&pcm), ..MONO },
            File { bits: 32, samples: &as_s32, ..MONO },
            File { bits: 32, format: 3, samples: &as_f32, ..MONO },
        ] {
            assert_eq!(file.read().unwrap().samples, pcm.map(f32::from));
        }
    }

    #[test]
    fn reads_18_byte_fmt_chunk() {
        // Many tools write fmt with a 2-byte cbSize field (18 bytes in total).
        let wav = File { samples: &s16(&[11, -22]), fmt_tail: &[0, 0], ..MONO }.read().unwrap();
        assert_eq!(wav.samples, [11.0, -22.0]);
    }

    fn extensible_tail(sub_format: u16, valid_bits: u16) -> Vec<u8> {
        let mut tail = s16(&[22, valid_bits as i16]); // cbSize, valid bits
        tail.extend(4u32.to_le_bytes()); // channel mask: front center
        tail.extend(sub_format.to_le_bytes());
        tail.extend(b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xAA\x00\x38\x9B\x71");
        tail
    }

    #[test]
    fn reads_extensible_pcm() {
        let (samples, fmt_tail) = (s16(&[7, -8]), extensible_tail(1, 16));
        let file = File { format: 0xFFFE, samples: &samples, fmt_tail: &fmt_tail, ..MONO };
        assert_eq!(file.read().unwrap().samples, [7.0, -8.0]);
    }

    #[test]
    fn reads_extensible_float() {
        let (samples, fmt_tail) = (f32s(&[0.25]), extensible_tail(3, 32));
        let file = File { bits: 32, format: 0xFFFE, samples: &samples, fmt_tail: &fmt_tail, ..MONO };
        assert_eq!(file.read().unwrap().samples, [8192.0]);
    }

    #[test]
    fn skips_chunks_before_data() {
        let extra = [chunk(b"LIST", b"INFOabcdef"), chunk(b"fact", &3u32.to_le_bytes())].concat();
        let file = File { samples: &s16(&[5, 6, 7]), extra_chunk: &extra, ..MONO };
        assert_eq!(file.read().unwrap().samples, [5.0, 6.0, 7.0]);
    }

    #[test]
    fn reports_other_sample_rate() {
        let wav = File { sample_rate: 8000, samples: &s16(&[1, 2]), ..MONO }.read().unwrap();
        assert_eq!(wav.sample_rate, 8000);
    }

    /// A directory opens like a file on Unix, but it cannot be read.
    #[test]
    fn rejects_unreadable_file() {
        struct Unreadable;
        impl Read for Unreadable {
            fn read(&mut self, _: &mut [u8]) -> std::io::Result<usize> {
                Err(ErrorKind::IsADirectory.into())
            }
        }
        impl Seek for Unreadable {
            fn seek(&mut self, _: SeekFrom) -> std::io::Result<u64> {
                Err(ErrorKind::IsADirectory.into())
            }
        }
        check_error(Wav::read(&mut Unreadable), "Invalid WAV file format");
    }

    #[test]
    fn rejects_non_riff_file() {
        let mut bytes = File { samples: &s16(&[1, 2]), ..MONO }.bytes();
        bytes[..4].copy_from_slice(b"RIFX");
        check_error(read(&bytes), "Invalid WAV file format");
    }

    #[test]
    fn rejects_non_wave_riff_file() {
        let mut bytes = File { samples: &s16(&[1, 2]), ..MONO }.bytes();
        bytes[8..12].copy_from_slice(b"AVI ");
        check_error(read(&bytes), "Invalid WAV file format");
    }

    #[test]
    fn rejects_file_without_data_chunk() {
        let mut bytes = MONO.bytes();
        bytes[36..40].copy_from_slice(b"junk"); // rename "data"; nothing follows it
        check_error(read(&bytes), "Failed to find data chunk");
    }

    #[test]
    fn skips_odd_sized_chunk_with_padding_byte() {
        let extra = chunk(b"junk", b"abc");
        assert_eq!(extra.len(), 8 + 4);
        let file = File { samples: &s16(&[1, 2]), extra_chunk: &extra, ..MONO };
        assert_eq!(file.read().unwrap().samples, [1.0, 2.0]);
    }

    #[test]
    fn rejects_chunk_with_huge_size() {
        for size in [0x80000000u32, 0xFFFFFFF8, 0xFFFFFFFF] {
            let extra = [&b"LIST"[..], &size.to_le_bytes()].concat();
            let file = File { samples: &s16(&[1, 2]), extra_chunk: &extra, ..MONO };
            check_error(file.read(), "Failed to find data chunk");
        }
    }

    #[test]
    fn rejects_truncated_data() {
        let mut bytes = File { samples: &s16(&[1, 2, 3, 4]), ..MONO }.bytes();
        bytes.truncate(bytes.len() - 3); // header still says 8 bytes of data
        check_error(read(&bytes), "Truncated data chunk: expected 8 bytes, got 5");
    }

    #[test]
    fn rejects_truncated_header() {
        let bytes = File { samples: &s16(&[1]), ..MONO }.bytes();
        check_error(read(&bytes[..10]), "Invalid WAV file format");
    }

    #[test]
    fn rejects_data_before_fmt() {
        let bytes = [&b"RIFF\x0E\0\0\0WAVE"[..], &chunk(b"data", &s16(&[1]))].concat();
        check_error(read(&bytes), "data chunk comes before fmt chunk");
    }

    #[test]
    fn rejects_zero_channels() {
        let file = File { channels: 0, samples: &s16(&[1, 2]), ..MONO };
        check_error(file.read(), "invalid channel count: 0");
    }

    #[test]
    fn rejects_unsupported_encoding() {
        // A-law (format 6) and 64-bit float are not supported.
        let alaw = File { bits: 8, format: 6, samples: &[0; 4], ..MONO };
        check_error(alaw.read(), "unsupported WAV encoding: format 6, 8 bits");
        let f64 = File { bits: 64, format: 3, samples: &[0; 16], ..MONO };
        check_error(f64.read(), "unsupported WAV encoding: format 3, 64 bits");
    }

    #[test]
    fn second_file_does_not_depend_on_the_first() {
        let first = File { samples: &s16(&[1, 2, 3]), ..MONO }.read().unwrap();
        let samples = s16(&[4, 6]);
        let second =
            File { channels: 2, sample_rate: 8000, samples: &samples, ..MONO }.read().unwrap();
        assert_eq!((first.channels, first.sample_rate), (1, 16000));
        assert_eq!((second.channels, second.sample_rate), (2, 8000));
        assert_eq!(second.into_mono(), [5.0]);
    }

    #[test]
    fn rejects_unsupported_bit_depth() {
        let file = File { bits: 24, samples: &[0; 6], ..MONO };
        check_error(file.read(), "unsupported WAV encoding: format 1, 24 bits");
    }

    #[test]
    fn rejects_bad_fmt_chunk() {
        let file = |size: u32, format: u16| {
            let mut bytes = b"RIFF\0\0\0\0WAVEfmt ".to_vec();
            bytes.extend(size.to_le_bytes());
            bytes.extend(format.to_le_bytes());
            bytes.resize(20 + 16, 0);
            bytes
        };
        check_error(read(&file(15, 1)), "fmt chunk is too short: 15 bytes");
        check_error(read(&file(0xFFFFFFFF, 1)), "Truncated fmt chunk");
        check_error(
            read(&file(16, 0xFFFE)),
            "WAVE_FORMAT_EXTENSIBLE fmt chunk is too short",
        );
    }
}

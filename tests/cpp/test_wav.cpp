#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <process.h>
#else
#include <unistd.h>
#endif

#include <string>
#include <vector>

#include "frontend/wav.h"
#include "test_harness.h"

namespace {

void put_u16(std::string* b, uint16_t v) {
  b->push_back(v & 0xff);
  b->push_back(v >> 8);
}

void put_u32(std::string* b, uint32_t v) {
  for (int i = 0; i < 4; ++i) b->push_back((v >> (8 * i)) & 0xff);
}

// Builds a WAV file. extra_chunk, if set, is placed between "fmt " and
// "data" (for example a LIST chunk written by many audio tools). fmt_tail is
// appended to the 16-byte fmt chunk body.
std::string make_wav(int channels, int sample_rate, int bits,
                     const std::string& samples,
                     const std::string& extra_chunk = "", int format = 1,
                     const std::string& fmt_tail = "") {
  std::string fmt;
  put_u16(&fmt, format);
  put_u16(&fmt, channels);
  put_u32(&fmt, sample_rate);
  put_u32(&fmt, sample_rate * channels * bits / 8);
  put_u16(&fmt, channels * bits / 8);
  put_u16(&fmt, bits);
  fmt += fmt_tail;

  std::string body = "WAVEfmt ";
  put_u32(&body, fmt.size());
  body += fmt;
  if (fmt.size() & 1) body.push_back('\0');
  body += extra_chunk;
  body += "data";
  put_u32(&body, samples.size());
  body += samples;

  std::string b = "RIFF";
  put_u32(&b, body.size());
  return b + body;
}

std::string s16(const std::vector<int16_t>& v) {
  std::string b;
  for (int16_t s : v) put_u16(&b, (uint16_t)s);
  return b;
}

int process_id() {
#ifdef _WIN32
  return _getpid();
#else
  return getpid();
#endif
}

// Writes bytes to a unique temporary file and removes it at scope end.
struct TempFile {
  std::string path;
  explicit TempFile(const std::string& bytes) {
    static int counter = 0;
    path = testing::temp_dir() + "firered_wav_test_" +
           std::to_string(process_id()) + "_" + std::to_string(counter++) + ".wav";
    FILE* fp = fopen(path.c_str(), "wb");
    fwrite(bytes.data(), 1, bytes.size(), fp);
    fclose(fp);
  }
  ~TempFile() { remove(path.c_str()); }
};

}  // namespace

TEST(wav_reads_16bit_mono) {
  TempFile f(make_wav(1, 16000, 16, s16({0, 1, -1, 32767, -32768})));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_channel(), 1);
  CHECK_EQ(reader.sample_rate(), 16000);
  CHECK_EQ(reader.bits_per_sample(), 16);
  CHECK_EQ(reader.num_samples(), 5);
  std::vector<float> mono = reader.GetMonoData();
  const float want[] = {0.0f, 1.0f, -1.0f, 32767.0f, -32768.0f};
  CHECK_EQ(mono.size(), (size_t)5);
  for (int i = 0; i < 5; ++i) CHECK_EQ(mono[i], want[i]);
}

TEST(wav_stereo_is_averaged_to_mono) {
  // Interleaved left/right pairs.
  TempFile f(make_wav(2, 16000, 16, s16({100, 300, -50, 50, 7, 8})));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_channel(), 2);
  CHECK_EQ(reader.num_samples(), 3);
  std::vector<float> mono = reader.GetMonoData();
  CHECK_EQ(mono.size(), (size_t)3);
  CHECK_EQ(mono[0], 200.0f);
  CHECK_EQ(mono[1], 0.0f);
  CHECK_EQ(mono[2], 7.5f);
}

TEST(wav_reads_32bit_integer_samples_on_16bit_scale) {
  std::string samples;
  put_u32(&samples, 100u << 16);
  put_u32(&samples, (uint32_t)(-32768 * 65536));
  TempFile f(make_wav(1, 16000, 32, samples));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 2);
  CHECK_EQ(reader.data()[0], 100.0f);
  CHECK_EQ(reader.data()[1], -32768.0f);
}

TEST(wav_reads_8bit_unsigned_samples_on_16bit_scale) {
  // 8-bit WAV is unsigned with 128 as zero.
  std::string samples = {(char)128, (char)255, (char)0, (char)129};
  TempFile f(make_wav(1, 16000, 8, samples));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 4);
  CHECK_EQ(reader.data()[0], 0.0f);
  CHECK_EQ(reader.data()[1], 127.0f * 256);
  CHECK_EQ(reader.data()[2], -32768.0f);
  CHECK_EQ(reader.data()[3], 256.0f);
}

TEST(wav_reads_float_samples_on_16bit_scale) {
  const float values[] = {0.0f, 0.5f, -1.0f};
  std::string samples;
  for (float v : values) {
    uint32_t u;
    memcpy(&u, &v, 4);
    put_u32(&samples, u);
  }
  TempFile f(make_wav(1, 16000, 32, samples, "", 3));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 3);
  CHECK_EQ(reader.data()[0], 0.0f);
  CHECK_EQ(reader.data()[1], 16384.0f);
  CHECK_EQ(reader.data()[2], -32768.0f);
}

TEST(wav_all_encodings_of_same_signal_match) {
  // The same signal in every encoding gives the same samples (8-bit loses the
  // low byte, so the signal uses multiples of 256).
  const int16_t pcm[] = {0, 256, -512, 32512, -32768};
  std::string s8, s32, f32;
  std::vector<int16_t> v16;
  for (int16_t s : pcm) {
    s8.push_back((char)(s / 256 + 128));
    put_u32(&s32, (uint32_t)((int32_t)s * 65536));
    float fl = s / 32768.0f;
    uint32_t u;
    memcpy(&u, &fl, 4);
    put_u32(&f32, u);
    v16.push_back(s);
  }
  const std::string files[] = {make_wav(1, 16000, 8, s8),
                               make_wav(1, 16000, 16, s16(v16)),
                               make_wav(1, 16000, 32, s32),
                               make_wav(1, 16000, 32, f32, "", 3)};
  for (const std::string& bytes : files) {
    TempFile f(bytes);
    vad::WavReader reader;
    CHECK(reader.Open(f.path));
    CHECK_EQ(reader.num_samples(), 5);
    for (int i = 0; i < 5 && i < reader.num_samples(); ++i)
      CHECK_EQ(reader.data()[i], (float)pcm[i]);
  }
}

TEST(wav_reads_18_byte_fmt_chunk) {
  // Many tools write fmt with a 2-byte cbSize field (18 bytes in total).
  TempFile f(make_wav(1, 16000, 16, s16({11, -22}), "", 1, std::string(2, '\0')));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 2);
  CHECK_EQ(reader.data()[0], 11.0f);
  CHECK_EQ(reader.data()[1], -22.0f);
}

std::string extensible_tail(uint16_t sub_format, uint16_t valid_bits) {
  std::string tail;
  put_u16(&tail, 22);  // cbSize
  put_u16(&tail, valid_bits);
  put_u32(&tail, 4);   // channel mask: front center
  put_u16(&tail, sub_format);
  tail += std::string("\x00\x00\x00\x00\x10\x00\x80\x00\x00\xAA\x00\x38\x9B\x71", 14);
  return tail;
}

TEST(wav_reads_extensible_pcm) {
  TempFile f(make_wav(1, 16000, 16, s16({7, -8}), "", 0xFFFE,
                      extensible_tail(1, 16)));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 2);
  CHECK_EQ(reader.data()[0], 7.0f);
  CHECK_EQ(reader.data()[1], -8.0f);
}

TEST(wav_reads_extensible_float) {
  float v = 0.25f;
  uint32_t u;
  memcpy(&u, &v, 4);
  std::string samples;
  put_u32(&samples, u);
  TempFile f(make_wav(1, 16000, 32, samples, "", 0xFFFE, extensible_tail(3, 32)));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 1);
  CHECK_EQ(reader.data()[0], 8192.0f);
}

TEST(wav_skips_chunks_before_data) {
  std::string list = "LIST";
  put_u32(&list, 10);
  list += "INFOabcdef";
  std::string fact = "fact";
  put_u32(&fact, 4);
  put_u32(&fact, 3);
  TempFile f(make_wav(1, 16000, 16, s16({5, 6, 7}), list + fact));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 3);
  std::vector<float> mono = reader.GetMonoData();
  CHECK_EQ(mono[0], 5.0f);
  CHECK_EQ(mono[2], 7.0f);
}

TEST(wav_reports_other_sample_rate) {
  TempFile f(make_wav(1, 8000, 16, s16({1, 2})));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.sample_rate(), 8000);
}

TEST(wav_rejects_missing_file) {
  vad::WavReader reader;
  CHECK(!reader.Open(testing::temp_dir() + "firered_no_such_file.wav"));
}

TEST(wav_rejects_non_riff_file) {
  std::string bytes = make_wav(1, 16000, 16, s16({1, 2}));
  bytes.replace(0, 4, "RIFX");
  TempFile f(bytes);
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

TEST(wav_rejects_non_wave_riff_file) {
  std::string bytes = make_wav(1, 16000, 16, s16({1, 2}));
  bytes.replace(8, 4, "AVI ");
  TempFile f(bytes);
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

TEST(wav_rejects_file_without_data_chunk) {
  std::string bytes = make_wav(1, 16000, 16, "");
  bytes.replace(36, 4, "junk");  // rename "data"; nothing follows it
  TempFile f(bytes);
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

TEST(wav_skips_odd_sized_chunk_with_padding_byte) {
  std::string odd = "junk";
  put_u32(&odd, 3);
  odd += std::string("abc\0", 4);  // 3 bytes + 1 padding byte
  TempFile f(make_wav(1, 16000, 16, s16({1, 2}), odd));
  vad::WavReader reader;
  CHECK(reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 2);
  CHECK_EQ(reader.data()[1], 2.0f);
}

// On Windows long is 32-bit: a size above 2 GB used to move the position back
// to the same chunk, and the reader never returned.
TEST(wav_rejects_chunk_with_huge_size) {
  for (uint32_t size : {0x80000000u, 0xFFFFFFF8u, 0xFFFFFFFFu}) {
    std::string huge = "LIST";
    put_u32(&huge, size);
    TempFile f(make_wav(1, 16000, 16, s16({1, 2}), huge));
    vad::WavReader reader;
    CHECK(!reader.Open(f.path));
  }
}

TEST(wav_rejects_truncated_data) {
  std::string bytes = make_wav(1, 16000, 16, s16({1, 2, 3, 4}));
  bytes.resize(bytes.size() - 3);  // header still says 8 bytes of data
  TempFile f(bytes);
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
  CHECK_EQ(reader.num_samples(), 0);
}

TEST(wav_rejects_truncated_header) {
  std::string bytes = make_wav(1, 16000, 16, s16({1}));
  bytes.resize(10);
  TempFile f(bytes);
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

TEST(wav_rejects_data_before_fmt) {
  std::string b = "RIFF";
  put_u32(&b, 4 + 8 + 2);
  b += "WAVEdata";
  put_u32(&b, 2);
  put_u16(&b, 1);
  TempFile f(b);
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

TEST(wav_rejects_zero_channels) {
  TempFile f(make_wav(0, 16000, 16, s16({1, 2})));
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

TEST(wav_rejects_unsupported_encoding) {
  // A-law (format 6) and 64-bit float are not supported.
  TempFile alaw(make_wav(1, 16000, 8, std::string(4, '\0'), "", 6));
  TempFile f64(make_wav(1, 16000, 64, std::string(16, '\0'), "", 3));
  vad::WavReader reader;
  CHECK(!reader.Open(alaw.path));
  CHECK(!reader.Open(f64.path));
}

TEST(wav_open_again_replaces_previous_file) {
  TempFile a(make_wav(1, 16000, 16, s16({1, 2, 3})));
  TempFile b(make_wav(2, 8000, 16, s16({4, 6})));
  vad::WavReader reader;
  CHECK(reader.Open(a.path));
  CHECK(reader.Open(b.path));
  CHECK_EQ(reader.num_channel(), 2);
  CHECK_EQ(reader.sample_rate(), 8000);
  CHECK_EQ(reader.num_samples(), 1);
  CHECK_EQ(reader.GetMonoData()[0], 5.0f);
}

TEST(wav_rejects_unsupported_bit_depth) {
  TempFile f(make_wav(1, 16000, 24, std::string(6, '\0')));
  vad::WavReader reader;
  CHECK(!reader.Open(f.path));
}

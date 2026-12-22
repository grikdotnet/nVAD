// Copyright (c) 2016 Personal (Binbin Zhang)
// Simplified version for FireRedVAD

#ifndef FRONTEND_WAV_H_
#define FRONTEND_WAV_H_

#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <string>
#include <vector>

namespace vad {

// Reads a RIFF/WAVE file. Supported encodings:
//   PCM 8-bit (unsigned), 16-bit, 32-bit; IEEE float 32-bit;
//   the same inside WAVE_FORMAT_EXTENSIBLE.
// Samples are returned on the 16-bit scale (-32768..32767) whatever the
// encoding, because the fbank features and CMVN statistics assume that scale.
// The reader accepts any sample rate; the caller checks it.
class WavReader {
 public:
  WavReader() {}
  explicit WavReader(const std::string& filename) { Open(filename); }

  bool Open(const std::string& filename) {
    Clear();
    FILE* fp = fopen(filename.c_str(), "rb");
    if (NULL == fp) {
      fprintf(stderr, "Error opening %s\n", filename.c_str());
      return false;
    }
    bool ok = Parse(fp);
    fclose(fp);
    if (!ok) Clear();
    return ok;
  }

  int num_channel() const { return num_channel_; }
  int sample_rate() const { return sample_rate_; }
  int bits_per_sample() const { return bits_per_sample_; }
  int num_samples() const { return num_samples_; }

  // Interleaved samples: num_samples() * num_channel() values.
  const float* data() const { return data_.data(); }

  // Get mono data (average channels if stereo)
  std::vector<float> GetMonoData() const {
    std::vector<float> mono(num_samples_);
    for (int i = 0; i < num_samples_; i++) {
      float sum = 0;
      for (int c = 0; c < num_channel_; c++) {
        sum += data_[i * num_channel_ + c];
      }
      mono[i] = sum / num_channel_;
    }
    return mono;
  }

 private:
  static const int kFormatPcm = 1;
  static const int kFormatFloat = 3;
  static const int kFormatExtensible = 0xFFFE;

  static uint16_t Le16(const unsigned char* p) {
    return static_cast<uint16_t>(p[0] | (p[1] << 8));
  }
  static uint32_t Le32(const unsigned char* p) {
    return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) |
           (static_cast<uint32_t>(p[3]) << 24);
  }

  void Clear() {
    num_channel_ = sample_rate_ = bits_per_sample_ = num_samples_ = 0;
    data_.clear();
  }

  bool Parse(FILE* fp) {
    unsigned char riff[12];
    if (fread(riff, 1, 12, fp) != 12 || memcmp(riff, "RIFF", 4) != 0 ||
        memcmp(riff + 8, "WAVE", 4) != 0) {
      fprintf(stderr, "Invalid WAV file format\n");
      return false;
    }

    int format = 0;
    bool have_fmt = false;
    for (;;) {
      unsigned char chunk[8];
      if (fread(chunk, 1, 8, fp) != 8) {
        fprintf(stderr, "Failed to find data chunk\n");
        return false;
      }
      uint32_t size = Le32(chunk + 4);

      if (memcmp(chunk, "fmt ", 4) == 0) {
        if (size < 16) {
          fprintf(stderr, "fmt chunk is too short: %u bytes\n", size);
          return false;
        }
        std::vector<unsigned char> fmt(size);
        if (fread(fmt.data(), 1, size, fp) != size) {
          fprintf(stderr, "Truncated fmt chunk\n");
          return false;
        }
        format = Le16(&fmt[0]);
        num_channel_ = Le16(&fmt[2]);
        sample_rate_ = Le32(&fmt[4]);
        bits_per_sample_ = Le16(&fmt[14]);
        if (format == kFormatExtensible) {
          // cbSize(2) validBits(2) channelMask(4) subFormat GUID(16): the
          // first two GUID bytes hold the real format code.
          if (size < 40) {
            fprintf(stderr, "WAVE_FORMAT_EXTENSIBLE fmt chunk is too short\n");
            return false;
          }
          format = Le16(&fmt[24]);
        }
        if ((size & 1) && fseek(fp, 1, SEEK_CUR) != 0) return false;
        have_fmt = true;
      } else if (memcmp(chunk, "data", 4) == 0) {
        if (!have_fmt) {
          fprintf(stderr, "data chunk comes before fmt chunk\n");
          return false;
        }
        return ReadSamples(fp, size, format);
      } else {
        // Skip other chunks (LIST, fact, ...). Chunks are padded to even size.
        // Seek in steps: long is 32-bit on Windows, so a size above 2 GB would
        // become negative and move the position back.
        uint64_t left = static_cast<uint64_t>(size) + (size & 1);
        while (left > 0) {
          const long step =
              static_cast<long>(left < 0x40000000u ? left : 0x40000000u);
          if (fseek(fp, step, SEEK_CUR) != 0) {
            fprintf(stderr, "Failed to seek over chunk\n");
            return false;
          }
          left -= step;
        }
      }
    }
  }

  bool ReadSamples(FILE* fp, uint32_t size, int format) {
    bool supported =
        (format == kFormatPcm &&
         (bits_per_sample_ == 8 || bits_per_sample_ == 16 ||
          bits_per_sample_ == 32)) ||
        (format == kFormatFloat && bits_per_sample_ == 32);
    if (!supported) {
      fprintf(stderr, "unsupported WAV encoding: format %d, %d bits\n", format,
              bits_per_sample_);
      return false;
    }
    if (num_channel_ <= 0) {
      fprintf(stderr, "invalid channel count: %d\n", num_channel_);
      return false;
    }
    const int bytes = bits_per_sample_ / 8;
    const uint32_t block = static_cast<uint32_t>(bytes) * num_channel_;
    // A partial sample frame at the end is ignored.
    num_samples_ = static_cast<int>(size / block);
    const size_t num_data = static_cast<size_t>(num_samples_) * num_channel_;
    std::vector<unsigned char> raw(num_data * bytes);
    size_t got = fread(raw.data(), 1, raw.size(), fp);
    if (got != raw.size()) {
      fprintf(stderr, "Truncated data chunk: expected %zu bytes, got %zu\n",
              raw.size(), got);
      return false;
    }

    data_.resize(num_data);
    for (size_t i = 0; i < num_data; ++i) {
      const unsigned char* p = raw.data() + i * bytes;
      float v;
      if (format == kFormatFloat) {
        uint32_t u = Le32(p);
        float f;
        memcpy(&f, &u, sizeof(f));
        v = f * 32768.0f;
      } else if (bytes == 1) {
        v = (static_cast<int>(p[0]) - 128) * 256.0f;
      } else if (bytes == 2) {
        v = static_cast<int16_t>(Le16(p));
      } else {
        v = static_cast<int32_t>(Le32(p)) / 65536.0f;
      }
      data_[i] = v;
    }
    return true;
  }

  int num_channel_ = 0;
  int sample_rate_ = 0;
  int bits_per_sample_ = 0;
  int num_samples_ = 0;
  std::vector<float> data_;
};

}  // namespace vad

#endif  // FRONTEND_WAV_H_

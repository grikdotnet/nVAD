#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <string>
#include <vector>
#include <cctype>
#include <cmath>

#include "net.h"
#include "frontend/wav.h"
#include "frontend/fbank.h"
#include "cmvn.h"
#include "feature_gain.h"
#include "model_data.h"

using vad::apply_cmvn;

namespace {

const char kHelp[] =
    "Usage: %s <wav_file> [options]\n"
    "\n"
    "Arguments:\n"
    "  wav_file                   16 kHz WAV: PCM 8/16/32-bit or float 32-bit;\n"
    "                             channels are averaged to mono\n"
    "Options:\n"
    "  --probabilities-only       print \"<frame>\\t<probability>\" lines only\n"
    "  --threshold=P              speech=1 when probability >= P (default 0.4)\n"
    "  --no-gain                  turn the gain off\n"
    "  --target=DBFS              target level (default -23)\n"
    "  --silence-threshold=DBFS   no gain below this level (default -70)\n"
    "  --attack-ms=MS             gain decrease time (default 100)\n"
    "  --release-ms=MS            gain increase time (default 500)\n"
    "  --max-gain=DB              gain cap (default 30)\n"
    "Example:\n"
    "  %s sample/prepared.wav --probabilities-only\n";

// Program name for the help: the last part of argv[0].
const char* ProgramName(const char* argv0)
{
    const char* slash = strrchr(argv0, '/');
    const char* backslash = strrchr(argv0, '\\');
    if (backslash && (!slash || backslash > slash)) slash = backslash;
    return slash ? slash + 1 : argv0;
}

void PrintHelp(const char* argv0)
{
    printf(kHelp, ProgramName(argv0), ProgramName(argv0));
}

// Prints "error: <argument>: <reason>" and the help; returns the exit code.
int OptionError(const char* argv0, const std::string& argument, const char* reason)
{
    fprintf(stderr, "error: %s: %s\n", argument.c_str(), reason);
    PrintHelp(argv0);
    return 1;
}

// Parses the whole string as a finite number.
bool ParseNumber(const char* text, double* value)
{
    if (!*text || isspace((unsigned char)*text)) return false;
    char* end = NULL;
    errno = 0;
    double v = strtod(text, &end);
    if (*end != '\0' || !std::isfinite(v)) return false;
    *value = v;
    return true;
}

struct GainOption
{
    const char* name;
    double vad::FeatureGainSettings::*field;
    bool seen;
    std::string argument;  // as written, for error messages
};

}  // namespace

int main(int argc, char** argv)
{
    if (argc == 2 && (strcmp(argv[1], "-h") == 0 || strcmp(argv[1], "--help") == 0))
    {
        PrintHelp(argv[0]);
        return 0;
    }
    if (argc < 2 || argv[1][0] == '-')
    {
        PrintHelp(argv[0]);
        return 1;
    }

    const char* wav_file = argv[1];
    bool probabilities_only = false;
    bool probabilities_seen = false, no_gain = false, no_gain_seen = false;
    vad::FeatureGainSettings gain;
    // Speech decision for the CSV output; the default matches
    // nvad.run. Not a gain setting, so it works with --no-gain.
    GainOption threshold_option = {"--threshold", NULL, false, ""};
    double threshold = 0.4;
    GainOption settings[] = {
        {"--target", &vad::FeatureGainSettings::target_db, false, ""},
        {"--silence-threshold", &vad::FeatureGainSettings::silence_threshold_db, false, ""},
        {"--attack-ms", &vad::FeatureGainSettings::attack_ms, false, ""},
        {"--release-ms", &vad::FeatureGainSettings::release_ms, false, ""},
        {"--max-gain", &vad::FeatureGainSettings::max_gain_db, false, ""},
    };
    for (int i = 2; i < argc; ++i)
    {
        const std::string arg = argv[i];
        if (arg == "--probabilities-only" || arg == "--no-gain")
        {
            bool& seen = arg == "--no-gain" ? no_gain_seen : probabilities_seen;
            if (seen) return OptionError(argv[0], arg, "repeated option");
            seen = true;
            (arg == "--no-gain" ? no_gain : probabilities_only) = true;
            continue;
        }
        GainOption* option = NULL;
        const char* value = NULL;
        std::string shown = arg;
        GainOption* candidates[] = {&threshold_option, &settings[0], &settings[1],
                                    &settings[2], &settings[3], &settings[4]};
        for (GainOption* candidate_ptr : candidates)
        {
            GainOption& candidate = *candidate_ptr;
            const size_t len = strlen(candidate.name);
            if (arg == candidate.name)
            {
                option = &candidate;
                if (i + 1 >= argc) return OptionError(argv[0], arg, "missing value");
                value = argv[++i];
                shown = arg + " " + value;
                break;
            }
            if (arg.compare(0, len, candidate.name) == 0 && arg[len] == '=')
            {
                option = &candidate;
                value = argv[i] + len + 1;
                break;
            }
        }
        if (!option) return OptionError(argv[0], arg, "unknown option");
        if (option->seen) return OptionError(argv[0], shown, "repeated option");
        double number = 0;
        if (!ParseNumber(value, &number))
            return OptionError(argv[0], shown, "not a finite number");
        option->seen = true;
        option->argument = shown;
        if (option == &threshold_option)
        {
            if (number < 0 || number > 1)
                return OptionError(argv[0], shown, "must be between 0 and 1");
            threshold = number;
        }
        else
        {
            gain.*(option->field) = number;
        }
    }
    if (no_gain)
    {
        for (const GainOption& option : settings)
            if (option.seen)
                return OptionError(argv[0], option.argument, "cannot be used with --no-gain");
    }
    else if (!vad::ValidateFeatureGainSettings(gain))
    {
        // Name the first setting that is out of range.
        const char* reason = "out of range";
        if (gain.target_db > 0)
            return OptionError(argv[0], settings[0].seen ? settings[0].argument : "--target",
                               "must be at most 0");
        if (gain.silence_threshold_db >= gain.target_db)
            return OptionError(argv[0], settings[1].seen ? settings[1].argument
                                                          : (settings[0].seen ? settings[0].argument : "--silence-threshold"),
                               "must be below the target level");
        if (gain.attack_ms <= 0)
            return OptionError(argv[0], settings[2].argument, "must be greater than 0");
        if (gain.release_ms <= 0)
            return OptionError(argv[0], settings[3].argument, "must be greater than 0");
        if (gain.max_gain_db < 0)
            return OptionError(argv[0], settings[4].argument, "must be at least 0");
        return OptionError(argv[0], argv[1], reason);
    }

    // A missing file gets its own message; other errors come from the reader.
    {
        FILE* fp = fopen(wav_file, "rb");
        if (!fp && errno == ENOENT)
        {
            fprintf(stderr, "error: %s: file not found\n", wav_file);
            return 1;
        }
        if (fp) fclose(fp);
    }

    // Load audio
    vad::WavReader reader;
    if (!reader.Open(wav_file))
    {
        fprintf(stderr, "Failed to read wav: %s\n", wav_file);
        return 1;
    }

    std::vector<float> mono = reader.GetMonoData();
    int sample_rate = reader.sample_rate();
    if (sample_rate != 16000)
    {
        // The model and the features need 16 kHz; the program does not resample.
        fprintf(stderr, "error: %s: sample rate is %d Hz, expected 16000 Hz\n",
                wav_file, sample_rate);
        return 1;
    }

    // Extract fbank features for the whole audio
    const int feat_dim = 80;
    const int frame_len = 400;  // 25ms@16k
    const int frame_shift = 160; // 10ms@16k

    vad::Fbank fbank(feat_dim, 16000, frame_len, frame_shift);
    std::vector<float> features;
    int num_frames = fbank.Compute(mono, &features);
    if (num_frames <= 0)
    {
        fprintf(stderr, "No frames computed\n");
        return 1;
    }

    // Adaptive gain on the log-mel features, before CMVN.
    if (!no_gain)
        vad::ApplyFeatureGain(mono, frame_len, frame_shift, gain, features, num_frames, feat_dim);

    // CMVN statistics are embedded in the program (little-endian float32).
    std::vector<float> means(feat_dim), istd(feat_dim);
    if (vad::model_data::kCmvnMeansSize != sizeof(float) * feat_dim ||
        vad::model_data::kCmvnIstdSize != sizeof(float) * feat_dim)
    {
        fprintf(stderr, "embedded CMVN statistics have the wrong size\n");
        return 1;
    }
    memcpy(means.data(), vad::model_data::kCmvnMeans, sizeof(float) * feat_dim);
    memcpy(istd.data(), vad::model_data::kCmvnIstd, sizeof(float) * feat_dim);
    apply_cmvn(means, istd, features, num_frames, feat_dim);

    // NCNN inference (non-stream, whole sequence); the model is embedded.
    ncnn::Net net;
    if (net.load_param_mem(vad::model_data::kParam) != 0)
    {
        fprintf(stderr, "error: embedded model param is invalid\n");
        return 1;
    }
    if ((size_t)net.load_model(vad::model_data::kWeights) != vad::model_data::kWeightsSize)
    {
        fprintf(stderr, "error: embedded model weights are invalid\n");
        return 1;
    }

    // Prepare input: w=feat_dim, h=num_frames
    ncnn::Mat in_feat(feat_dim, num_frames);
    memcpy(in_feat.data, features.data(), sizeof(float) * features.size());
    ncnn::Mat in_feat_clone = in_feat.clone();

    ncnn::Extractor ex = net.create_extractor();
    ex.input("in0", in_feat_clone);

    ncnn::Mat out_probs;
    int ret = ex.extract("out0", out_probs);
    if (ret != 0)
    {
        fprintf(stderr, "NCNN extract failed: %d\n", ret);
        return 1;
    }

    // Print results per frame
    int T = num_frames;
    if ((int)out_probs.total() < T)
    {
        fprintf(stderr, "NCNN returned %zu values for %d frames\n", out_probs.total(), T);
        return 1;
    }
    // Default output: CSV with a header; time in seconds, speech 1 or 0.
    if (!probabilities_only) printf("frame,time_s,probability,speech\n");
    for (int i = 0; i < T; ++i)
    {
        float p = out_probs[i];
        if (probabilities_only)
        {
            printf("%d\t%.9g\n", i, p);
            continue;
        }
        const int ms = i * 10;  // integer math keeps the time exact
        printf("%d,%d.%03d,%.9g,%d\n", i, ms / 1000, ms % 1000, p, p >= threshold ? 1 : 0);
    }

    return 0;
}

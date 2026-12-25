//! The command line: options, help, messages and output.

use std::ffi::OsString;
use std::fs::File;
use std::io::{self, BufWriter, ErrorKind, Write};

use crate::fbank::Fbank;
use crate::model::{self, Model};
use crate::wav::Wav;
use crate::{cmvn, gain};

const SAMPLE_RATE: usize = 16000;
const FRAME_LENGTH: usize = 400; // 25 ms
const FRAME_SHIFT: usize = 160; // 10 ms

const HELP: &str = "\
Usage: {program} <wav_file> [options]

Arguments:
  wav_file                   16 kHz WAV: PCM 8/16/32-bit or float 32-bit;
                             channels are averaged to mono
Options:
  --probabilities-only       print \"<frame>\\t<probability>\" lines only
  --threshold=P              speech=1 when probability >= P (default 0.4)
  --no-gain                  turn the gain off
  --target=DBFS              target level (default -23)
  --silence-threshold=DBFS   no gain below this level (default -70)
  --attack-ms=MS             gain decrease time (default 100)
  --release-ms=MS            gain increase time (default 500)
  --max-gain=DB              gain cap (default 30)
Example:
  {program} sample/prepared.wav --probabilities-only
";

#[derive(Debug)]
struct Options {
    wav_file: OsString,
    probabilities_only: bool,
    /// Speech decision for the CSV output; the default matches nvad.run.
    threshold: f64,
    /// None turns the gain off.
    gain: Option<gain::Settings>,
}

/// A message for the user as bytes: paths and arguments may be invalid UTF-8.
type Message = Vec<u8>;

fn argument_error(argument: &[u8], reason: &str) -> Message {
    [b"error: ", argument, b": ", reason.as_bytes()].concat()
}

/// Parses the whole string as a finite number.
fn parse_number(text: &[u8]) -> Option<f64> {
    let number: f64 = str::from_utf8(text).ok()?.parse().ok()?;
    number.is_finite().then_some(number)
}

/// Parses the arguments after the program name. The first one is the WAV file.
fn parse_options(args: &[OsString]) -> Result<Options, Message> {
    const THRESHOLD: usize = 0;
    const TARGET: usize = 1;
    const SILENCE: usize = 2;
    const ATTACK: usize = 3;
    const RELEASE: usize = 4;
    const MAX_GAIN: usize = 5;
    const NAMES: [&str; 6] = [
        "--threshold",
        "--target",
        "--silence-threshold",
        "--attack-ms",
        "--release-ms",
        "--max-gain",
    ];
    let mut threshold = 0.4;
    let mut settings = gain::Settings::default();
    let mut probabilities_only = false;
    let mut no_gain = false;
    // Arguments of the options seen so far, as written, for error messages.
    let mut seen: [Option<Vec<u8>>; NAMES.len()] = Default::default();

    let (wav_file, rest) = args.split_first().expect("the caller checks the number of arguments");
    let mut rest = rest.iter().map(|arg| arg.as_encoded_bytes());
    while let Some(arg) = rest.next() {
        let flag = match arg {
            b"--probabilities-only" => Some(&mut probabilities_only),
            b"--no-gain" => Some(&mut no_gain),
            _ => None,
        };
        if let Some(flag) = flag {
            if *flag {
                return Err(argument_error(arg, "repeated option"));
            }
            *flag = true;
            continue;
        }

        // Either "--option=value" or "--option value".
        let (name, inline_value) = match arg.iter().position(|&b| b == b'=') {
            Some(at) => (&arg[..at], Some(&arg[at + 1..])),
            None => (arg, None),
        };
        let Some(option) = NAMES.iter().position(|n| n.as_bytes() == name) else {
            return Err(argument_error(arg, "unknown option"));
        };
        let (value, shown) = match inline_value {
            Some(value) => (value, arg.to_vec()),
            None => {
                let value = rest.next().ok_or_else(|| argument_error(arg, "missing value"))?;
                (value, [arg, b" ", value].concat())
            }
        };
        if seen[option].is_some() {
            return Err(argument_error(&shown, "repeated option"));
        }
        let Some(number) = parse_number(value) else {
            return Err(argument_error(&shown, "not a finite number"));
        };
        match option {
            THRESHOLD if !(0.0..=1.0).contains(&number) => {
                return Err(argument_error(&shown, "must be between 0 and 1"));
            }
            THRESHOLD => threshold = number,
            TARGET => settings.target_db = number,
            SILENCE => settings.silence_threshold_db = number,
            ATTACK => settings.attack_ms = number,
            RELEASE => settings.release_ms = number,
            _ => settings.max_gain_db = number,
        }
        seen[option] = Some(shown);
    }

    if no_gain {
        if let Some(argument) = seen[TARGET..].iter().flatten().next() {
            return Err(argument_error(argument, "cannot be used with --no-gain"));
        }
    } else if !settings.is_valid() {
        // Name the first setting that is out of range. The defaults are valid, so
        // one of the options of the failed check was seen.
        let (options, reason): (&[usize], _) = if settings.target_db > 0.0 {
            (&[TARGET], "must be at most 0")
        } else if settings.silence_threshold_db >= settings.target_db {
            (&[SILENCE, TARGET], "must be below the target level")
        } else if settings.attack_ms <= 0.0 {
            (&[ATTACK], "must be greater than 0")
        } else if settings.release_ms <= 0.0 {
            (&[RELEASE], "must be greater than 0")
        } else {
            (&[MAX_GAIN], "must be at least 0")
        };
        let argument = options.iter().find_map(|&option| seen[option].as_deref());
        return Err(argument_error(argument.unwrap_or(NAMES[options[0]].as_bytes()), reason));
    }
    Ok(Options {
        wav_file: wav_file.clone(),
        probabilities_only,
        threshold,
        gain: (!no_gain).then_some(settings),
    })
}

/// Reads a 16 kHz WAV file as mono samples.
fn read_samples(wav_file: &OsString) -> Result<Vec<f32>, Message> {
    let path = wav_file.as_encoded_bytes();
    let failed = |message: &[u8]| [message, b"\nFailed to read wav: ", path].concat();
    let mut file = File::open(wav_file).map_err(|e| match e.kind() {
        ErrorKind::NotFound => argument_error(path, "file not found"),
        _ => failed(&[b"Error opening ", path].concat()),
    })?;
    let wav = Wav::read(&mut file).map_err(|message| failed(message.as_bytes()))?;
    if wav.sample_rate as usize != SAMPLE_RATE {
        // The model and the features need 16 kHz; the program does not resample.
        let reason = format!("sample rate is {} Hz, expected {SAMPLE_RATE} Hz", wav.sample_rate);
        return Err(argument_error(path, &reason));
    }
    Ok(wav.into_mono())
}

/// Returns one speech probability per frame.
fn detect(options: &Options) -> Result<Vec<f32>, Message> {
    let samples = read_samples(&options.wav_file)?;
    let fbank = Fbank::new(model::FEATURES, SAMPLE_RATE, FRAME_LENGTH, FRAME_SHIFT, true);
    let mut features = fbank.compute(&samples);
    if features.is_empty() {
        return Err("No frames computed".into());
    }
    if let Some(settings) = &options.gain {
        gain::apply(
            &samples,
            SAMPLE_RATE,
            FRAME_LENGTH,
            FRAME_SHIFT,
            settings,
            &mut features,
            model::FEATURES,
        );
    }
    drop(samples);

    let statistics = |bytes| cmvn::parse(bytes).expect("build.rs checks the size");
    cmvn::apply(&statistics(model::CMVN_MEANS), &statistics(model::CMVN_ISTD), &mut features);

    let probabilities = Model::load().and_then(|model| model.run(features));
    probabilities.map_err(|message| [b"error: ", message.as_bytes()].concat())
}

/// Formats a number like "%.9g" in C: 9 significant digits, no zeros at the end,
/// and an exponent for values below 0.0001 or from 1e9 on.
fn format_g9(value: f32) -> String {
    if value.is_nan() {
        return "nan".into();
    }
    if value.is_infinite() || value == 0.0 {
        return value.to_string();
    }
    let scientific = format!("{:.8e}", f64::from(value));
    let (mantissa, exponent) = scientific.split_once('e').expect("the format has an exponent");
    let exponent: i32 = exponent.parse().expect("the exponent is a number");
    let trim = |digits: &str| digits.trim_end_matches('0').trim_end_matches('.').to_owned();
    if (-4..9).contains(&exponent) {
        let decimals = (8 - exponent) as usize;
        let fixed = format!("{:.decimals$}", f64::from(value));
        return if decimals > 0 { trim(&fixed) } else { fixed };
    }
    let sign = if exponent < 0 { '-' } else { '+' };
    format!("{}e{sign}{:02}", trim(mantissa), exponent.abs())
}

/// Writes one line per frame: CSV with a header, or probabilities only.
fn write_results(out: &mut impl Write, options: &Options, probabilities: &[f32]) -> io::Result<()> {
    if !options.probabilities_only {
        writeln!(out, "frame,time_s,probability,speech")?;
    }
    for (i, &p) in probabilities.iter().enumerate() {
        let probability = format_g9(p);
        if options.probabilities_only {
            writeln!(out, "{i}\t{probability}")?;
        } else {
            let ms = i * 10; // integer math keeps the time exact
            let speech = u8::from(f64::from(p) >= options.threshold);
            writeln!(out, "{i},{}.{:03},{probability},{speech}", ms / 1000, ms % 1000)?;
        }
    }
    out.flush()
}

fn help(program: &OsString) -> Vec<u8> {
    // The program name is the last part of the path.
    let path = program.as_encoded_bytes();
    let name = path.rsplit(|&b| b == b'/' || b == b'\\').next().unwrap_or(path);
    let parts: Vec<&[u8]> = HELP.split("{program}").map(str::as_bytes).collect();
    parts.join(name)
}

/// Prints a message to stderr. There is nowhere to report a failure of that.
fn print_error(message: &[u8]) {
    let _ = io::stderr().write_all(&[message, b"\n"].concat());
}

/// Turns the result of writing to stdout into the exit status. A closed pipe,
/// for example with `| head`, is not an error: the reader has what it needs.
fn finish(written: io::Result<()>, status: u8) -> u8 {
    match written {
        Err(e) if e.kind() != ErrorKind::BrokenPipe => {
            print_error(format!("error: cannot write the output: {e}").as_bytes());
            1
        }
        _ => status,
    }
}

/// Runs the program; `args` includes the program name. Returns the exit status.
pub fn main(args: Vec<OsString>) -> u8 {
    let default_program = OsString::from("nvad");
    let (program, args) = args.split_first().unwrap_or((&default_program, &[]));
    let print_help = |status| finish(io::stdout().write_all(&help(program)), status);

    if args.len() == 1 && (args[0] == "-h" || args[0] == "--help") {
        return print_help(0);
    }
    if args.is_empty() || args[0].as_encoded_bytes().starts_with(b"-") {
        return print_help(1);
    }
    let options = match parse_options(args) {
        Ok(options) => options,
        Err(message) => {
            print_error(&message);
            return print_help(1);
        }
    };
    match detect(&options) {
        Ok(probabilities) => {
            let mut out = BufWriter::new(io::stdout().lock());
            finish(write_results(&mut out, &options, &probabilities), 0)
        }
        Err(message) => {
            print_error(&message);
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn parse(args: &[&str]) -> Result<Options, String> {
        let args: Vec<OsString> = args.iter().map(OsString::from).collect();
        parse_options(&args).map_err(|message| String::from_utf8(message).unwrap())
    }

    #[track_caller]
    fn check_error(args: &[&str], want: &str) {
        let args = [&["a.wav"], args].concat();
        assert_eq!(parse(&args).unwrap_err(), format!("error: {want}"));
    }

    /// The strings were printed by C++ with "%.9g".
    #[test]
    fn number_format() {
        for (value, want) in [
            (0.0, "0"),
            (1.0, "1"),
            (0.5, "0.5"),
            (0.1, "0.100000001"),
            (0.4, "0.400000006"),
            (0.000123456789, "0.00012345679"),
            (0.0001, "9.99999975e-05"),
            (0.00010001, "0.000100010002"),
            (1e-5, "9.99999975e-06"),
            (1.5e-7, "1.50000005e-07"),
            (1e-10, "1.00000001e-10"),
            (1e-45, "1.40129846e-45"),
            (0.99999994, "0.99999994"),
            (0.9999999, "0.999999881"),
            // Exactly between two results: the last digit becomes even.
            (0.0001220703125, "0.000122070312"),
            // Rounds up to a new digit.
            (999999999.0, "1e+09"),
            (1e9, "1e+09"),
            (123456792.0, "123456792"),
            (-0.25, "-0.25"),
            (f32::NAN, "nan"),
        ] {
            assert_eq!(format_g9(value), want);
        }
    }

    #[test]
    fn defaults() {
        let options = parse(&["a.wav"]).unwrap();
        assert_eq!(options.wav_file, "a.wav");
        assert!(!options.probabilities_only);
        assert_eq!(options.threshold, 0.4);
        assert!(options.gain.unwrap().is_valid());
    }

    #[test]
    fn both_forms_of_an_option() {
        let options =
            parse(&["a.wav", "--target=-20", "--max-gain", "10", "--threshold", "1e-1"]).unwrap();
        assert_eq!(options.threshold, 0.1);
        let gain = options.gain.unwrap();
        assert_eq!((gain.target_db, gain.max_gain_db, gain.attack_ms), (-20.0, 10.0, 100.0));
    }

    #[test]
    fn no_gain_works_with_threshold() {
        let options = parse(&["a.wav", "--no-gain", "--threshold=1"]).unwrap();
        assert!(options.gain.is_none());
        assert_eq!(options.threshold, 1.0);
    }

    #[test]
    fn invalid_options() {
        check_error(&["--gain"], "--gain: unknown option");
        check_error(&["--target-x=1"], "--target-x=1: unknown option");
        check_error(&["--no-gain=1"], "--no-gain=1: unknown option");
        check_error(&["more.wav"], "more.wav: unknown option");
        check_error(&["--target"], "--target: missing value");
        check_error(&["--no-gain", "--no-gain"], "--no-gain: repeated option");
        check_error(&["--target=-20", "--target", "x"], "--target x: repeated option");
        for value in ["", " 1", "1 ", "x", "1x", "nan", "inf", "-infinity", "1e999", "0x1E"] {
            check_error(
                &["--attack-ms", value],
                &format!("--attack-ms {value}: not a finite number"),
            );
        }
        check_error(&["--threshold=1.1"], "--threshold=1.1: must be between 0 and 1");
        check_error(&["--threshold=-1"], "--threshold=-1: must be between 0 and 1");
        check_error(
            &["--max-gain=1", "--target=-9", "--no-gain"],
            "--target=-9: cannot be used with --no-gain",
        );
    }

    #[test]
    fn gain_settings_out_of_range() {
        check_error(&["--target=1"], "--target=1: must be at most 0");
        check_error(
            &["--silence-threshold=-23"],
            "--silence-threshold=-23: must be below the target level",
        );
        check_error(&["--target", "-80"], "--target -80: must be below the target level");
        check_error(
            &["--target=-30", "--silence-threshold=-20"],
            "--silence-threshold=-20: must be below the target level",
        );
        check_error(&["--attack-ms=0"], "--attack-ms=0: must be greater than 0");
        check_error(&["--release-ms=0"], "--release-ms=0: must be greater than 0");
        check_error(&["--max-gain=-1"], "--max-gain=-1: must be at least 0");
    }

    #[test]
    fn help_has_the_last_part_of_the_path() {
        for program in ["nvad", "/a/b/nvad", "C:\\a\\nvad"] {
            let help = String::from_utf8(help(&program.into())).unwrap();
            assert!(help.starts_with("Usage: nvad <wav_file> [options]\n"), "{help}");
            assert!(help.ends_with("\n  nvad sample/prepared.wav --probabilities-only\n"));
        }
    }
}

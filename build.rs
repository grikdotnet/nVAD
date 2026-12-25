//! Checks the model files and copies them to OUT_DIR, where src/model.rs embeds them.
//! FIRERED_MODEL_DIR selects another model directory; the file names are fixed.

use std::path::{Path, PathBuf};
use std::{env, fs, process};

/// Bytes in one CMVN file: 80 float32 values.
const CMVN_SIZE: usize = 320;

/// File name and expected size.
const FILES: [(&str, Option<usize>); 3] = [
    ("firered_vad_non_stream.nnef.tar", None),
    ("cmvn_means.bin", Some(CMVN_SIZE)),
    ("cmvn_istd.bin", Some(CMVN_SIZE)),
];

fn embed(model_dir: &Path, out_dir: &Path, name: &str, size: Option<usize>) -> Result<(), String> {
    let path = model_dir.join(name);
    println!("cargo::rerun-if-changed={}", path.display());
    let bytes = fs::read(&path).map_err(|e| format!("model file {}: {e}", path.display()))?;
    if let Some(expected) = size
        && bytes.len() != expected
    {
        return Err(format!(
            "{} has {} bytes, expected {expected} (80 float32 values)",
            path.display(),
            bytes.len()
        ));
    }
    fs::write(out_dir.join(name), bytes).map_err(|e| format!("cannot write {name}: {e}"))
}

fn main() {
    println!("cargo::rerun-if-env-changed=FIRERED_MODEL_DIR");
    let root = PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").unwrap());
    let out_dir = PathBuf::from(env::var_os("OUT_DIR").unwrap());
    let model_dir = root.join(env::var_os("FIRERED_MODEL_DIR").unwrap_or("model".into()));
    for (name, size) in FILES {
        if let Err(message) = embed(&model_dir, &out_dir, name, size) {
            eprintln!("error: {message}");
            process::exit(1);
        }
    }
}

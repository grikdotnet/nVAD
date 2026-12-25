#![forbid(unsafe_code)]

use std::process::ExitCode;

fn main() -> ExitCode {
    ExitCode::from(nvad::cli::main(std::env::args_os().collect()))
}

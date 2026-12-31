//! The `hat` commands ported to Rust. scripts/hat.sh runs them and falls back to Python for the rest.

mod paths;
mod payload;
mod registry;

use std::error::Error;
use std::ffi::OsString;
use std::io::{Read, Write};
use std::path::Path;
use std::process::ExitCode;

/// The command isn't ported: said before reading stdin or writing anything, so the launcher can run it in Python.
const NOT_PORTED: u8 = 97;
const USAGE: u8 = 2;
/// Where Python exits 1: no project found, or an error. The launcher turns it into 1. The binary itself never exits 1,
/// because that is also how the system's loader ends when it can't start it.
const NO: u8 = 96;

type Result<T> = std::result::Result<T, Box<dyn Error>>;

fn main() -> ExitCode {
    let args: Vec<OsString> = std::env::args_os().skip(1).collect();
    let (command, rest) = match args.split_first() {
        Some((command, rest)) => (command.to_str().unwrap_or(""), rest),
        None => ("", &args[..]),
    };
    let found = match (command, rest) {
        ("resolve", []) => resolve(None),
        ("resolve", [folder]) => resolve(Some(folder)),
        ("resolve-payload", []) => resolve_payload(),
        ("resolve" | "resolve-payload", _) => {
            eprintln!("usage: hat resolve [folder] | hat resolve-payload < payload.json");
            return ExitCode::from(USAGE);
        }
        _ => return ExitCode::from(NOT_PORTED),
    };
    match found {
        Ok(true) => ExitCode::SUCCESS,
        Ok(false) => ExitCode::from(NO),
        Err(err) => {
            eprintln!("hat {command}: {err}");
            ExitCode::from(NO)
        }
    }
}

/// Prints `id<TAB>root` of the project `folder` (or the current one) is in. False when it is in none.
fn resolve(folder: Option<&OsString>) -> Result<bool> {
    let folder = match folder {
        Some(folder) => folder.clone(),
        None => std::env::current_dir()?.into(),
    };
    let Some(project) = registry::resolve(&folder)? else {
        return Ok(false);
    };
    print_line(&[project.id.as_bytes(), project.root.as_bytes()])?;
    Ok(true)
}

/// The same for the `cwd` of a hook's JSON payload on stdin, with the project's state folder as a third field.
fn resolve_payload() -> Result<bool> {
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input)?;
    let folder = match payload::cwd(&input)? {
        Some(cwd) => cwd,
        None => std::env::current_dir()?.into(),
    };
    let Some(project) = registry::resolve(&folder)? else {
        return Ok(false);
    };
    let state = Path::new(&paths::home()?)
        .join("projects")
        .join(&project.id);
    let state = paths::norm(state.as_os_str())?;
    std::str::from_utf8(&state)?;
    print_line(&[project.id.as_bytes(), project.root.as_bytes(), &state])?;
    Ok(true)
}

fn print_line(fields: &[&[u8]]) -> std::io::Result<()> {
    let mut line = fields.join(&b'\t');
    line.push(b'\n');
    std::io::stdout().write_all(&line)
}

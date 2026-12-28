//! ~/.hat/projects.toml: which folder belongs to which project. Reads the subset of TOML that hat writes, exactly as
//! `load()` in scripts/hat.py does: `[project.<id>]` tables and `key = "string"` lines. Any other line is skipped.

use crate::{Result, paths};
use std::ffi::OsStr;
use std::io::ErrorKind;
use std::path::Path;

pub struct Project {
    pub id: String,
    pub root: String,
}

/// The registered project `folder` is in: the one with the longest root.
pub fn resolve(folder: &OsStr) -> Result<Option<Project>> {
    let folder = paths::norm(folder)?;
    let mut best: Option<Project> = None;
    for project in load()? {
        let depth = |p: &Project| p.root.chars().count();
        if paths::inside(&folder, project.root.as_bytes())
            && best.as_ref().is_none_or(|b| depth(&project) > depth(b))
        {
            best = Some(project);
        }
    }
    Ok(best)
}

fn load() -> Result<Vec<Project>> {
    match std::fs::read(Path::new(&paths::home()?).join("projects.toml")) {
        Ok(text) => Ok(parse(std::str::from_utf8(&text)?)),
        Err(err) if err.kind() == ErrorKind::NotFound => Ok(Vec::new()),
        Err(err) => Err(err.into()),
    }
}

/// Projects in the file's order. One without a root is left out, so no lookup ever matches an empty root.
fn parse(text: &str) -> Vec<Project> {
    let mut projects: Vec<Project> = Vec::new();
    let mut current = None;
    for line in text.split(is_line_end) {
        if let Some(id) = table(line) {
            current = projects.iter().position(|p| p.id == id).or_else(|| {
                projects.push(Project {
                    id: id.to_string(),
                    root: String::new(),
                });
                Some(projects.len() - 1)
            });
        } else if let (Some(i), Some(("root", value))) = (current, pair(line)) {
            projects[i].root = value.replace("\\\"", "\"").replace("\\\\", "\\");
        }
    }
    projects.retain(|p| !p.root.is_empty());
    projects
}

/// The id of a `[project.<id>]` line.
fn table(line: &str) -> Option<&str> {
    let line = line.trim_matches(is_space);
    let id = line.strip_prefix("[project.")?.strip_suffix(']')?;
    let valid = |c: char| c.is_ascii_alphanumeric() || "_.-".contains(c);
    (!id.is_empty() && id.chars().all(valid)).then_some(id)
}

/// The key and the still escaped value of a `key = "value"` line.
fn pair(line: &str) -> Option<(&str, &str)> {
    let (key, value) = line.split_once('=')?;
    let key = key.trim_matches(is_space);
    if key.is_empty() || !key.chars().all(|c| c.is_ascii_lowercase() || c == '_') {
        return None;
    }
    let value = value.trim_matches(is_space).strip_prefix('"')?;
    let mut chars = value.char_indices();
    while let Some((i, c)) = chars.next() {
        match c {
            '\\' => drop(chars.next()?),
            '"' => return (i + 1 == value.len()).then_some((key, &value[..i])),
            _ => {}
        }
    }
    None
}

/// What Python's str.splitlines() splits on.
fn is_line_end(c: char) -> bool {
    matches!(
        c,
        '\n' | '\r' | '\x0b' | '\x0c' | '\x1c'..='\x1e' | '\u{85}' | '\u{2028}' | '\u{2029}'
    )
}

/// What `\s` matches in Python.
fn is_space(c: char) -> bool {
    c.is_whitespace() || matches!(c, '\x1c'..='\x1f')
}

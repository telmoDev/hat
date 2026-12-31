//! hat's home, and one spelling per folder: absolute, symlinks resolved, forward slashes. Paths are bytes, because a
//! Unix path need not be UTF-8. Mirrors norm() and inside() of scripts/hat.py.

use crate::Result;
use std::borrow::Cow;
use std::ffi::{OsStr, OsString};
#[cfg(unix)]
use std::path::Path;
use std::path::PathBuf;

/// HAT_HOME, or ~/.hat.
pub fn home() -> Result<OsString> {
    if let Some(home) = std::env::var_os("HAT_HOME").filter(|h| !h.is_empty()) {
        return Ok(home);
    }
    let mut user = std::env::home_dir().ok_or("no home folder")?;
    if user.as_os_str().is_empty() {
        user = PathBuf::from("/"); // as Python reads an empty HOME
    }
    Ok(user.join(".hat").into())
}

pub fn norm(path: &OsStr) -> Result<Vec<u8>> {
    if path.as_encoded_bytes().contains(&0) {
        return Err("a path can't hold a NUL".into());
    }
    let mut path: Vec<u8> = real(path)?.as_os_str().as_encoded_bytes().to_vec();
    path.iter_mut()
        .filter(|b| **b == b'\\')
        .for_each(|b| *b = b'/');
    let path = trim_slashes(&path);
    Ok(if path.is_empty() { b"/" } else { path }.to_vec())
}

/// `path` is `root` or below it, both already normalized.
pub fn inside(path: &[u8], root: &[u8]) -> bool {
    let (path, root) = (key(path), key(root));
    path == root
        || path
            .strip_prefix(trim_slashes(&root))
            .is_some_and(|rest| rest.starts_with(b"/"))
}

fn trim_slashes(path: &[u8]) -> &[u8] {
    let end = path.iter().rposition(|b| *b != b'/').map_or(0, |i| i + 1);
    &path[..end]
}

/// The comparable form of a path: Windows ignores the case.
fn key(path: &[u8]) -> Cow<'_, [u8]> {
    if cfg!(windows) {
        Cow::Owned(String::from_utf8_lossy(path).to_lowercase().into_bytes())
    } else {
        Cow::Borrowed(path)
    }
}

/// The path with every symlink resolved. Unlike fs::canonicalize, what doesn't exist is kept as written, and so is a
/// link that loops.
#[cfg(unix)]
fn real(path: &OsStr) -> Result<PathBuf> {
    use std::collections::HashMap;
    use std::path::Component;

    enum Step {
        Up,
        Into(OsString),
        /// Everything the link at this path pointed to has been walked.
        Followed(PathBuf),
    }
    /// The steps of a path, last first, so they can be popped in order.
    fn steps(path: &Path) -> impl Iterator<Item = Step> {
        path.components().rev().filter_map(|c| match c {
            Component::ParentDir => Some(Step::Up),
            Component::Normal(name) => Some(Step::Into(name.to_owned())),
            _ => None,
        })
    }

    let mut todo: Vec<Step> = steps(&absolute(path)?).collect();
    let mut at = PathBuf::from("/");
    let mut links: HashMap<PathBuf, Option<PathBuf>> = HashMap::new(); // None while it is being followed
    while let Some(step) = todo.pop() {
        let next = match step {
            Step::Up => {
                at.pop();
                continue;
            }
            Step::Followed(link) => {
                links.insert(link, Some(at.clone()));
                continue;
            }
            Step::Into(name) => at.join(name),
        };
        if let Some(known) = links.get(&next) {
            at = known.clone().unwrap_or(next);
            continue;
        }
        let Ok(target) = std::fs::read_link(&next) else {
            at = next;
            continue;
        };
        if target.is_absolute() {
            at = PathBuf::from("/");
        }
        links.insert(next.clone(), None);
        todo.push(Step::Followed(next));
        todo.extend(steps(&target));
    }
    Ok(at)
}

/// Absolute, with `..` taken off the text before any link is followed (Python's abspath).
#[cfg(unix)]
fn absolute(path: &OsStr) -> Result<PathBuf> {
    use std::path::Component;
    let mut out = PathBuf::from("/");
    let full = if Path::new(path).is_absolute() {
        PathBuf::from(path)
    } else {
        std::env::current_dir()?.join(path)
    };
    for part in full.components() {
        match part {
            Component::ParentDir => drop(out.pop()),
            Component::Normal(name) => out.push(name),
            _ => {}
        }
    }
    Ok(out)
}

/// The path with links and junctions resolved. What doesn't exist is kept as written below what does.
#[cfg(windows)]
fn real(path: &OsStr) -> Result<PathBuf> {
    let full = if path.is_empty() {
        std::env::current_dir()?
    } else {
        std::path::absolute(path)?
    };
    for existing in full.ancestors() {
        if let Ok(real) = existing.canonicalize() {
            let rest = full.strip_prefix(existing)?;
            return Ok(plain(real).join(rest));
        }
    }
    Ok(full)
}

/// Without the `\\?\` that canonicalize adds.
#[cfg(windows)]
fn plain(path: PathBuf) -> PathBuf {
    match path.to_str() {
        Some(text) => match text.strip_prefix(r"\\?\UNC\") {
            Some(share) => PathBuf::from(format!(r"\\{share}")),
            None => PathBuf::from(text.strip_prefix(r"\\?\").unwrap_or(text)),
        },
        None => path,
    }
}

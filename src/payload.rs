//! The JSON a hook receives on stdin. Only `cwd` is read; the rest may be large, deeply nested or hold strings cut in
//! the middle of a character (lone surrogates), so it is checked for syntax and never decoded.

use crate::Result;
use serde::de::{Deserializer, MapAccess, Visitor};
use serde_json::value::RawValue;
use std::ffi::OsString;
use std::fmt;

/// The payload's folder; None when it has none (absent, or a value Python takes as false).
pub fn cwd(input: &[u8]) -> Result<Option<OsString>> {
    let text = match std::str::from_utf8(input)? {
        "" => "{}",
        text => text,
    };
    let mut de = serde_json::Deserializer::from_str(text);
    let value = de.deserialize_map(Cwd)?;
    de.end()?;
    match value.map(RawValue::get) {
        None => Ok(None),
        Some(raw) if raw.starts_with('"') => {
            let bytes = string(raw)?;
            Ok(if bytes.is_empty() {
                None
            } else {
                Some(os_string(bytes)?)
            })
        }
        Some(raw) if is_false(raw) => Ok(None),
        Some(_) => Err("cwd is not a string".into()),
    }
}

/// Finds the value of `cwd`, the last one if it is repeated.
struct Cwd;

impl<'de> Visitor<'de> for Cwd {
    type Value = Option<&'de RawValue>;

    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a hook payload object")
    }

    fn visit_map<A: MapAccess<'de>>(
        self,
        mut map: A,
    ) -> std::result::Result<Self::Value, A::Error> {
        let mut found = None;
        while let Some((key, value)) = map.next_entry::<&RawValue, &RawValue>()? {
            if string(key.get()).is_ok_and(|key| key == b"cwd") {
                found = Some(value);
            }
        }
        Ok(found)
    }
}

/// A JSON string's bytes: UTF-8, with any lone surrogate encoded as if it were a character.
fn string(raw: &str) -> serde_json::Result<Vec<u8>> {
    struct Bytes;
    impl Visitor<'_> for Bytes {
        type Value = Vec<u8>;
        fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
            f.write_str("a string")
        }
        fn visit_bytes<E>(self, bytes: &[u8]) -> std::result::Result<Vec<u8>, E> {
            Ok(bytes.to_vec())
        }
    }
    serde_json::Deserializer::from_str(raw).deserialize_bytes(Bytes)
}

/// null, false, zero, [] or {}.
fn is_false(raw: &str) -> bool {
    let empty = |open, close| {
        raw.strip_prefix(open)
            .and_then(|r| r.strip_suffix(close))
            .is_some_and(|inner| inner.trim().is_empty())
    };
    matches!(raw, "null" | "false")
        || raw.parse::<f64>().is_ok_and(|n| n == 0.0)
        || empty('[', ']')
        || empty('{', '}')
}

/// A file name from a JSON string. As in Python, U+DC80–U+DCFF stand for the bytes 80–FF of a name that isn't UTF-8,
/// and any other lone surrogate can't be in a name.
#[cfg(unix)]
fn os_string(bytes: Vec<u8>) -> Result<OsString> {
    use std::os::unix::ffi::OsStringExt;
    let mut name = Vec::with_capacity(bytes.len());
    let mut rest = &bytes[..];
    while let Some((&first, tail)) = rest.split_first() {
        match *rest {
            [0xED, b @ 0xB2..=0xB3, c, ..] => {
                name.push((b & 1) << 6 | (c & 0x3F) | 0x80);
                rest = &rest[3..];
            }
            [0xED, 0xA0..=0xBF, ..] => return Err("cwd has a lone surrogate".into()),
            _ => {
                name.push(first);
                rest = tail;
            }
        }
    }
    Ok(OsString::from_vec(name))
}

#[cfg(windows)]
fn os_string(bytes: Vec<u8>) -> Result<OsString> {
    Ok(String::from_utf8(bytes)?.into())
}

//! Strict Android Base64.DEFAULT / CRLF wire representation normalizer.
//! No arbitrary whitespace stripping, padding recovery, or secret logging.
//! AOSP fixed 07dcca55/core/java/android/util/Base64.java: every 19 output
//! tuples (76 columns), nonempty output finishes with LF or CRLF.
use zeroize::Zeroizing;
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Layout {
    Unwrapped,
    AndroidLf,
    AndroidCrLf,
}
/// Normalize only documented canonical line boundaries. Alphabet, padding,
/// tail bits and decoded-size limits are checked separately by the caller.
pub fn normalize(input: &str) -> Option<(Zeroizing<String>, Layout)> {
    if input.is_empty() || input.len() > 256 || !input.is_ascii() {
        return None;
    }
    if !input.contains(['\n', '\r']) {
        if input.bytes().any(|x| x.is_ascii_whitespace()) {
            return None;
        }
        return Some((Zeroizing::new(input.to_owned()), Layout::Unwrapped));
    }
    let (sep, layout) = if input.contains('\r') {
        ("\r\n", Layout::AndroidCrLf)
    } else {
        ("\n", Layout::AndroidLf)
    };
    let trimmed = input.strip_suffix(sep)?;
    if trimmed.is_empty() {
        return None;
    }
    let mut compact = Zeroizing::new(String::new());
    let mut lines = trimmed.split(sep).peekable();
    while let Some(line) = lines.next() {
        if line.is_empty()
            || line.len() > 76
            || line.len() % 4 != 0
            || (lines.peek().is_some() && line.len() != 76)
            || line.bytes().any(|b| b.is_ascii_whitespace())
        {
            return None;
        }
        // Padding can only occur in the final line.
        if lines.peek().is_some() && line.contains('=') {
            return None;
        }
        compact.push_str(line)
    }
    Some((compact, layout))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exact_aosp_line_wrapping_only() {
        let first = "A".repeat(76);
        let tail = "AQ==";
        for (sep, layout) in [("\n", Layout::AndroidLf), ("\r\n", Layout::AndroidCrLf)] {
            let wrapped = format!("{first}{sep}{tail}{sep}");
            let (actual, kind) = normalize(&wrapped).unwrap();
            assert_eq!(actual.as_str(), format!("{first}{tail}"));
            assert_eq!(kind, layout);
            assert_eq!(normalize(&format!("{tail}{sep}")).unwrap().0.as_str(), tail);
        }
        for v in [
            format!("{first}\n{tail}"),
            format!("AAAA\n{tail}\n"),
            format!("{first}\r\n{tail}\n"),
            "AAAA\n\n".into(),
            "AAAA \n".into(),
            " A==".into(),
            "AAAA\r".into(),
            format!("{}=\n{tail}\n", "A".repeat(75)),
        ] {
            assert!(normalize(&v).is_none());
        }
        assert_eq!(normalize("AQ==").unwrap().1, Layout::Unwrapped);
    }
}

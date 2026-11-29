/// Recognizes addresses eligible for a confirmation prompt, never permission to open directly.
pub(super) fn allowed_external_uri(uri: &str) -> bool {
    if uri.bytes().any(|b| b <= b' ' || b == 0x7f || b == b'\\') {
        return false;
    }
    let Some((scheme, rest)) = uri.split_once(':') else {
        return false;
    };
    if scheme.eq_ignore_ascii_case("http") || scheme.eq_ignore_ascii_case("https") {
        let Some(authority) = rest
            .strip_prefix("//")
            .and_then(|r| r.split(['/', '?', '#']).next())
        else {
            return false;
        };
        !authority.is_empty() && !authority.starts_with(':')
    } else {
        scheme.eq_ignore_ascii_case("mailto") && !rest.is_empty()
    }
}

#[cfg(test)]
mod tests {
    use super::allowed_external_uri;
    #[test]
    fn external_links_are_default_deny() {
        for uri in [
            "javascript:alert(1)",
            "file:///C:/secret.pdf",
            "cmd:/c calc.exe",
            "shell:AppsFolder",
            "data:text/html,test",
            "ftp://example.org",
            "C:\\Windows\\notepad.exe",
            "//example.org",
            "https:\\example.org",
            "https://",
            "http:///host",
            "mailto:",
            " https://example.org",
            "https://example.org\nfile:///x",
        ] {
            assert!(!allowed_external_uri(uri), "must block {uri:?}");
        }
    }
    #[test]
    fn web_and_mail_addresses_are_eligible_only_for_confirmation() {
        for uri in [
            "http://example.org",
            "https://example.org/document?q=x#page",
            "HTTPS://example.org",
            "mailto:reader@example.org?subject=PDF",
        ] {
            assert!(
                allowed_external_uri(uri),
                "must offer confirmation for {uri:?}"
            );
        }
    }
}

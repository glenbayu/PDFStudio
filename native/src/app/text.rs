use serde_json::{Value, json};
use similar::{ChangeTag, TextDiff};

/// Keep styles on unchanged text and inherit the edited range's style for inserted text.
/// Runs are rebuilt only on Apply, not while painting or typing.
pub(super) fn restyle_text(old: &str, new: &str, runs: &Value) -> Value {
    if old == new {
        return runs.clone();
    }
    let old_len = old.chars().count();
    let mut styles = Vec::with_capacity(old_len);
    if let Some(runs) = runs.as_array() {
        for run in runs {
            let style = (
                run[1].as_bool().unwrap_or(false),
                run[2].as_bool().unwrap_or(false),
            );
            styles.extend(run[0].as_str().unwrap_or("").chars().map(|_| style));
        }
    }
    let fallback = styles.first().copied().unwrap_or((false, false));
    styles.resize(old_len, fallback);
    let mut output: Vec<(String, bool, bool)> = Vec::new();
    let mut old_index = 0;
    let mut replacement_style = None;
    let diff = TextDiff::from_chars(old, new);
    for change in diff.iter_all_changes() {
        if change.tag() == ChangeTag::Delete {
            replacement_style = replacement_style.or_else(|| styles.get(old_index).copied());
            old_index += change.value().chars().count();
            continue;
        }
        for ch in change.value().chars() {
            let style = if change.tag() == ChangeTag::Equal {
                replacement_style = None;
                let style = styles.get(old_index).copied().unwrap_or(fallback);
                old_index += 1;
                style
            } else {
                replacement_style
                    .or_else(|| styles.get(old_index).or_else(|| styles.last()).copied())
                    .unwrap_or(fallback)
            };
            if let Some(last) = output.last_mut().filter(|run| (run.1, run.2) == style) {
                last.0.push(ch);
            } else {
                output.push((ch.to_string(), style.0, style.1));
            }
        }
    }
    json!(output)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unchanged_mixed_styles_round_trip() {
        let runs = json!([
            ["Hello ", false, false],
            ["bold", true, false],
            [" and italic", false, true]
        ]);
        assert_eq!(
            restyle_text("Hello bold and italic", "Hello bold and italic", &runs),
            runs
        );
    }
    #[test]
    fn separate_edits_preserve_intervening_inline_styles() {
        assert_eq!(
            restyle_text(
                "A B C",
                "x A B C y",
                &json!([
                    ["A ", true, false],
                    ["B", false, true],
                    [" C", false, false]
                ])
            ),
            json!([
                ["x A ", true, false],
                ["B", false, true],
                [" C y", false, false]
            ])
        );
    }
    #[test]
    fn inserted_text_inherits_style_without_flattening_suffix() {
        assert_eq!(
            restyle_text(
                "Red blue",
                "Red bright blue",
                &json!([["Red ", true, false], ["blue", false, true]])
            ),
            json!([["Red ", true, false], ["bright blue", false, true]])
        );
    }
    #[test]
    fn unicode_replacement_and_empty_text_are_safe() {
        assert_eq!(
            restyle_text(
                "é猫!",
                "é犬!",
                &json!([["é", true, false], ["猫!", false, true]])
            ),
            json!([["é", true, false], ["犬!", false, true]])
        );
        assert_eq!(
            restyle_text("text", "", &json!([["text", true, true]])),
            json!([])
        );
        assert_eq!(
            restyle_text("", "new", &Value::Null),
            json!([["new", false, false]])
        );
    }
}

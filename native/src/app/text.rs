use serde_json::{Value, json};
use similar::{ChangeTag, TextDiff};

const STYLE_KEYS: [&str; 6] = ["font_name", "font_xref", "size", "color", "bold", "italic"];

pub(super) fn same_style(a: &Value, b: &Value) -> bool {
    STYLE_KEYS.iter().all(|key| a[*key] == b[*key])
}

pub(super) fn append_run(output: &mut Vec<Value>, style: &Value, text: &str) {
    if text.is_empty() {
        return;
    }
    if let Some(last) = output.last_mut().filter(|run| same_style(run, style)) {
        if let Some(Value::String(existing)) = last.get_mut("text") {
            existing.push_str(text);
        }
    } else {
        let mut run = json!({"text":text});
        for key in STYLE_KEYS {
            run[key] = style[key].clone();
        }
        output.push(run);
    }
}

/// Preserve every PDF font attribute; inserted text inherits the edited run.
pub(super) fn restyle_text(old: &str, new: &str, runs: &Value) -> Value {
    if old == new {
        return runs.clone();
    }
    let empty = json!({"font_name":"","font_xref":0,"size":12.0,"color":[0,0,0],"bold":false,"italic":false});
    let source = runs.as_array().map(Vec::as_slice).unwrap_or(&[]);
    let mut run_index = 0;
    let mut run_end = source
        .first()
        .and_then(|r| r["text"].as_str())
        .unwrap_or("")
        .chars()
        .count();
    let mut source_style = |index: usize| {
        while index >= run_end && run_index + 1 < source.len() {
            run_index += 1;
            run_end += source[run_index]["text"]
                .as_str()
                .unwrap_or("")
                .chars()
                .count();
        }
        source.get(run_index).unwrap_or(&empty)
    };
    let mut output = Vec::new();
    let mut old_index = 0;
    let mut replacement_style = None;
    let diff = TextDiff::from_chars(old, new);
    for change in diff.iter_all_changes() {
        if change.tag() == ChangeTag::Delete {
            replacement_style = replacement_style.or_else(|| Some(source_style(old_index)));
            old_index += change.value().chars().count();
            continue;
        }
        for ch in change.value().chars() {
            let style = if change.tag() == ChangeTag::Equal {
                replacement_style = None;
                let style = source_style(old_index);
                old_index += 1;
                style
            } else {
                replacement_style.unwrap_or_else(|| source_style(old_index))
            };
            append_run(&mut output, style, ch.encode_utf8(&mut [0; 4]));
        }
    }
    json!(output)
}

#[cfg(test)]
mod tests {
    use super::*;

    pub(super) fn run(text: &str, font: &str, size: f64, color: [f64; 3]) -> Value {
        json!({"text":text,"font_name":font,"font_xref":if font=="Embedded" {17} else {18},
            "size":size,"color":color,"bold":false,"italic":false})
    }

    #[test]
    fn equal_bold_and_italic_do_not_merge_distinct_pdf_fonts() {
        let first = run("ID: ", "Embedded", 9.0, [0.0, 0.0, 0.0]);
        let mut number = run("123", "Numeric", 11.0, [0.2, 0.3, 0.4]);
        let runs = json!([first, number]);
        let output = restyle_text("ID: 123", "ID: 12345", &runs);
        number["text"] = json!("12345");
        assert_eq!(output, json!([first, number]));
        assert_eq!(restyle_text("ID: 123", "ID: 123", &runs), runs);
    }

    #[test]
    fn newline_unicode_and_multiple_insertions_keep_run_attributes() {
        let first = run("Aé ", "Embedded", 9.0, [0.1, 0.2, 0.3]);
        let second = run("猫Z", "Numeric", 11.0, [0.0, 0.0, 0.0]);
        let runs = json!([first, second]);
        let output = restyle_text("Aé 猫Z", "xAé \n犬Z!", &runs);
        assert_eq!(output[0]["text"], "xAé ");
        assert_eq!(output[1]["text"], "\n犬Z!");
        assert!(same_style(&output[0], &first));
        assert!(same_style(&output[1], &second));
        assert_eq!(restyle_text("Aé 猫Z", "", &runs), json!([]));
    }
}

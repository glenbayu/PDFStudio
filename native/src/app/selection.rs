use serde_json::Value;
use std::collections::BTreeSet;

#[derive(Clone, Debug)]
pub(super) struct WordSelection {
    pub page: usize,
    pub revision: u64,
    pub ids: BTreeSet<u64>,
    anchor: u64,
    base: BTreeSet<u64>,
}

pub(super) fn ordered_words(model: &Value) -> Vec<&Value> {
    let mut words: Vec<_> = model["words"].as_array().into_iter().flatten().collect();
    words.sort_by_key(|w| {
        (
            w["block"].as_u64().unwrap_or(0),
            w["line"].as_u64().unwrap_or(0),
            w["id"].as_u64().unwrap_or(0),
        )
    });
    words
}

pub(super) fn word_at(model: &Value, point: [f64; 2], nearest: bool) -> Option<u64> {
    let words = model["words"].as_array()?;
    let distance = |w: &Value| -> f64 {
        let Some(r) = w["rect"].as_array().filter(|r| r.len() == 4) else {
            return f64::INFINITY;
        };
        let dx = (r[0].as_f64().unwrap_or(0.0) - point[0]).max(0.0)
            + (point[0] - r[2].as_f64().unwrap_or(0.0)).max(0.0);
        let dy = (r[1].as_f64().unwrap_or(0.0) - point[1]).max(0.0)
            + (point[1] - r[3].as_f64().unwrap_or(0.0)).max(0.0);
        dx * dx + dy * dy
    };
    words
        .iter()
        .filter(|w| nearest || distance(w) == 0.0)
        .min_by(|a, b| distance(a).total_cmp(&distance(b)))?["id"]
        .as_u64()
}

impl WordSelection {
    pub fn new(page: usize, revision: u64, anchor: u64) -> Self {
        Self {
            page,
            revision,
            ids: BTreeSet::from([anchor]),
            anchor,
            base: BTreeSet::new(),
        }
    }
    pub fn valid(&self, page: usize, revision: u64) -> bool {
        self.page == page && self.revision == revision
    }
    pub fn click(&mut self, word: u64, additive: bool) {
        if !additive {
            self.ids.clear();
        }
        if !self.ids.insert(word) {
            self.ids.remove(&word);
        }
        self.anchor = word;
        self.base.clear();
    }
    pub fn begin_drag(&mut self, word: u64, additive: bool) {
        self.base = if additive {
            self.ids.clone()
        } else {
            BTreeSet::new()
        };
        self.anchor = word;
        self.ids.clone_from(&self.base);
        self.ids.insert(word);
    }
    pub fn extend(&mut self, model: &Value, end: u64) {
        let words = ordered_words(model);
        let Some(a) = words
            .iter()
            .position(|w| w["id"].as_u64() == Some(self.anchor))
        else {
            return;
        };
        let Some(b) = words.iter().position(|w| w["id"].as_u64() == Some(end)) else {
            return;
        };
        self.ids.clone_from(&self.base);
        self.ids.extend(
            words[a.min(b)..=a.max(b)]
                .iter()
                .filter_map(|w| w["id"].as_u64()),
        );
    }
    pub fn char_ids(&self, model: &Value) -> Vec<u64> {
        let mut ids = BTreeSet::new();
        for word in model["words"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|w| w["id"].as_u64().is_some_and(|id| self.ids.contains(&id)))
        {
            ids.extend(
                word["chars"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(Value::as_u64),
            );
        }
        ids.into_iter().collect()
    }
    pub fn text(&self, model: &Value) -> String {
        let mut text = String::new();
        let mut previous = None;
        for word in ordered_words(model)
            .into_iter()
            .filter(|w| w["id"].as_u64().is_some_and(|id| self.ids.contains(&id)))
        {
            let line = (word["block"].as_u64(), word["line"].as_u64());
            if !text.is_empty() {
                text.push(if previous == Some(line) { ' ' } else { '\n' });
            }
            text.push_str(word["text"].as_str().unwrap_or(""));
            previous = Some(line);
        }
        text
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn model() -> Value {
        json!({"words":[
            {"id":3,"text":"next","block":0,"line":1,"chars":[13,14,15,16],"rect":[0,20,30,30]},
            {"id":0,"text":"first","block":0,"line":0,"chars":[0,1,2,3,4],"rect":[0,0,30,10]},
            {"id":2,"text":"last","block":0,"line":0,"chars":[9,10,11,12],"rect":[70,0,100,10]},
            {"id":1,"text":"mid","block":0,"line":0,"chars":[6,7,8],"rect":[35,0,65,10]},
            {"id":4,"text":"neighbor","block":1,"line":0,"chars":[20,21],"rect":[150,0,200,10]}
        ]})
    }
    #[test]
    fn reverse_multiline_drag_selects_words_not_bounding_box_neighbors() {
        let model = model();
        let mut selection = WordSelection::new(2, 7, 3);
        selection.extend(&model, 1);
        assert_eq!(selection.text(&model), "mid last\nnext");
        assert_eq!(selection.ids, BTreeSet::from([1, 2, 3]));
        assert_eq!(selection.char_ids(&model), (6..=16).collect::<Vec<_>>());
        assert!(!selection.valid(3, 7));
        assert!(!selection.valid(2, 8));
    }
    #[test]
    fn control_click_toggles_disjoint_words_and_copy_uses_reading_order() {
        let model = model();
        let mut selection = WordSelection::new(0, 1, 3);
        selection.click(0, true);
        assert_eq!(selection.text(&model), "first\nnext");
        assert_eq!(
            selection.char_ids(&model),
            vec![0, 1, 2, 3, 4, 13, 14, 15, 16]
        );
        selection.click(3, true);
        assert_eq!(selection.text(&model), "first");
        selection.begin_drag(2, true);
        selection.extend(&model, 3);
        assert_eq!(selection.text(&model), "first last\nnext");
        assert_eq!(word_at(&model, [40.0, 5.0], false), Some(1));
        assert_eq!(word_at(&model, [110.0, 15.0], false), None);
    }
}

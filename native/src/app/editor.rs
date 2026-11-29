use super::*;
use std::ops::Range;

pub(super) struct TextEditor {
    pub doc: u64,
    pub page: usize,
    pub info: Value,
    pub text: String,
    pub runs: Value,
    pub zoom: f32,
    id: egui::Id,
    last_text: String,
    selection: Range<usize>,
    focus_next: bool,
    typing_style: Option<(bool, bool)>,
    original_size: f64,
}
pub(super) enum EditOutcome {
    Keep,
    Commit,
    Cancel,
}
impl TextEditor {
    pub fn new(doc: u64, page: usize, mut info: Value, zoom: f32, serial: u64) -> Self {
        let text = info["text"].as_str().unwrap_or("").to_owned();
        if !info["rich_runs"].is_array() {
            info["rich_runs"] = json!([[
                text,
                info["bold"].as_bool().unwrap_or(false),
                info["italic"].as_bool().unwrap_or(false)
            ]]);
        }
        let original_size = info["size"].as_f64().unwrap_or(12.0);
        Self {
            doc,
            page,
            runs: info["rich_runs"].clone(),
            last_text: text.clone(),
            text,
            info,
            zoom,
            id: egui::Id::unique(("inline-text", doc, page, serial)),
            selection: 0..0,
            focus_next: true,
            typing_style: None,
            original_size,
        }
    }
    fn synchronize(&mut self) {
        if self.last_text == self.text {
            return;
        }
        let mut runs = restyle_text(&self.last_text, &self.text, &self.runs);
        if let Some((bold, italic)) = self.typing_style {
            let diff = similar::TextDiff::from_chars(&self.last_text, &self.text);
            for change in diff
                .iter_all_changes()
                .filter(|c| c.tag() == similar::ChangeTag::Insert)
            {
                if let Some(start) = change.new_index() {
                    set_style(
                        &self.text,
                        &mut runs,
                        start..start + change.value().chars().count(),
                        Some(bold),
                        Some(italic),
                    );
                }
            }
        }
        self.runs = runs;
        self.last_text.clone_from(&self.text);
    }
    fn toggle(&mut self, bold: bool) {
        self.synchronize();
        if self.selection.is_empty() {
            let mut style = self
                .typing_style
                .unwrap_or_else(|| style_at(&self.runs, self.selection.start));
            if bold {
                style.0 = !style.0;
            } else {
                style.1 = !style.1;
            }
            self.typing_style = Some(style);
        } else {
            let enabled = !range_style_enabled(&self.runs, self.selection.clone(), bold);
            set_style(
                &self.text,
                &mut self.runs,
                self.selection.clone(),
                bold.then_some(enabled),
                (!bold).then_some(enabled),
            );
            self.typing_style = None;
        }
        self.focus_next = true;
    }
    fn dirty(&self) -> bool {
        self.text != self.info["text"].as_str().unwrap_or("")
            || self.runs != self.info["rich_runs"]
            || self.info["size"].as_f64().unwrap_or(12.0) != self.original_size
    }
    pub fn show(&mut self, ui: &mut egui::Ui, screen: egui::Rect) -> EditOutcome {
        let ctx = ui.ctx().clone();
        let fresh = self.focus_next;
        let mut commit = false;
        let mut cancel = false;
        if commands::consume_editor(&ctx, "text.cancel") {
            cancel = true;
        }
        if commands::consume_editor(&ctx, "text.commit") {
            commit = true;
        }
        if commands::consume_editor(&ctx, "text.bold") {
            self.toggle(true);
        }
        if commands::consume_editor(&ctx, "text.italic") {
            self.toggle(false);
        }
        let shown = egui::Area::new(egui::Id::unique("paragraph-editor"))
            .fixed_pos(screen.min)
            .order(egui::Order::Foreground)
            .show(&ctx, |ui| {
                egui::Frame::new()
                    .fill(ui.visuals().window_fill())
                    .stroke(egui::Stroke::new(1.0, theme::BLUE))
                    .inner_margin(6)
                    .show(ui, |ui| {
                        ui.set_width(screen.width().max(280.0));
                        let last_text = &self.last_text;
                        let runs = &self.runs;
                        let color = ui.visuals().text_color();
                        let size = (self.info["size"].as_f64().unwrap_or(12.0) as f32 * self.zoom)
                            .clamp(12.0, 28.0);
                        let mut layouter =
                            |ui: &egui::Ui, text: &dyn egui::TextBuffer, width: f32| {
                                let updated;
                                let styled = if text.as_str() == last_text {
                                    runs
                                } else {
                                    updated = restyle_text(last_text, text.as_str(), runs);
                                    &updated
                                };
                                let mut job = egui::text::LayoutJob::default();
                                job.wrap.max_width = width;
                                if let Some(runs) = styled.as_array() {
                                    for run in runs {
                                        let mut format = egui::TextFormat::simple(
                                            egui::FontId::new(
                                                size,
                                                if run[1].as_bool().unwrap_or(false) {
                                                    egui::FontFamily::Name("semibold".into())
                                                } else {
                                                    egui::FontFamily::Proportional
                                                },
                                            ),
                                            color,
                                        );
                                        format.italics = run[2].as_bool().unwrap_or(false);
                                        job.append(run[0].as_str().unwrap_or(""), 0.0, format);
                                    }
                                }
                                ui.fonts_mut(|fonts| fonts.layout_job(job))
                            };
                        let output = egui::TextEdit::multiline(&mut self.text)
                            .id(self.id)
                            .desired_width(screen.width().max(280.0))
                            .desired_rows(4)
                            .return_key(commands::editor_shortcut("text.newline"))
                            .layouter(&mut layouter)
                            .show(ui);
                        if self.focus_next {
                            output.response.request_focus();
                            self.focus_next = false;
                        }
                        if let Some(range) = output.cursor_range {
                            let range = range.as_sorted_char_range();
                            let selection = range.start.0..range.end.0;
                            if selection != self.selection && !output.response.changed() {
                                self.typing_style = None;
                            }
                            self.selection = selection;
                        }
                        self.synchronize();
                        ui.horizontal(|ui| {
                            let mut size = self.info["size"].as_f64().unwrap_or(12.0);
                            if ui
                                .add(
                                    egui::DragValue::new(&mut size)
                                        .range(4.0..=144.0)
                                        .suffix(" pt"),
                                )
                                .changed()
                            {
                                self.info["size"] = json!(size);
                            }
                            let style = self
                                .typing_style
                                .unwrap_or_else(|| style_at(&self.runs, self.selection.start));
                            if ui
                                .selectable_label(style.0, "Bold")
                                .on_hover_text("Ctrl+B: toggle selected text or typing style")
                                .clicked()
                            {
                                self.toggle(true);
                            }
                            if ui
                                .selectable_label(style.1, "Italic")
                                .on_hover_text("Ctrl+I: toggle selected text or typing style")
                                .clicked()
                            {
                                self.toggle(false);
                            }
                        });
                        ui.horizontal(|ui| {
                            if ui.button("Apply text").clicked() {
                                commit = true;
                            }
                            if ui.button("Cancel").clicked() {
                                cancel = true;
                            }
                            ui.small("Enter applies · Shift+Enter inserts a line · Esc cancels");
                        });
                    });
            });
        if !fresh
            && ctx.input(|i| {
                i.pointer.any_pressed()
                    && i.pointer
                        .interact_pos()
                        .is_some_and(|p| !shown.response.rect.contains(p))
            })
        {
            commit = true;
        }
        if cancel {
            EditOutcome::Cancel
        } else if commit {
            EditOutcome::Commit
        } else {
            EditOutcome::Keep
        }
    }
}
impl StudioApp {
    pub(super) fn commit_text_editor(&mut self) {
        let Some(mut editor) = self.edit_text.take() else {
            return;
        };
        editor.synchronize();
        if !editor.dirty() {
            return;
        }
        let info = editor.info;
        let mut args = json!({"page":editor.page,"rect":info["rect"],"new_text":editor.text,"fontsize":info["size"],"font":info["font"],"color":info["color"],"bg":info["bg"],"rich_runs":editor.runs});
        for key in [
            "bold",
            "italic",
            "baseline",
            "single",
            "font_name",
            "line_gap",
            "indent",
            "align",
            "style_fonts",
        ] {
            if let Some(value) = info.get(key) {
                args[key] = value.clone();
            }
        }
        self.execute("replace_text", args, Some(editor.doc), false);
    }
    pub(super) fn switch_document(&mut self, active: Option<u64>) {
        if self.active != active {
            self.commit_text_editor();
            self.active = active;
        }
    }
    pub(super) fn finish_editor_on_workspace_change(&mut self) {
        if self.edit_text.as_ref().is_some_and(|e| {
            self.current().is_none_or(|d| {
                d.info.id != e.doc || d.page != e.page || d.grid || (d.zoom - e.zoom).abs() > 0.001
            })
        }) {
            self.commit_text_editor();
        }
    }
}
fn style_at(runs: &Value, index: usize) -> (bool, bool) {
    let mut offset = 0;
    let mut last = (false, false);
    if let Some(runs) = runs.as_array() {
        for run in runs {
            let count = run[0].as_str().unwrap_or("").chars().count();
            let style = (
                run[1].as_bool().unwrap_or(false),
                run[2].as_bool().unwrap_or(false),
            );
            if index < offset + count {
                return style;
            }
            offset += count;
            last = style;
        }
    }
    last
}
fn range_style_enabled(runs: &Value, range: Range<usize>, bold: bool) -> bool {
    let mut offset = 0;
    if let Some(runs) = runs.as_array() {
        for run in runs {
            let end = offset + run[0].as_str().unwrap_or("").chars().count();
            if offset < range.end
                && end > range.start
                && !run[if bold { 1 } else { 2 }].as_bool().unwrap_or(false)
            {
                return false;
            }
            offset = end;
        }
    }
    true
}
fn set_style(
    text: &str,
    runs: &mut Value,
    range: Range<usize>,
    bold: Option<bool>,
    italic: Option<bool>,
) {
    let mut output: Vec<(String, bool, bool)> = Vec::new();
    let mut source = runs.as_array().into_iter().flatten();
    let mut remaining = 0;
    let mut base = (false, false);
    for (i, ch) in text.chars().enumerate() {
        while remaining == 0 {
            let Some(run) = source.next() else {
                break;
            };
            remaining = run[0].as_str().unwrap_or("").chars().count();
            base = (
                run[1].as_bool().unwrap_or(false),
                run[2].as_bool().unwrap_or(false),
            );
        }
        remaining = remaining.saturating_sub(1);
        let mut style = base;
        if range.contains(&i) {
            if let Some(b) = bold {
                style.0 = b;
            }
            if let Some(it) = italic {
                style.1 = it;
            }
        }
        if let Some(last) = output.last_mut().filter(|r| (r.1, r.2) == style) {
            last.0.push(ch);
        } else {
            output.push((ch.to_string(), style.0, style.1));
        }
    }
    *runs = json!(output);
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selected_unicode_range_does_not_restyle_neighbors() {
        let mut runs = json!([["Aé猫Z", false, false]]);
        set_style("Aé猫Z", &mut runs, 1..3, Some(true), None);
        assert_eq!(
            runs,
            json!([
                ["A", false, false],
                ["é猫", true, false],
                ["Z", false, false]
            ])
        );
        set_style("Aé猫Z", &mut runs, 2..3, None, Some(true));
        assert_eq!(
            runs,
            json!([
                ["A", false, false],
                ["é", true, false],
                ["猫", true, true],
                ["Z", false, false]
            ])
        );
    }
    #[test]
    fn cancelled_or_unchanged_editor_needs_no_transaction() {
        let editor = TextEditor::new(
            1,
            0,
            json!({"text":"Hello","rich_runs":[["Hello",true,false]],"size":12}),
            1.0,
            0,
        );
        assert!(!editor.dirty());
    }
}

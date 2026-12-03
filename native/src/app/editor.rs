use super::*;
use std::ops::Range;

pub(super) struct TextEditor {
    pub doc: u64,
    pub page: usize,
    pub info: Value,
    pub text: String,
    pub runs: Value,
    pub zoom: f32,
    pub serial: u64,
    pub applying: bool,
    pub preview_pending: bool,
    pub preview_uri: Option<String>,
    pub error: Option<String>,
    font_override: Option<&'static str>,
    ctx: egui::Context,
    id: egui::Id,
    last_text: String,
    selection: Range<usize>,
    focus_next: bool,
    typing_style: Option<(bool, bool)>,
}
pub(super) enum EditOutcome {
    Keep,
    Commit,
    Preview,
    Cancel,
}
impl TextEditor {
    pub fn new(
        doc: u64,
        page: usize,
        info: Value,
        zoom: f32,
        serial: u64,
        ctx: egui::Context,
    ) -> Self {
        let text = info["text"].as_str().unwrap_or("").to_owned();
        Self {
            doc,
            page,
            ctx,
            runs: info["runs"].clone(),
            last_text: text.clone(),
            text,
            info,
            zoom,
            serial: serial << 32,
            applying: false,
            preview_pending: false,
            preview_uri: None,
            error: None,
            font_override: None,
            id: egui::Id::unique(("inline-text", doc, page, serial)),
            selection: 0..0,
            focus_next: true,
            typing_style: None,
        }
    }
    fn changed(&mut self) {
        self.serial += 1;
        self.clear_preview();
        self.preview_pending = false;
        self.error = None;
    }
    fn clear_preview(&mut self) {
        if let Some(uri) = self.preview_uri.take() {
            self.ctx.forget_image(&uri);
        }
    }
    pub fn set_preview(&mut self, path: String) {
        self.clear_preview();
        let mut uri = String::with_capacity(path.len() + 8);
        uri.push_str(
            if cfg!(windows) && (path.starts_with("\\\\") || path.starts_with("//")) {
                "file:"
            } else if path.starts_with('/') {
                "file://"
            } else {
                "file:///"
            },
        );
        for ch in path.chars() {
            uri.push(if ch == '\\' { '/' } else { ch });
        }
        self.preview_uri = Some(uri);
    }
    pub fn revision_changed(&mut self, revision: u64) {
        if self.info["revision"].as_u64() != Some(revision) {
            if !self.applying {
                self.serial += 1;
            }
            self.preview_pending = false;
            self.clear_preview();
            self.error = Some("The PDF changed after this draft was opened. Draft retained; cancel and reselect before applying.".into());
        }
    }
    fn synchronize(&mut self) {
        if self.last_text == self.text {
            return;
        }
        let source = if self.runs.as_array().is_some_and(|r| r.is_empty()) {
            &self.info["runs"]
        } else {
            &self.runs
        };
        let mut runs = restyle_text(&self.last_text, &self.text, source);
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
                        None,
                    );
                }
            }
        }
        self.runs = runs;
        self.last_text.clone_from(&self.text);
        self.changed();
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
                None,
            );
            self.typing_style = None;
            self.changed();
        }
        self.focus_next = true;
    }
    pub fn dirty(&self) -> bool {
        self.text != self.info["text"].as_str().unwrap_or("")
            || !equivalent_runs(&self.runs, &self.info["runs"])
            || self.font_override.is_some()
    }
    fn needs_font_override(&self) -> bool {
        self.font_override.is_none() && self.info["font_status"].as_str() == Some("unavailable")
    }
    pub fn args(&self) -> Value {
        let mut args = json!({"page":self.page,"rect":self.info["rect"],"new_text":self.text,
            "fontsize":self.info["size"],"font":self.info["font"],"color":self.info["color"],
            "bg":self.info["bg"],"runs":self.runs,"target":self.info["target"],
            "font_override":self.font_override});
        for key in [
            "bold",
            "italic",
            "baseline",
            "single",
            "font_name",
            "line_gap",
            "indent",
            "align",
            "write_rect",
        ] {
            if let Some(value) = self.info.get(key) {
                args[key] = value.clone();
            }
        }
        args
    }
    pub fn show(&mut self, ui: &mut egui::Ui, screen: egui::Rect) -> EditOutcome {
        let ctx = ui.ctx().clone();
        let editable = self.info["editable"].as_bool().unwrap_or(false);
        let mut outcome = EditOutcome::Keep;
        if !self.applying {
            if commands::consume_editor(&ctx, "text.cancel") {
                return EditOutcome::Cancel;
            }
            if commands::consume_editor(&ctx, "text.commit") && editable {
                outcome = EditOutcome::Commit;
            }
            if editable && commands::consume_editor(&ctx, "text.bold") {
                self.toggle(true);
            }
            if editable && commands::consume_editor(&ctx, "text.italic") {
                self.toggle(false);
            }
            if editable {
                commands::prepare_editor_newlines(&ctx);
            }
        }
        egui::Area::new(egui::Id::unique("text-editor"))
            .fixed_pos(screen.min)
            .order(egui::Order::Foreground)
            .show(&ctx, |ui| {
                egui::Frame::new()
                    .fill(ui.visuals().window_fill())
                    .stroke(egui::Stroke::new(1.0, theme::BLUE))
                    .inner_margin(8)
                    .show(ui, |ui| {
                        ui.set_width(screen.width().clamp(360.0, 640.0));
                        if !editable {
                            ui.strong("OCR layer · not original image text");
                            ui.label(self.info["font_message"].as_str().unwrap_or(
                                "This text layer cannot edit image pixels. Copy or scan its data; use Redact to remove image content."));
                            if ui.button("Close").clicked() { outcome = EditOutcome::Cancel; }
                            return;
                        }
                        ui.strong(format!("Edit {} · revision {}",
                            self.info["scope"].as_str().unwrap_or("line"),
                            self.info["revision"].as_u64().unwrap_or(0)));
                        ui.small("Enter: new line · Ctrl+Enter: apply · Esc: cancel");
                        ui.add_enabled_ui(!self.applying, |ui| {
                            let last_text = &self.last_text;
                            let runs = if self.runs.as_array().is_some_and(|r| r.is_empty()) { &self.info["runs"] } else { &self.runs };
                            let zoom = self.zoom;
                            let mut layouter = |ui: &egui::Ui, text: &dyn egui::TextBuffer, width: f32| {
                                let updated;
                                let styled = if text.as_str() == last_text { runs } else {
                                    updated = restyle_text(last_text, text.as_str(), runs);
                                    &updated
                                };
                                let mut job = egui::text::LayoutJob::default();
                                job.wrap.max_width = width;
                                for run in styled.as_array().into_iter().flatten() {
                                    let rgb = |index: usize| (run["color"][index].as_f64().unwrap_or(0.0).clamp(0.0,1.0)*255.0) as u8;
                                    let mut format = egui::TextFormat::simple(
                                        egui::FontId::new((run["size"].as_f64().unwrap_or(12.0) as f32*zoom).clamp(8.0,36.0),
                                            if run["bold"].as_bool().unwrap_or(false) {
                                                egui::FontFamily::Name("semibold".into())
                                            } else { egui::FontFamily::Proportional }),
                                        egui::Color32::from_rgb(rgb(0),rgb(1),rgb(2)));
                                    format.italics = run["italic"].as_bool().unwrap_or(false);
                                    job.append(run["text"].as_str().unwrap_or(""), 0.0, format);
                                }
                                ui.fonts_mut(|fonts| fonts.layout_job(job))
                            };
                            let output = egui::TextEdit::multiline(&mut self.text)
                                .id(self.id).desired_width(f32::INFINITY).desired_rows(4)
                                .return_key(commands::editor_shortcut("text.newline"))
                                .layouter(&mut layouter).show(ui);
                            if self.focus_next {
                                output.response.request_focus();
                                self.focus_next = false;
                            }
                            if let Some(range) = output.cursor_range {
                                let range = range.as_sorted_char_range();
                                let selection = range.start.0..range.end.0;
                                if selection != self.selection && !output.response.changed() { self.typing_style = None; }
                                self.selection = selection;
                            }
                            self.synchronize();
                            ui.horizontal(|ui| {
                                let style = self.typing_style.unwrap_or_else(|| style_at(&self.runs,self.selection.start));
                                if ui.selectable_label(style.0,"Bold").clicked() { self.toggle(true); }
                                if ui.selectable_label(style.1,"Italic").clicked() { self.toggle(false); }
                                let mut size = run_at(&self.runs,self.selection.start)
                                    .and_then(|r| r["size"].as_f64()).unwrap_or(12.0);
                                if ui.add(egui::DragValue::new(&mut size).range(4.0..=144.0).suffix(" pt")).changed() {
                                    let range = if self.selection.is_empty() { 0..self.text.chars().count() } else { self.selection.clone() };
                                    set_style(&self.text,&mut self.runs,range,None,None,Some(size));
                                    self.changed();
                                }
                            });
                            ui.small("Size changes selected text, or the whole field when nothing is selected.");
                            egui::CollapsingHeader::new("PDF font / run details").show(ui, |ui| {
                                ui.label(self.info["font_display"].as_str().unwrap_or("Original PDF fonts"));
                                egui::ScrollArea::vertical().max_height(120.0).show(ui, |ui| {
                                    for run in self.runs.as_array().into_iter().flatten() {
                                        let original = self.info["runs"].as_array().into_iter().flatten().find(|r|
                                            r["font_name"] == run["font_name"] && r["font_xref"] == run["font_xref"]);
                                        let status = original.and_then(|r| r["font_status"].as_str()).unwrap_or("checked on preview");
                                        ui.label(format!("{} · xref {} · {} pt · {} · {}{} · {}",
                                            run["font_name"].as_str().unwrap_or("Unknown"),run["font_xref"],run["size"],
                                            run["color"],if run["bold"].as_bool().unwrap_or(false) {"Bold "} else {""},
                                            if run["italic"].as_bool().unwrap_or(false) {"Italic"} else {""},status));
                                        if let Some(message) = original.and_then(|r| r["font_message"].as_str()).filter(|s| !s.is_empty()) { ui.small(message); }
                                    }
                                });
                            });
                            if let Some(message) = self.info["font_message"].as_str().filter(|s| !s.is_empty()) { ui.label(message); }
                            let old_override = self.font_override;
                            egui::ComboBox::from_id_salt(("font-override",self.id))
                                .selected_text(self.font_override.unwrap_or("Preserve original fonts"))
                                .show_ui(ui, |ui| {
                                    ui.selectable_value(&mut self.font_override,None,"Preserve original fonts");
                                    for (family,label) in [
                                        ("Helvetica","Explicit override: Helvetica"),
                                        ("Times","Explicit override: Times"),
                                        ("Courier","Explicit override: Courier"),
                                    ] {
                                        ui.selectable_value(&mut self.font_override,Some(family),label);
                                    }
                                });
                            if old_override != self.font_override { self.changed(); }
                            ui.small("Editor fonts are approximate. PDF preview uses actual PDF fonts and surrounding content.");
                            ui.horizontal(|ui| {
                                if ui.add_enabled(!self.preview_pending,egui::Button::new("Preview PDF")).clicked() { outcome = EditOutcome::Preview; }
                                if ui.add_enabled(!self.needs_font_override(),egui::Button::new("Apply text")).clicked() { outcome = EditOutcome::Commit; }
                                if ui.button("Cancel").clicked() { outcome = EditOutcome::Cancel; }
                            });
                        });
                        if self.applying { ui.label("Applying text… Draft retained until success."); }
                        if self.preview_pending { ui.label("Rendering isolated PDF preview…"); }
                        if let Some(error) = &self.error { ui.colored_label(ui.visuals().error_fg_color,error); }
                        if let Some(uri) = &self.preview_uri {
                            ui.label("PDF preview (not yet applied)");
                            egui::ScrollArea::both().max_height(260.0).show(ui, |ui| {
                                ui.add(egui::Image::from_uri(uri.as_str()).fit_to_original_size(1.0).max_width(600.0).maintain_aspect_ratio(true));
                            });
                        }
                    });
            });
        outcome
    }
}
impl Drop for TextEditor {
    fn drop(&mut self) {
        self.clear_preview();
    }
}
impl StudioApp {
    pub(super) fn guard_text_editor(&mut self) -> bool {
        if let Some(editor) = &mut self.edit_text {
            editor.synchronize();
            if editor.applying || editor.dirty() {
                self.status =
                    "Text draft retained. Apply (Ctrl+Enter) or Cancel (Esc) before leaving."
                        .into();
                editor.focus_next = true;
                return false;
            }
        }
        self.edit_text = None;
        true
    }
    pub(super) fn commit_text_editor(&mut self) {
        if self.backend.is_none() {
            self.status = "PDF engine unavailable; text draft retained.".into();
            return;
        }
        let Some(editor) = &mut self.edit_text else {
            return;
        };
        editor.synchronize();
        if editor.applying {
            return;
        }
        if editor.needs_font_override() {
            editor.error = Some("Original font is unavailable. Choose an explicit Helvetica, Times or Courier override, then preview.".into());
            return;
        }
        if !editor.dirty() {
            self.edit_text = None;
            return;
        }
        let Some(revision) = editor.info["revision"].as_u64() else {
            editor.error = Some(
                "The text target has no revision. Cancel and reselect the text before editing."
                    .into(),
            );
            return;
        };
        let (doc, serial, args) = (editor.doc, editor.serial, editor.args());
        editor.applying = true;
        editor.error = None;
        self.request(
            "execute",
            json!({"doc":doc,"operation":"replace_text","expected_revision":revision,"args":args}),
            Pending::TextApply { doc, serial },
        );
        self.status = "Applying text; draft retained until the PDF confirms success…".into();
    }
    pub(super) fn preview_text_editor(&mut self) {
        if self.backend.is_none() {
            self.status = "PDF engine unavailable; text draft retained.".into();
            return;
        }
        let Some(editor) = &mut self.edit_text else {
            return;
        };
        editor.synchronize();
        if editor.applying || editor.preview_pending {
            return;
        }
        let Some(revision) = editor.info["revision"].as_u64() else {
            editor.error = Some("The text target has no revision. Cancel and reselect it.".into());
            return;
        };
        let (doc, serial, args) = (editor.doc, editor.serial, editor.args());
        editor.preview_pending = true;
        editor.error = None;
        self.request(
            "preview_text",
            json!({"doc":doc,"expected_revision":revision,"args":args}),
            Pending::TextPreview { doc, serial },
        );
    }
    pub(super) fn switch_document(&mut self, active: Option<u64>) {
        if self.active != active && self.guard_text_editor() {
            if let Some(view) = self.current_mut() {
                view.selection = None;
            }
            self.active = active;
        }
    }
    pub(super) fn finish_editor_on_workspace_change(&mut self) {
        if let Some(editor) = &self.edit_text {
            let (doc, page, zoom) = (editor.doc, editor.page, editor.zoom);
            // Direct toolbar/scroll changes must not hide an unresolved draft.
            self.active = Some(doc);
            if let Some(view) = self.docs.iter_mut().find(|d| d.info.id == doc) {
                if view.page != page || view.grid || (view.zoom - zoom).abs() > 0.001 {
                    view.page = page;
                    view.zoom = zoom;
                    view.grid = false;
                    view.jump = true;
                    self.status = "Apply (Ctrl+Enter) or Cancel (Esc) the retained text draft before navigating.".into();
                }
            }
        }
        for view in &mut self.docs {
            if view
                .selection
                .as_ref()
                .is_some_and(|s| !s.valid(view.page, view.info.revision))
            {
                view.selection = None;
            }
        }
    }
}
fn equivalent_runs(a: &Value, b: &Value) -> bool {
    let (Some(a), Some(b)) = (a.as_array(), b.as_array()) else {
        return a == b;
    };
    a.len() == b.len()
        && a.iter()
            .zip(b)
            .all(|(a, b)| a["text"] == b["text"] && text::same_style(a, b))
}
fn run_at(runs: &Value, index: usize) -> Option<&Value> {
    let runs = runs.as_array()?;
    let mut offset = 0;
    for run in runs {
        offset += run["text"].as_str().unwrap_or("").chars().count();
        if index < offset {
            return Some(run);
        }
    }
    runs.last()
}
fn style_at(runs: &Value, index: usize) -> (bool, bool) {
    run_at(runs, index).map_or((false, false), |run| {
        (
            run["bold"].as_bool().unwrap_or(false),
            run["italic"].as_bool().unwrap_or(false),
        )
    })
}
fn range_style_enabled(runs: &Value, range: Range<usize>, bold: bool) -> bool {
    let mut offset = 0;
    for run in runs.as_array().into_iter().flatten() {
        let end = offset + run["text"].as_str().unwrap_or("").chars().count();
        if offset < range.end
            && end > range.start
            && !run[if bold { "bold" } else { "italic" }]
                .as_bool()
                .unwrap_or(false)
        {
            return false;
        }
        offset = end;
    }
    true
}
fn set_style(
    text: &str,
    runs: &mut Value,
    range: Range<usize>,
    bold: Option<bool>,
    italic: Option<bool>,
    size: Option<f64>,
) {
    let mut output = Vec::new();
    let mut offset = 0;
    for run in runs.as_array().into_iter().flatten() {
        let mut changed = run.clone();
        if let Some(bold) = bold {
            changed["bold"] = json!(bold);
        }
        if let Some(italic) = italic {
            changed["italic"] = json!(italic);
        }
        if let Some(size) = size {
            changed["size"] = json!(size);
        }
        for ch in run["text"].as_str().unwrap_or("").chars() {
            text::append_run(
                &mut output,
                if range.contains(&offset) {
                    &changed
                } else {
                    run
                },
                ch.encode_utf8(&mut [0; 4]),
            );
            offset += 1;
        }
    }
    debug_assert_eq!(offset, text.chars().count());
    *runs = json!(output);
}
#[cfg(test)]
mod tests {
    use super::*;
    fn info() -> Value {
        json!({"text":"Aé猫Z","revision":7,"editable":true,"font_status":"available","size":9,
            "runs":[{"text":"Aé","font_name":"Embedded","font_xref":11,"size":9,"color":[0.1,0.2,0.3],"bold":false,"italic":false},
                {"text":"猫Z","font_name":"Other","font_xref":12,"size":13,"color":[0.4,0.5,0.6],"bold":false,"italic":false}],
            "target":{"char_ids":[1,2,3,4],"fingerprint":"pinned"}})
    }
    #[test]
    fn selected_unicode_style_preserves_font_size_color_and_neighbors() {
        let info = info();
        let mut runs = info["runs"].clone();
        set_style("Aé猫Z", &mut runs, 1..3, Some(true), None, None);
        assert_eq!(runs.as_array().unwrap().len(), 4);
        assert_eq!(runs[0]["text"], "A");
        assert_eq!(runs[3]["text"], "Z");
        assert_eq!(runs[1]["font_xref"], 11);
        assert_eq!(runs[2]["font_xref"], 12);
        assert_eq!(runs[1]["size"], 9);
        assert_eq!(runs[2]["color"], json!([0.4, 0.5, 0.6]));
        assert_eq!(runs[0]["bold"], false);
        assert_eq!(runs[1]["bold"], true);
        assert_eq!(runs[2]["bold"], true);
        assert_eq!(runs[3]["bold"], false);
    }
    #[test]
    fn draft_newline_and_font_override_produce_revision_pinned_exact_target_args() {
        let mut editor = TextEditor::new(1, 0, info(), 1.0, 1, egui::Context::default());
        assert!(!editor.dirty());
        editor.text = "Aé\n猫Z".into();
        editor.synchronize();
        assert!(editor.dirty());
        assert_eq!(editor.args()["new_text"], "Aé\n猫Z");
        assert_eq!(editor.args()["target"], info()["target"]);
        assert_eq!(editor.runs[1]["font_name"], "Other");
        editor.info["font_status"] = json!("unavailable");
        assert!(editor.needs_font_override());
        editor.font_override = Some("Courier".into());
        assert!(!editor.needs_font_override());
        assert_eq!(editor.args()["font_override"], "Courier");
        editor.set_preview("C:\\previews\\isolated-preview.png".into());
        let serial = editor.serial;
        editor.text.push('!');
        editor.synchronize();
        assert!(editor.serial > serial);
        assert!(editor.preview_uri.is_none());
    }
    #[test]
    fn actual_multiline_widget_enter_inserts_newline_ctrl_enter_applies_escape_cancels() {
        fn key(modifiers: egui::Modifiers, key: egui::Key) -> egui::Event {
            egui::Event::Key {
                key,
                physical_key: None,
                pressed: true,
                repeat: false,
                modifiers,
            }
        }
        fn frame(
            ctx: &egui::Context,
            editor: &mut TextEditor,
            events: Vec<egui::Event>,
        ) -> EditOutcome {
            let screen =
                egui::Rect::from_min_size(egui::pos2(20.0, 20.0), egui::vec2(500.0, 200.0));
            let mut outcome = EditOutcome::Keep;
            let mut output = ctx.run_ui(
                egui::RawInput {
                    events,
                    screen_rect: Some(egui::Rect::from_min_size(
                        egui::Pos2::ZERO,
                        egui::vec2(1000.0, 900.0),
                    )),
                    ..Default::default()
                },
                |ui| {
                    outcome = editor.show(ui, screen);
                },
            );
            output.textures_delta.clear();
            outcome
        }
        let ctx = egui::Context::default();
        let mut editor = TextEditor::new(1, 0, info(), 1.0, 1, ctx.clone());
        frame(&ctx, &mut editor, vec![]);
        frame(&ctx, &mut editor, vec![]);
        assert!(matches!(
            frame(
                &ctx,
                &mut editor,
                vec![key(egui::Modifiers::NONE, egui::Key::Enter)]
            ),
            EditOutcome::Keep
        ));
        assert_eq!(editor.text.matches('\n').count(), 1);
        assert_eq!(editor.text.replace('\n', ""), "Aé猫Z");
        let text = editor.text.clone();
        let command = egui::Modifiers::COMMAND
            | if cfg!(target_os = "macos") {
                egui::Modifiers::MAC_CMD
            } else {
                egui::Modifiers::CTRL
            };
        assert!(matches!(
            frame(
                &ctx,
                &mut editor,
                vec![key(command | egui::Modifiers::SHIFT, egui::Key::Enter)]
            ),
            EditOutcome::Keep
        ));
        assert_eq!(editor.text, text);
        assert!(matches!(
            frame(&ctx, &mut editor, vec![key(command, egui::Key::Enter)]),
            EditOutcome::Commit
        ));
        assert_eq!(editor.text, text);
        assert!(matches!(
            frame(
                &ctx,
                &mut editor,
                vec![key(egui::Modifiers::NONE, egui::Key::Escape)]
            ),
            EditOutcome::Cancel
        ));
        editor.info["editable"] = json!(false);
        editor.info["font_status"] = json!("ocr_layer");
        editor.font_override = Some("Helvetica");
        assert!(matches!(
            frame(&ctx, &mut editor, vec![key(command, egui::Key::Enter)]),
            EditOutcome::Keep
        ));
        assert_eq!(editor.text, text);
        assert!(matches!(
            frame(
                &ctx,
                &mut editor,
                vec![key(egui::Modifiers::NONE, egui::Key::Escape)]
            ),
            EditOutcome::Cancel
        ));
    }
    #[test]
    fn replacing_all_text_after_emptying_keeps_original_font_metadata() {
        let mut editor = TextEditor::new(1, 0, info(), 1.0, 1, egui::Context::default());
        editor.text.clear();
        editor.synchronize();
        assert_eq!(editor.runs, json!([]));
        editor.text = "replacement".into();
        editor.synchronize();
        assert_eq!(editor.runs[0]["font_name"], "Embedded");
        assert_eq!(editor.runs[0]["font_xref"], 11);
        assert_eq!(editor.runs[0]["color"], json!([0.1, 0.2, 0.3]));
    }
}

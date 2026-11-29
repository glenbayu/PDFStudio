use super::*;
use egui::{Color32, RichText};

impl StudioApp {
    pub(super) fn dialogs(&mut self, ctx: &egui::Context) {
        if let Some(mut dialog) = self.dialog.take() {
            let mut open = true;
            let mut submit = false;
            let mut cancel = false;
            egui::Window::new(&dialog.spec.label)
                .id(egui::Id::unique("operation-dialog"))
                .open(&mut open)
                .collapsible(false)
                .default_width(480.0)
                .anchor(egui::Align2::CENTER_CENTER, egui::Vec2::ZERO)
                .show(ctx, |ui| {
                    theme::form_style(ui);
                    egui::ScrollArea::vertical()
                        .max_height(580.0)
                        .show(ui, |ui| {
                            for field in &dialog.spec.fields {
                                let placed_geometry = dialog.spec.kind == "tool"
                                    && matches!(
                                        field.key.as_str(),
                                        "point" | "rect" | "p1" | "p2" | "points" | "target"
                                    )
                                    && !dialog.args[&field.key].is_null();
                                if field.key == "page" || placed_geometry {
                                    continue;
                                }
                                ui.push_id(&field.key, |ui| {
                                    ui.label(format!(
                                        "{}{}",
                                        field.label,
                                        if field.required { " *" } else { "" }
                                    ));
                                    let value = &mut dialog.args[&field.key];
                                    field_editor(ui, field, value, &dialog.spec.id, &self.local_tx);
                                    ui.add_space(4.0);
                                });
                            }
                        });
                    if !dialog.error.is_empty() {
                        ui.colored_label(Color32::RED, &dialog.error);
                    }
                    ui.separator();
                    ui.horizontal(|ui| {
                        if ui.button(RichText::new("Apply").strong()).clicked() {
                            submit = true;
                        }
                        if ui.button("Cancel").clicked() {
                            cancel = true;
                        }
                    });
                });
            if submit {
                let missing = dialog.spec.fields.iter().find(|f| {
                    f.required
                        && f.key != "page"
                        && (dialog.args[&f.key].is_null()
                            || dialog.args[&f.key]
                                .as_str()
                                .is_some_and(|s| s.trim().is_empty()))
                });
                if let Some(field) = missing {
                    dialog.error = format!("{} is required", field.label);
                    self.dialog = Some(dialog);
                } else {
                    self.submit_dialog(dialog);
                }
            } else if open && !cancel {
                self.dialog = Some(dialog);
            }
        }
        if let Some(mut password) = self.password.take() {
            let mut open = true;
            let mut retry = false;
            egui::Window::new("Open protected PDF")
                .collapsible(false)
                .open(&mut open)
                .anchor(egui::Align2::CENTER_CENTER, egui::Vec2::ZERO)
                .show(ctx, |ui| {
                    theme::form_style(ui);
                    ui.label(&password.path);
                    ui.label(&password.error);
                    let response = ui.add(
                        egui::TextEdit::singleline(&mut password.password)
                            .password(true)
                            .hint_text("Password"),
                    );
                    if response.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)) {
                        retry = true;
                    }
                    if ui.button("Unlock").clicked() {
                        retry = true;
                    }
                });
            if retry {
                if let Some(doc) = password.reload_doc {
                    self.execute(
                        "reload",
                        json!({"discard":password.discard,"password":password.password}),
                        Some(doc),
                        false,
                    );
                } else if password.recovery {
                    self.execute(
                        "recover",
                        json!({"snapshot":password.path,"password":password.password}),
                        None,
                        false,
                    );
                } else {
                    self.request(
                        "open",
                        json!({"path":password.path,"password":password.password}),
                        Pending::Open(password.path.clone()),
                    );
                }
            } else if open {
                self.password = Some(password);
            }
        }
        if let Some(confirmation) = self.confirmation.take() {
            let mut choice = 0;
            egui::Window::new("PDF Studio").id(egui::Id::unique("confirmation")).collapsible(false).resizable(false).anchor(egui::Align2::CENTER_CENTER,egui::Vec2::ZERO).show(ctx, |ui| {
                match &confirmation {
                    Confirmation::Close(id) => {
                        let title=self.docs.iter().find(|d| d.info.id==*id).map_or("Document",|d| d.info.title.as_str());
                        ui.label(format!("Save changes to {title} before closing?"));
                        ui.horizontal(|ui| { if ui.button("Save").clicked() { choice=1; } if ui.button("Discard").clicked() { choice=2; } if ui.button("Cancel").clicked() { choice=3; } });
                    }
                    Confirmation::Exit => {
                        ui.label("There are unsaved documents. Save changes before exiting?");
                        for view in self.docs.iter().filter(|d|self.document_unsaved(d.info.id)) { ui.label(format!("• {}",view.info.title)); }
                        ui.horizontal(|ui| { if ui.button("Save all and exit").clicked() { choice=1; } if ui.button("Discard and exit").clicked() { choice=2; } if ui.button("Cancel").clicked() { choice=3; } });
                    }
                    Confirmation::Reload(id) => {
                        let title=self.docs.iter().find(|d|d.info.id==*id).map_or("Document",|d|d.info.title.as_str());
                        ui.label(format!("Reload {title} from disk and discard its unsaved changes?"));
                        ui.horizontal(|ui|{if ui.button("Reload and discard edits").clicked(){choice=1;}if ui.button("Cancel").clicked(){choice=3;}});
                    }
                    Confirmation::Execute(dialog) => {
                        ui.label(format!("{}?",dialog.spec.label)); ui.label("This changes the document. You can undo this operation until you close it.");
                        ui.horizontal(|ui| { if ui.button("Continue").clicked() { choice=1; } if ui.button("Cancel").clicked() { choice=3; } });
                    }
                    Confirmation::Link(url) => {
                        ui.label("Open this external link in your browser?"); ui.label(url);
                        ui.horizontal(|ui| { if ui.button("Open link").clicked() { choice=1; } if ui.button("Cancel").clicked() { choice=3; } });
                    }
                    Confirmation::Recovery(entries) => {
                        ui.heading("Recover unsaved documents"); ui.label("PDF Studio found recovery snapshots from a previous session.");
                        for entry in entries { ui.label(entry.get("title").or_else(||entry.get("original_path")).and_then(Value::as_str).unwrap_or("Unsaved PDF")); }
                        ui.horizontal(|ui| { if ui.button("Restore documents").clicked() { choice=1; } if ui.button("Keep for later").clicked() { choice=3; } });
                    }
                }
            });
            if choice == 0 {
                self.confirmation = Some(confirmation);
            } else {
                match confirmation {
                    Confirmation::Close(id) => {
                        if choice == 1 {
                            self.save_document(id, true);
                        } else if choice == 2 {
                            self.close_document(id, true);
                        }
                    }
                    Confirmation::Reload(doc) => {
                        if choice == 1 {
                            self.execute(
                                "reload",
                                json!({"discard":true,"password":null}),
                                Some(doc),
                                false,
                            );
                        }
                    }
                    Confirmation::Exit => {
                        if choice == 1 {
                            self.closing = true;
                            let ids: Vec<u64> = self
                                .docs
                                .iter()
                                .filter(|d| self.document_unsaved(d.info.id))
                                .map(|d| d.info.id)
                                .collect();
                            for id in ids {
                                self.save_document(id, false);
                                if !self.closing {
                                    break;
                                }
                            }
                        } else if choice == 2 {
                            let ids: Vec<u64> = self
                                .docs
                                .iter()
                                .filter(|d| self.document_unsaved(d.info.id))
                                .map(|d| d.info.id)
                                .collect();
                            for id in ids {
                                self.close_document(id, true);
                            }
                            self.closing = true;
                        }
                    }
                    Confirmation::Execute(dialog) => {
                        if choice == 1 {
                            self.execute(&dialog.spec.id, dialog.args, dialog.doc, false);
                        }
                    }
                    Confirmation::Link(url) => {
                        if choice == 1 && allowed_external_uri(&url) {
                            ctx.open_url(egui::OpenUrl::new_tab(url));
                        }
                    }
                    Confirmation::Recovery(entries) => {
                        if choice == 1 {
                            for entry in entries {
                                if let Some(snapshot) =
                                    entry.get("snapshot").and_then(Value::as_str)
                                {
                                    self.recovery_queue.push_back(snapshot.into());
                                }
                            }
                        }
                    }
                }
            }
        }
        if self.preferences_open {
            self.preferences_dialog(ctx);
        }
        if self.palette_open {
            self.command_palette(ctx);
        }
        if self.signature_pad.is_some() {
            self.signature_dialog(ctx);
        }
        if self.shortcut_help_open {
            self.shortcut_help(ctx);
        }
        if let Some(error) = self.error.take() {
            let mut keep = true;
            egui::Window::new("PDF Studio — Error")
                .collapsible(false)
                .resizable(true)
                .show(ctx, |ui| {
                    ui.colored_label(Color32::from_rgb(210, 60, 50), &error);
                    if ui.button("Dismiss").clicked() {
                        keep = false;
                    }
                });
            if keep {
                self.error = Some(error);
            }
        }
        if let Some((title, value)) = self.result.take() {
            let mut open = true;
            egui::Window::new(format!("Result — {title}"))
                .open(&mut open)
                .default_width(500.0)
                .show(ctx, |ui| {
                    egui::ScrollArea::both().max_height(500.0).show(ui, |ui| {
                        display_value(ui, &value);
                    });
                    if ui.button("Copy result").clicked() {
                        ctx.copy_text(serde_json::to_string_pretty(&value).unwrap_or_default());
                    }
                });
            if open {
                self.result = Some((title, value));
            }
        }
    }
    fn command_palette(&mut self, ctx: &egui::Context) {
        if ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, egui::Key::Escape)) {
            self.palette_open = false;
            return;
        }
        let up = ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, egui::Key::ArrowUp));
        let down = ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, egui::Key::ArrowDown));
        let enter = ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, egui::Key::Enter));
        let mut index = self.palette_index;
        let mut open = true;
        let mut chosen = None;
        let mut unavailable = None;
        egui::Window::new("Find tools and commands")
            .open(&mut open)
            .collapsible(false)
            .anchor(egui::Align2::CENTER_TOP, egui::vec2(0.0, 120.0))
            .default_width(580.0)
            .show(ctx, |ui| {
                let response = ui.add(
                    egui::TextEdit::singleline(&mut self.palette_query)
                        .hint_text("Search commands…")
                        .desired_width(f32::INFINITY),
                );
                response.request_focus();
                if response.changed() {
                    index = 0;
                }
                let query = self.palette_query.to_lowercase();
                let matches = |s: &commands::CommandInfo<'_>| {
                    query.is_empty()
                        || s.label.to_lowercase().contains(&query)
                        || s.id.contains(&query)
                        || s.group.to_lowercase().contains(&query)
                };
                let count = self.command_entries().filter(matches).count();
                index = commands::palette_step(index, count, up, down);
                egui::ScrollArea::vertical()
                    .max_height(460.0)
                    .show(ui, |ui| {
                        for (at, command) in self.command_entries().filter(matches).enumerate() {
                            let reason = self.disabled_reason(command.id, command.needs_document);
                            let text = format!(
                                "{}    {}    · {}{}",
                                command.label,
                                command.shortcut,
                                command.group,
                                reason.map_or(String::new(), |r| format!(" — {r}"))
                            );
                            let response = ui.add_enabled(
                                reason.is_none(),
                                egui::Button::new(text)
                                    .selected(index == at)
                                    .frame(index == at)
                                    .min_size(egui::vec2(ui.available_width(), 38.0)),
                            );
                            if (up || down) && index == at {
                                response.scroll_to_me(Some(egui::Align::Center));
                            }
                            if response.clicked() || (enter && index == at) {
                                if let Some(reason) = reason {
                                    unavailable = Some(reason);
                                } else {
                                    chosen = Some(command.id.to_owned());
                                }
                            }
                        }
                        if count == 0 {
                            ui.label("No matching commands.");
                        }
                    });
            });
        self.palette_index = index;
        self.palette_open = open;
        if let Some(reason) = unavailable {
            self.status = reason.into();
        }
        if let Some(id) = chosen {
            self.palette_open = false;
            self.launch(&id);
        }
    }
}
fn field_editor(
    ui: &mut egui::Ui,
    field: &FieldSpec,
    value: &mut Value,
    operation: &str,
    tx: &Sender<LocalEvent>,
) {
    if !field.required && field.default.is_null() {
        let mut enabled = !value.is_null();
        if ui.checkbox(&mut enabled, "Set value").changed() {
            *value = if enabled {
                match field.kind.as_str() {
                    "integer" | "number" => json!(0),
                    "boolean" => json!(false),
                    "json" => json!([]),
                    "rect" => json!([0, 0, 0, 0]),
                    "point" => json!([0, 0]),
                    "color" => json!([0, 0, 0]),
                    _ => json!(""),
                }
            } else {
                Value::Null
            };
        }
        if !enabled {
            return;
        }
    }
    match field.kind.as_str() {
        "boolean" => {
            let mut b = value.as_bool().unwrap_or(false);
            if ui.checkbox(&mut b, "").changed() {
                *value = json!(b);
            }
        }
        "integer" => {
            let mut n = value.as_i64().unwrap_or(0);
            if ui.add(egui::DragValue::new(&mut n).speed(1)).changed() {
                *value = json!(n);
            }
        }
        "number" => {
            let mut n = value.as_f64().unwrap_or(0.0);
            if ui.add(egui::DragValue::new(&mut n).speed(0.25)).changed() {
                *value = json!(n);
            }
        }
        "choice" => {
            let mut text = value.as_str().unwrap_or("").to_owned();
            egui::ComboBox::from_id_salt(&field.key)
                .selected_text(&text)
                .show_ui(ui, |ui| {
                    for choice in &field.choices {
                        ui.selectable_value(&mut text, choice.clone(), choice);
                    }
                });
            *value = json!(text);
        }
        "color" => {
            let mut rgb = [0.0f32; 3];
            for (i, c) in rgb.iter_mut().enumerate() {
                *c = value.get(i).and_then(Value::as_f64).unwrap_or(0.0) as f32;
            }
            if ui.color_edit_button_rgb(&mut rgb).changed() {
                *value = json!(rgb);
            }
        }
        "point" | "rect" => {
            let count = if field.kind == "point" { 2 } else { 4 };
            if !value.is_array() {
                *value = json!(vec![0.0; count]);
            }
            ui.horizontal(|ui| {
                for i in 0..count {
                    let mut n = value[i].as_f64().unwrap_or(0.0);
                    ui.label(["x₀", "y₀", "x₁", "y₁"][i]);
                    if ui.add(egui::DragValue::new(&mut n).speed(0.5)).changed() {
                        value[i] = json!(n);
                    }
                }
            });
        }
        "file" | "save_file" | "directory" => {
            let mut text = value.as_str().unwrap_or("").to_owned();
            ui.horizontal(|ui| {
                if ui
                    .add(
                        egui::TextEdit::singleline(&mut text)
                            .desired_width((ui.available_width() - 90.0).max(100.0)),
                    )
                    .changed()
                {
                    *value = json!(text);
                }
                if ui.button("Browse…").clicked() {
                    let tx = tx.clone();
                    let ctx = ui.ctx().clone();
                    let operation = operation.to_owned();
                    let key = field.key.clone();
                    let kind = field.kind.clone();
                    std::thread::spawn(move || {
                        let picker = rfd::FileDialog::new();
                        let path = match kind.as_str() {
                            "save_file" => picker.save_file(),
                            "directory" => picker.pick_folder(),
                            _ => picker.pick_file(),
                        };
                        if let Some(path) = path {
                            let _ = tx.send(LocalEvent::Picked {
                                operation,
                                key,
                                path: path.to_string_lossy().into_owned(),
                            });
                            ctx.request_repaint();
                        }
                    });
                }
            });
        }
        "json" => structured_editor(ui, value, 0),
        "pages" => {
            let mut text = if let Some(s) = value.as_str() {
                s.into()
            } else {
                value
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .filter_map(Value::as_u64)
                            .map(|p| (p + 1).to_string())
                            .collect::<Vec<_>>()
                            .join(",")
                    })
                    .unwrap_or_default()
            };
            if ui
                .add(
                    egui::TextEdit::singleline(&mut text)
                        .hint_text("1,3-5 or all")
                        .desired_width(f32::INFINITY),
                )
                .changed()
            {
                *value = json!(text);
            }
        }
        "multiline" if matches!(field.key.as_str(), "image_paths" | "files") => {
            let images = field.key == "image_paths";
            let mut text = value.as_str().unwrap_or("").to_owned();
            if ui
                .add(
                    egui::TextEdit::multiline(&mut text)
                        .desired_rows(4)
                        .hint_text(if images {
                            "One image path per line"
                        } else {
                            "One PDF path per line, in merge order"
                        })
                        .desired_width(f32::INFINITY),
                )
                .changed()
            {
                *value = json!(text);
            }
            if ui
                .button(if images {
                    "Choose images…"
                } else {
                    "Choose PDFs…"
                })
                .clicked()
            {
                let tx = tx.clone();
                let ctx = ui.ctx().clone();
                let operation = operation.to_owned();
                let key = field.key.clone();
                std::thread::spawn(move || {
                    let dialog = rfd::FileDialog::new();
                    let dialog = if images {
                        dialog.add_filter("Images", &["png", "jpg", "jpeg", "bmp", "tif", "tiff"])
                    } else {
                        dialog.add_filter("PDF", &["pdf"])
                    };
                    if let Some(paths) = dialog.pick_files() {
                        let mut path = String::new();
                        for selected in paths {
                            if !path.is_empty() {
                                path.push('\n');
                            }
                            path.push_str(&selected.to_string_lossy());
                        }
                        let _ = tx.send(LocalEvent::Picked {
                            operation,
                            key,
                            path,
                        });
                        ctx.request_repaint();
                    }
                });
            }
        }
        _ => {
            let mut text = value.as_str().unwrap_or("").to_owned();
            let edit = if field.kind == "multiline" {
                egui::TextEdit::multiline(&mut text).desired_rows(4)
            } else {
                egui::TextEdit::singleline(&mut text).password(field.kind == "password")
            };
            if ui.add(edit.desired_width(f32::INFINITY)).changed() {
                *value = json!(text);
            }
        }
    }
}
fn structured_editor(ui: &mut egui::Ui, value: &mut Value, depth: usize) {
    if depth > 12 {
        ui.label("Nested data");
        return;
    }
    let current = match value {
        Value::Null => "None",
        Value::Bool(_) => "Boolean",
        Value::Number(_) => "Number",
        Value::String(_) => "Text",
        Value::Array(_) => "List",
        Value::Object(_) => "Record",
    };
    let mut selected = current;
    egui::ComboBox::from_id_salt("value-type")
        .selected_text(current)
        .show_ui(ui, |ui| {
            for kind in ["None", "Boolean", "Number", "Text", "List", "Record"] {
                ui.selectable_value(&mut selected, kind, kind);
            }
        });
    if selected != current {
        *value = match selected {
            "Boolean" => json!(false),
            "Number" => json!(0),
            "Text" => json!(""),
            "List" => json!([]),
            "Record" => json!({}),
            _ => Value::Null,
        };
    }
    match value {
        Value::Array(items) => {
            let mut remove = None;
            for (i, item) in items.iter_mut().enumerate() {
                ui.push_id(i, |ui| {
                    ui.horizontal(|ui| {
                        ui.label(format!("{}", i + 1));
                        if ui.small_button("Remove").clicked() {
                            remove = Some(i);
                        }
                    });
                    ui.indent(i, |ui| structured_editor(ui, item, depth + 1));
                });
            }
            if let Some(i) = remove {
                items.remove(i);
            }
            if ui.small_button("Add item").clicked() {
                items.push(items.last().cloned().unwrap_or_else(|| json!({})));
            }
        }
        Value::Object(map) => {
            for (key, item) in map.iter_mut() {
                ui.push_id(key, |ui| {
                    ui.label(key);
                    structured_editor(ui, item, depth + 1);
                });
            }
            let key_id = ui.scope_id().with("new-property");
            let mut key = ui
                .ctx()
                .data_mut(|d| d.get_temp::<String>(key_id).unwrap_or_default());
            ui.horizontal(|ui| {
                ui.add(egui::TextEdit::singleline(&mut key).hint_text("New field name"));
                if ui.small_button("Add field").clicked() && !key.trim().is_empty() {
                    map.insert(key.trim().to_owned(), json!(""));
                    key.clear();
                }
            });
            ui.ctx().data_mut(|d| d.insert_temp(key_id, key));
        }
        Value::Bool(b) => {
            ui.checkbox(b, "");
        }
        Value::Number(n) => {
            let mut number = n.as_f64().unwrap_or(0.0);
            if ui.add(egui::DragValue::new(&mut number)).changed() {
                *value = json!(number);
            }
        }
        Value::String(s) => {
            ui.add(egui::TextEdit::singleline(s).desired_width(f32::INFINITY));
        }
        Value::Null => {
            ui.horizontal(|ui| {
                ui.label("No value");
                for (label, replacement) in [
                    ("Text", json!("")),
                    ("Number", json!(0)),
                    ("List", json!([])),
                    ("Record", json!({})),
                ] {
                    if ui.small_button(label).clicked() {
                        *value = replacement;
                    }
                }
            });
        }
    }
}
fn display_value(ui: &mut egui::Ui, value: &Value) {
    match value {
        Value::Array(items) => {
            for (i, item) in items.iter().enumerate() {
                ui.push_id(i, |ui| {
                    egui::CollapsingHeader::new(format!("Item {}", i + 1))
                        .default_open(items.len() < 10)
                        .show(ui, |ui| display_value(ui, item));
                });
            }
        }
        Value::Object(map) => {
            for (key, value) in map {
                ui.horizontal_wrapped(|ui| {
                    ui.strong(key);
                    if !value.is_array() && !value.is_object() {
                        ui.label(
                            value
                                .as_str()
                                .map(str::to_owned)
                                .unwrap_or_else(|| value.to_string()),
                        );
                    }
                });
                if value.is_array() || value.is_object() {
                    ui.indent(key, |ui| display_value(ui, value));
                }
            }
        }
        _ => {
            ui.label(
                value
                    .as_str()
                    .map(str::to_owned)
                    .unwrap_or_else(|| value.to_string()),
            );
        }
    }
}

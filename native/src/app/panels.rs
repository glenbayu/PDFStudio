use super::*;
use egui::RichText;

impl StudioApp {
    pub(super) fn side_panels(&mut self, ui: &mut egui::Ui) {
        let rail = egui::Panel::right("inspector-rail")
            .exact_size(44.0)
            .resizable(false)
            .frame(
                egui::Frame::new()
                    .fill(ui.visuals().panel_fill)
                    .inner_margin(2),
            );
        rail.show(ui, |ui| {
            for (name, icon) in [
                ("Comments", "sticky-note"),
                ("Bookmarks", "book-open"),
                ("Pages", "files"),
                ("Forms", "list-checks"),
                ("Layers", "columns-2"),
                ("Attachments", "paperclip"),
                ("Signatures", "signature"),
                ("Search", "file-search"),
                ("Transfer", "scan-text"),
                ("Properties", "file-text"),
            ] {
                if theme::icon_button(ui, icon, name, self.inspector.as_deref() == Some(name))
                    .clicked()
                {
                    self.inspector = if self.inspector.as_deref() == Some(name) {
                        None
                    } else {
                        Some(name.into())
                    };
                    if name == "Search" && self.inspector.is_some() {
                        self.search_focus = true;
                    }
                }
            }
            ui.separator();
            if ui.button("↑").on_hover_text("Previous page").clicked() {
                if let Some(d) = self.current() {
                    self.navigate(d.page.saturating_sub(1));
                }
            }
            if ui.button("↓").on_hover_text("Next page").clicked() {
                if let Some(d) = self.current() {
                    self.navigate(d.page + 1);
                }
            }
        });
        if let Some(name) = self.inspector.clone() {
            let response = egui::Panel::right("inspector")
                .default_size(self.prefs.inspector_width)
                .size_range(230.0..=600.0)
                .resizable(true)
                .show(ui, |ui| {
                    theme::form_style(ui);
                    ui.horizontal(|ui| {
                        ui.heading(&name);
                        if ui.small_button("×").clicked() {
                            self.inspector = None;
                        }
                    });
                    ui.separator();
                    if name == "Transfer" {
                        self.transfer_panel(ui);
                    } else if self.active.is_none() {
                        ui.label("Open a PDF to inspect its document content.");
                    } else {
                        egui::ScrollArea::vertical()
                            .id_salt("inspector-scroll")
                            .show(ui, |ui| match name.as_str() {
                                "Pages" => self.pages_panel(ui),
                                "Comments" => self.comments_panel(ui),
                                "Bookmarks" => self.bookmarks_panel(ui),
                                "Forms" => self.forms_panel(ui),
                                "Layers" => self.layers_panel(ui),
                                "Attachments" => self.attachments_panel(ui),
                                "Search" => self.search_panel(ui),
                                "Signatures" => self.signatures_panel(ui),
                                _ => self.properties_panel(ui),
                            });
                    }
                });
            self.prefs.inspector_width = response.response.rect.width();
        }
        if self.prefs.tools_open {
            let panel = if self.prefs.tools_right {
                egui::Panel::right("tools-panel")
            } else {
                egui::Panel::left("tools-panel")
            };
            let response = panel
                .default_size(self.prefs.panel_width)
                .size_range(220.0..=460.0)
                .resizable(true)
                .frame(
                    egui::Frame::new()
                        .fill(ui.visuals().panel_fill)
                        .inner_margin(16),
                )
                .show(ui, |ui| {
                    ui.spacing_mut().button_padding.y = 4.0;
                    ui.spacing_mut().item_spacing.y = 4.0;
                    ui.horizontal(|ui| {
                        ui.label(RichText::new(&self.mode).size(18.0).strong());
                        if ui.small_button("×").clicked() {
                            self.prefs.tools_open = false;
                        }
                    });
                    ui.add_space(10.0);
                    ui.add(
                        egui::TextEdit::singleline(&mut self.tools_query)
                            .hint_text("Find a tool")
                            .desired_width(f32::INFINITY),
                    );
                    ui.add_space(8.0);
                    let mut chosen = None;
                    egui::ScrollArea::vertical()
                        .id_salt("tools-scroll")
                        .show(ui, |ui| {
                            if self.mode == "All tools" && self.tools_query.trim().is_empty() {
                                chosen = self.primary_tools(ui).map(str::to_owned);
                                ui.add_space(6.0);
                                egui::CollapsingHeader::new("View more").show(ui, |ui| {
                                    if let Some(id) = self.catalog_tools(ui) {
                                        chosen = Some(id);
                                    }
                                });
                            } else {
                                chosen = self.catalog_tools(ui);
                            }
                        });
                    if let Some(command) = chosen {
                        self.launch(&command);
                    }
                });
            self.prefs.panel_width = response.response.rect.width();
        }
    }
    pub(super) fn activate_mode(&mut self, mode: &str) {
        if !self.guard_text_editor() {
            return;
        }
        self.mode = mode.into();
        self.prefs.tools_open = true;
        self.tools_query.clear();
        if mode == "Edit" {
            self.tool = Tool::EditText;
        }
    }

    fn primary_tools(&self, ui: &mut egui::Ui) -> Option<&'static str> {
        let mut chosen = None;
        for (id, icon, label, color, needs_document) in [
            (
                "ui.export_pdf",
                "file-output",
                "Export a PDF",
                "purple",
                true,
            ),
            ("ui.fill_sign", "signature", "Fill & Sign", "purple", true),
            ("ui.edit_pdf", "file-pen-line", "Edit a PDF", "green", true),
            ("ui.new", "file-plus-2", "Create a PDF", "red", false),
            ("combine", "files", "Combine files", "blue", false),
            ("ui.organize", "copy-plus", "Organize pages", "green", true),
            ("add_note", "sticky-note", "Add comments", "amber", true),
            ("ocr_pages", "file-scan", "Scan & OCR", "teal", true),
            ("protect", "file-lock-2", "Protect a PDF", "blue", true),
            ("redact", "squares-subtract", "Redact a PDF", "red", true),
            ("compress_to", "file-down", "Compress a PDF", "red", true),
            (
                "add_form_field",
                "list-checks",
                "Prepare a form",
                "purple",
                true,
            ),
            ("add_stamp_text", "stamp", "Add a stamp", "purple", true),
            (
                "digital_sign",
                "badge-check",
                "Use a certificate",
                "teal",
                true,
            ),
            (
                "ui.transfer",
                "scan-text",
                "Scan & paste data",
                "teal",
                false,
            ),
        ] {
            let reason = self.disabled_reason(id, needs_document);
            let response = ui
                .add_enabled_ui(reason.is_none(), |ui| {
                    theme::tool_row(ui, icon, label, color, false)
                })
                .inner;
            if let Some(reason) = reason {
                response.on_disabled_hover_text(reason);
            } else if response.clicked() {
                chosen = Some(id);
            }
        }
        chosen
    }

    fn catalog_tools(&self, ui: &mut egui::Ui) -> Option<String> {
        let query = self.tools_query.trim();
        let matches = |spec: &&OperationSpec| {
            query.is_empty()
                || [&spec.label, &spec.id].iter().any(|text| {
                    text.as_bytes()
                        .windows(query.len())
                        .any(|part| part.eq_ignore_ascii_case(query.as_bytes()))
                })
        };
        let mut chosen = None;
        for group in [
            "Edit", "Pages", "Comments", "Forms", "Sign", "Document", "Export", "Transfer", "File",
        ] {
            if (self.mode == "Edit" && !["Edit", "Comments", "Forms", "Pages"].contains(&group))
                || (self.mode == "Convert" && !["Export", "Document", "File"].contains(&group))
                || (self.mode == "E-Sign" && !["Sign", "Forms"].contains(&group))
            {
                continue;
            }
            if !self
                .catalog
                .iter()
                .filter(matches)
                .any(|s| s.group == group)
            {
                continue;
            }
            egui::CollapsingHeader::new(RichText::new(group).strong())
                .default_open(self.mode != "All tools" || !query.is_empty())
                .show(ui, |ui| {
                    for spec in self
                        .catalog
                        .iter()
                        .filter(matches)
                        .filter(|s| s.group == group)
                    {
                        let selected = matches!(&self.tool, Tool::Operation(id) if id == &spec.id);
                        ui.add_enabled_ui(
                            self.disabled_reason(&spec.id, spec.needs_document)
                                .is_none(),
                            |ui| {
                                if theme::tool_row(ui, &spec.icon, &spec.label, group, selected)
                                    .clicked()
                                {
                                    chosen = Some(spec.id.clone());
                                }
                            },
                        );
                    }
                });
        }
        chosen
    }

    fn pages_panel(&mut self, ui: &mut egui::Ui) {
        ui.horizontal(|ui| {
            if ui.button("Organize pages").clicked() {
                if let Some(view) = self.current_mut() {
                    view.grid = !view.grid;
                }
            }
            if ui.button("Insert blank").clicked() {
                self.launch("insert_blank");
            }
        });
        ui.horizontal(|ui| {
            for (action, label) in [
                ("rotate", "Rotate"),
                ("duplicate", "Duplicate"),
                ("delete", "Delete"),
            ] {
                if ui.button(label).clicked() {
                    if let Some(view) = self.current() {
                        let pages = if view.selected_pages.is_empty() {
                            vec![view.page]
                        } else {
                            view.selected_pages.iter().copied().collect()
                        };
                        let mut args = json!({"pages":pages,"action":action,"delta":90});
                        if action == "delete" {
                            if let Some(spec) = self
                                .catalog
                                .iter()
                                .find(|s| s.id == "organize_pages")
                                .cloned()
                            {
                                args["action"] = json!(action);
                                self.confirmation = Some(Confirmation::Execute(OperationDialog {
                                    spec,
                                    doc: self.active,
                                    args,
                                    error: String::new(),
                                }));
                            }
                        } else {
                            self.execute("organize_pages", args, self.active, false);
                        }
                    }
                }
            }
        });
        ui.small("Click selects; Ctrl toggles; Shift selects a range. Drag to reorder.");
        if let Some(view) = self.current() {
            let count = view.info.pages.len();
            for page in 0..count {
                let selected = self
                    .current()
                    .is_some_and(|d| d.selected_pages.contains(&page));
                let page_label = self
                    .current()
                    .map_or("", |view| view.info.pages[page].label.as_str());
                let response = ui.add(
                    egui::Button::new(format!(
                        "{}    Page {}",
                        if selected { "☑" } else { "▱" },
                        page_label
                    ))
                    .selected(selected)
                    .sense(egui::Sense::click_and_drag())
                    .min_size(egui::vec2(ui.available_width(), 36.0)),
                );
                if response.clicked() {
                    let modifiers = ui.input(|i| i.modifiers);
                    self.select_page(page, modifiers.command, modifiers.shift, true);
                }
                if response.drag_started() {
                    self.drag_page = Some(page);
                }
                if response.hovered() && ui.input(|i| i.pointer.any_released()) {
                    if let Some(src) = self.drag_page.take() {
                        if src != page {
                            self.execute(
                                "move_page",
                                json!({"src":src,"dst":page}),
                                self.active,
                                false,
                            );
                        }
                    }
                }
            }
        }
    }
    fn comments_panel(&mut self, ui: &mut egui::Ui) {
        if ui.button("Add comment").clicked() {
            self.launch("add_note");
        }
        let annotations = self
            .current_mut()
            .map(|d| std::mem::take(&mut d.comments))
            .unwrap_or_default();
        if annotations.is_empty() {
            if self
                .current()
                .is_some_and(|d| d.comments_revision == Some(d.info.revision))
            {
                ui.label("No comments in this document.");
            } else {
                ui.spinner();
                ui.label("Loading document comments…");
            }
        }
        let mut shown_page = None;
        for annotation in &annotations {
            let page = annotation["page"].as_u64().unwrap_or(0) as usize;
            if shown_page != Some(page) {
                ui.separator();
                ui.strong(format!("Page {}", page + 1));
                shown_page = Some(page);
            }
            ui.push_id(
                (
                    self.active,
                    self.current().map_or(0, |d| d.info.revision),
                    page,
                    annotation["xref"].as_u64().unwrap_or(0),
                ),
                |ui| {
                    egui::Frame::group(ui.style()).show(ui, |ui| {
                        if ui
                            .selectable_label(
                                false,
                                format!(
                                    "{} · {}",
                                    annotation["type"].as_str().unwrap_or("Annotation"),
                                    annotation["title"].as_str().unwrap_or("")
                                ),
                            )
                            .clicked()
                        {
                            self.navigate(page);
                            if let Some(d) = self.current_mut() {
                                d.annotation = Some(annotation.clone());
                            }
                        }
                        let content_id = ui.scope_id().with("comment-content");
                        let mut content = ui
                            .ctx()
                            .data_mut(|d| d.get_temp::<String>(content_id))
                            .unwrap_or_else(|| {
                                annotation["content"].as_str().unwrap_or("").to_owned()
                            });
                        let edit = ui.add(
                            egui::TextEdit::multiline(&mut content)
                                .desired_rows(2)
                                .desired_width(f32::INFINITY),
                        );
                        if edit.lost_focus()
                            && content != annotation["content"].as_str().unwrap_or("")
                        {
                            self.execute(
                                "update_annotation",
                                json!({"page":page,"xref":annotation["xref"],"content":content}),
                                self.active,
                                false,
                            );
                        }
                        ui.ctx().data_mut(|d| d.insert_temp(content_id, content));
                        ui.horizontal(|ui| {
                            if ui.small_button("Properties").clicked() {
                                self.annotation_properties(annotation);
                            }
                            if ui.small_button("Delete").clicked() {
                                self.execute(
                                    "delete_annotation",
                                    json!({"page":page,"xref":annotation["xref"]}),
                                    self.active,
                                    false,
                                );
                            }
                        });
                    });
                },
            );
        }
        if let Some(view) = self.current_mut() {
            view.comments = annotations;
        }
    }
    pub(super) fn annotation_properties(&mut self, annotation: &Value) {
        if let Some(spec) = self
            .catalog
            .iter()
            .find(|s| s.id == "update_annotation")
            .cloned()
        {
            let mut args = json!({});
            for f in &spec.fields {
                if f.key != "page" {
                    args[&f.key] = annotation
                        .get(&f.key)
                        .cloned()
                        .unwrap_or_else(|| f.default.clone());
                }
            }
            args["page"] = annotation
                .get("page")
                .cloned()
                .unwrap_or_else(|| json!(self.current().map_or(0, |d| d.page)));
            if let Some(stroke) = annotation
                .get("stroke")
                .filter(|v| v.as_array().is_some_and(|a| a.len() == 3))
            {
                args["color"] = stroke.clone();
            }
            self.dialog = Some(OperationDialog {
                spec,
                doc: self.active,
                args,
                error: String::new(),
            });
        }
    }
    fn bookmarks_panel(&mut self, ui: &mut egui::Ui) {
        let outline = self
            .current()
            .and_then(|d| d.inspect["outline"].as_array())
            .cloned()
            .unwrap_or_default();
        let mut entries = outline.clone();
        let mut remove = None;
        let mut save = false;
        for (i, entry) in entries.iter_mut().enumerate() {
            ui.push_id(i, |ui| {
                if entry.is_object() {
                    ui.horizontal(|ui| {
                        let mut level = entry["level"].as_u64().unwrap_or(1);
                        ui.add(egui::DragValue::new(&mut level).range(1..=10));
                        entry["level"] = json!(level);
                        let mut title = entry["title"].as_str().unwrap_or("").to_owned();
                        ui.add(egui::TextEdit::singleline(&mut title).desired_width(110.0));
                        entry["title"] = json!(title);
                        let mut page = entry["page"].as_u64().unwrap_or(0) + 1;
                        ui.add(
                            egui::DragValue::new(&mut page)
                                .range(1..=self.current().map_or(1, |d| d.info.pages.len())),
                        );
                        entry["page"] = json!(page - 1);
                        if ui.small_button("Go").clicked() {
                            self.navigate(page.saturating_sub(1) as usize);
                        }
                        if ui.small_button("×").clicked() {
                            remove = Some(i);
                        }
                    });
                }
            });
        }
        if let Some(i) = remove {
            entries.remove(i);
        }
        if ui.button("Add bookmark at current page").clicked() {
            entries.push(
                json!({"level":1,"title":"New bookmark","page":self.current().map_or(0,|d|d.page)}),
            );
        }
        if entries != outline {
            if let Some(view) = self.current_mut() {
                view.inspect["outline"] = json!(entries);
            }
        }
        if ui.button("Save bookmarks").clicked() {
            save = true;
        }
        if save {
            self.execute(
                "set_outline",
                json!({"entries":entries}),
                self.active,
                false,
            );
        }
    }
    fn forms_panel(&mut self, ui: &mut egui::Ui) {
        if ui.button("Add form field").clicked() {
            self.launch("add_form_field");
        }
        let widgets = self
            .current()
            .and_then(|d| d.inspect["widgets"].as_array())
            .cloned()
            .unwrap_or_default();
        if widgets.is_empty() {
            ui.label("No form fields on this page.");
        }
        for widget in widgets {
            self.widget_editor(ui, &widget);
        }
    }
    pub(super) fn widget_editor(&mut self, ui: &mut egui::Ui, widget: &Value) {
        let name = widget["name"].as_str().unwrap_or("");
        ui.push_id(
            (
                self.active,
                self.current().map_or(0, |d| d.info.revision),
                name,
            ),
            |ui| {
                ui.label(widget["label"].as_str().unwrap_or(name));
                let kind = widget["type"].as_str().unwrap_or("");
                let mut value = widget["value"].clone();
                let mut changed = false;
                if kind == "CheckBox" || kind == "RadioButton" {
                    let mut checked = value.as_bool().unwrap_or_else(|| {
                        value.as_str().is_some_and(|s| s != "Off" && !s.is_empty())
                    });
                    if ui.checkbox(&mut checked, "").changed() {
                        value = json!(checked);
                        changed = true;
                    }
                } else if let Some(choices) = widget["choices"].as_array().filter(|c| !c.is_empty())
                {
                    let mut text = value.as_str().unwrap_or("").to_owned();
                    egui::ComboBox::from_id_salt("choice")
                        .selected_text(&text)
                        .show_ui(ui, |ui| {
                            for choice in choices {
                                let text_choice = choice.as_str().unwrap_or("");
                                changed |= ui
                                    .selectable_value(&mut text, text_choice.into(), text_choice)
                                    .changed();
                            }
                        });
                    value = json!(text);
                } else {
                    let key = ui.scope_id().with("edit-value");
                    let mut text = ui
                        .ctx()
                        .data_mut(|d| d.get_temp::<String>(key))
                        .unwrap_or_else(|| {
                            value
                                .as_str()
                                .map(str::to_owned)
                                .unwrap_or_else(|| value.to_string())
                        });
                    let response = ui.text_edit_singleline(&mut text);
                    if response.lost_focus() && text != value.as_str().unwrap_or("") {
                        value = json!(text.clone());
                        changed = true;
                    }
                    ui.ctx().data_mut(|d| d.insert_temp(key, text));
                }
                if changed {
                    self.execute(
                        "set_widget",
                        json!({"field_name":name,"value":value}),
                        self.active,
                        false,
                    );
                }
            },
        );
    }
    fn layers_panel(&mut self, ui: &mut egui::Ui) {
        let layers = self
            .current()
            .and_then(|d| d.inspect["layers"].as_array())
            .cloned()
            .unwrap_or_default();
        if layers.is_empty() {
            ui.label("No optional content layers.");
        }
        for layer in layers {
            let mut on = layer["on"].as_bool().unwrap_or(true);
            if ui
                .checkbox(&mut on, layer["name"].as_str().unwrap_or("Layer"))
                .changed()
            {
                self.execute(
                    "set_layer_visible",
                    json!({"xref":layer["xref"],"on":on}),
                    self.active,
                    false,
                );
            }
        }
    }
    fn attachments_panel(&mut self, ui: &mut egui::Ui) {
        if ui.button("Add attachment…").clicked() {
            self.launch("add_attachment");
        }
        let files = self
            .current()
            .and_then(|d| d.inspect["attachments"].as_array())
            .cloned()
            .unwrap_or_default();
        for file in files {
            ui.label(format!(
                "{} · {} bytes",
                file["name"].as_str().unwrap_or("Attachment"),
                file["size"]
            ));
            ui.horizontal(|ui| {
                if ui.button("Extract…").clicked() {
                    self.launch("extract_attachment");
                    if let Some(dialog) = &mut self.dialog {
                        dialog.args["name"] = file["name"].clone();
                    }
                }
                if ui.button("Delete").clicked() {
                    self.execute(
                        "delete_attachment",
                        json!({"name":file["name"]}),
                        self.active,
                        false,
                    );
                }
            });
        }
    }
    fn search_panel(&mut self, ui: &mut egui::Ui) {
        let response = ui
            .add(egui::TextEdit::singleline(&mut self.search_query).hint_text("Find in document"));
        if self.search_focus {
            response.request_focus();
            self.search_focus = false;
        }
        if (response.lost_focus() && ui.input(|i| i.key_pressed(egui::Key::Enter)))
            || ui.button("Find").clicked()
        {
            self.search();
        }
        ui.checkbox(&mut self.match_case, "Match case");
        ui.checkbox(&mut self.whole_word, "Whole word");
        if ui.button("Replace text throughout…").clicked() {
            self.launch("search_replace");
        }
        let results = self.current().map(|d| d.search.clone()).unwrap_or_default();
        ui.label(format!("{} results", results.len()));
        ui.horizontal(|ui| {
            if ui.button("Previous").clicked() {
                self.step_search(false);
            }
            if ui.button("Next").clicked() {
                self.step_search(true);
            }
        });
        for (i, result) in results.iter().enumerate() {
            if ui
                .selectable_label(
                    self.current().is_some_and(|d| d.search_index == i),
                    format!(
                        "Page {} — {}",
                        result["page"].as_u64().unwrap_or(0) + 1,
                        result["snippet"].as_str().unwrap_or("")
                    ),
                )
                .clicked()
            {
                if let Some(d) = self.current_mut() {
                    d.search_index = i;
                }
                self.navigate(result["page"].as_u64().unwrap_or(0) as usize);
            }
        }
    }
    fn step_search(&mut self, next: bool) {
        if let Some(d) = self.current_mut() {
            if !d.search.is_empty() {
                d.search_index = if next {
                    (d.search_index + 1) % d.search.len()
                } else {
                    (d.search_index + d.search.len() - 1) % d.search.len()
                };
                d.page = d.search[d.search_index]["page"].as_u64().unwrap_or(0) as usize;
                d.jump = true;
            }
        }
    }
    fn signatures_panel(&mut self, ui: &mut egui::Ui) {
        if ui.button("Draw a signature…").clicked() {
            self.launch("ui.signature.draw");
        }
        for (id, label) in [
            ("digital_sign", "Digitally sign…"),
            ("verify_signatures", "Verify signatures"),
            ("make_self_signed_pfx", "Create signing certificate…"),
            ("save_signature", "Import signature image…"),
        ] {
            if ui.button(label).clicked() {
                self.launch(id);
            }
        }
        for signature in &self.signatures {
            ui.horizontal(|ui| {
                ui.label(signature["name"].as_str().unwrap_or("Saved signature"));
                if ui
                    .add_enabled(self.active.is_some(), egui::Button::new("Place"))
                    .clicked()
                {
                    if let Some(path) = signature["path"].as_str() {
                        self.tool = Tool::Signature(path.into());
                        self.status = "Drag a rectangle on the page to place this signature".into();
                    }
                }
            });
        }
        if !self.signatures.is_empty() && ui.button("Delete saved signature…").clicked() {
            self.launch("delete_signature");
        }
    }
    fn properties_panel(&mut self, ui: &mut egui::Ui) {
        if let Some(d) = self.current() {
            ui.strong(&d.info.title);
            ui.label(d.info.path.as_deref().unwrap_or("Not yet saved"));
            ui.label(format!(
                "{} pages · revision {}",
                d.info.pages.len(),
                d.info.revision
            ));
            ui.label(format!(
                "Encrypted: {} · Signed: {}",
                d.info.encrypted, d.info.has_signatures
            ));
            if let Some(metadata) = d.info.metadata.as_object() {
                for (key, value) in metadata {
                    ui.horizontal_wrapped(|ui| {
                        ui.strong(key);
                        ui.label(value.as_str().unwrap_or(""));
                    });
                }
            }
        }
        if ui.button("Edit metadata…").clicked() {
            self.launch("set_metadata");
        }
        if ui.button("Document details").clicked() {
            self.launch("document_details");
        }
        ui.separator();
        ui.label("Page layout");
        if let Some(d) = self.current_mut() {
            for (value, label) in [
                (PageLayout::Continuous, "Continuous"),
                (PageLayout::Single, "Single page"),
                (PageLayout::TwoPage, "Two page"),
            ] {
                if ui.selectable_value(&mut d.layout, value, label).changed() {
                    d.jump = true;
                }
            }
        }
    }
}

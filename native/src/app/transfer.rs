use super::*;

#[derive(Default)]
pub(super) struct TransferState {
    pub source: String,
    pub items: Vec<(String, String)>,
    pub selected: usize,
    pub auto_next: bool,
    pub placements: Vec<Value>,
    pub headers: Vec<String>,
    pub rows: Vec<Value>,
    pub key_value_count: usize,
    pub color: [f32; 3],
    pub preview_doc: Option<u64>,
    pub(super) source_meta: Value,
    pub(super) diagnostics: Value,
    pub(super) reviewed: bool,
    pub(super) source_stale: bool,
    pub(super) destination: Option<(u64, usize, u64)>,
    pub(super) review_revision: u64,
    pub(super) plan_request: Option<u64>,
    pub(super) applied_count: Option<u64>,
}

impl TransferState {
    fn clear_plan(&mut self) {
        self.placements.clear();
        self.preview_doc = None;
        self.plan_request = None;
        self.applied_count = None;
    }

    fn edited(&mut self) {
        self.review_revision += 1;
        self.reviewed = false;
        self.clear_plan();
    }

    fn rebuild_table_items(&mut self) {
        self.items.truncate(self.key_value_count);
        for (row_index, row) in self.rows.iter().enumerate() {
            for header in &self.headers {
                if let Some(value) = row[header]
                    .as_str()
                    .filter(|v| !v.trim().is_empty() && *v != "-")
                {
                    self.items
                        .push((format!("Row {} · {header}", row_index + 1), value.into()));
                }
            }
        }
        self.selected = self.selected.min(self.items.len().saturating_sub(1));
    }

    fn source_data(&self) -> Value {
        json!({
            "source_name": self.source, "page": self.source_meta["page"],
            "source": self.source_meta,
            "key_values": self.items.iter().take(self.key_value_count)
                .map(|(label, text)| json!([label, text])).collect::<Vec<_>>(),
            "table_headers": self.headers, "table_rows": self.rows,
            "raw_lines": self.items.iter().map(|(_, text)| text).collect::<Vec<_>>(),
            "diagnostics": self.diagnostics
        })
    }
}

impl StudioApp {
    pub(super) fn begin_transfer(&mut self) {
        self.inspector = Some("Transfer".into());
        self.tool = Tool::Select;
        self.status =
            "Transfer: scan the source, review its values, then choose a destination page".into();
    }

    fn transfer_busy(&self) -> bool {
        self.pending.values().any(|pending| matches!(pending,
            Pending::Execute { operation, .. }
                if matches!(operation.as_str(), "scan_transfer" | "plan_template_fill" | "apply_placements")))
    }

    fn transfer_source_current(&self) -> bool {
        let meta = &self.transfer.source_meta;
        self.docs.iter().any(|doc| {
            Some(doc.info.id) == meta["doc"].as_u64()
                && Some(doc.info.revision) == meta["revision"].as_u64()
        })
    }

    fn transfer_destination_current(&self) -> bool {
        self.transfer
            .destination
            .is_some_and(|(id, page, revision)| {
                self.current().is_some_and(|doc| {
                    doc.info.id == id && doc.page == page && doc.info.revision == revision
                })
            })
    }

    pub(super) fn accept_scan(&mut self, value: Value) {
        self.transfer.clear_plan();
        self.transfer.source = value["source_name"]
            .as_str()
            .unwrap_or("Scanned page")
            .into();
        self.transfer.source_meta = value["source"].clone();
        self.transfer.diagnostics = value["diagnostics"].clone();
        self.transfer.items = value["key_values"]
            .as_array()
            .map(|items| {
                items
                    .iter()
                    .filter_map(|item| Some((item[0].as_str()?.into(), item[1].as_str()?.into())))
                    .collect()
            })
            .unwrap_or_default();
        self.transfer.key_value_count = self.transfer.items.len();
        self.transfer.headers = value["table_headers"]
            .as_array()
            .map(|headers| {
                headers
                    .iter()
                    .filter_map(Value::as_str)
                    .map(str::to_owned)
                    .collect()
            })
            .unwrap_or_default();
        self.transfer.rows = value["table_rows"].as_array().cloned().unwrap_or_default();
        self.transfer.rebuild_table_items();
        if self.transfer.items.is_empty() {
            self.transfer.items = value["paste_items"]
                .as_array()
                .map(|items| {
                    items
                        .iter()
                        .filter_map(|item| {
                            Some((item[0].as_str()?.into(), item[1].as_str()?.into()))
                        })
                        .collect()
                })
                .unwrap_or_default();
            self.transfer.key_value_count = self.transfer.items.len();
        }
        self.transfer.selected = 0;
        self.transfer.destination = None;
        self.transfer.reviewed = false;
        self.transfer.source_stale = !self.transfer_source_current();
        self.transfer.review_revision += 1;
        self.inspector = Some("Transfer".into());
        self.status = format!(
            "Source scanned: {} values. Review text and OCR warnings before choosing a destination.",
            self.transfer
                .items
                .iter()
                .filter(|(_, text)| !text.trim().is_empty())
                .count()
        );
    }

    pub(super) fn accept_plan(&mut self, value: Value, doc: u64) {
        let serial = value["review_revision"].as_u64();
        let destination = &value["destination"];
        let valid = self.transfer.plan_request == serial
            && serial == Some(self.transfer.review_revision)
            && self.transfer.reviewed
            && self.transfer_source_current()
            && self.transfer_destination_current()
            && self
                .transfer
                .destination
                .is_some_and(|(id, page, revision)| {
                    id == doc
                        && destination["doc"].as_u64() == Some(id)
                        && destination["page"].as_u64() == Some(page as u64)
                        && destination["revision"].as_u64() == Some(revision)
                })
            && value["source"] == self.transfer.source_meta;
        if !valid {
            self.transfer.clear_plan();
            self.status = "Discarded a stale transfer plan. Review the source and destination, then preview again.".into();
            return;
        }
        self.transfer.plan_request = None;
        self.transfer.placements = value["placements"].as_array().cloned().unwrap_or_default();
        self.transfer.preview_doc = Some(doc);
        self.inspector = Some("Transfer".into());
        let enabled = self
            .transfer
            .placements
            .iter()
            .filter(|p| p["enabled"].as_bool() == Some(true))
            .count();
        self.status = format!(
            "Preview: {enabled} enabled placements, {} unmatched or disabled. Nothing has been written.",
            self.transfer.placements.len() - enabled
        );
    }

    pub(super) fn accept_applied(&mut self, value: Value) {
        let written = value.as_u64().unwrap_or(0);
        self.transfer.clear_plan();
        self.transfer.destination = None;
        self.transfer.applied_count = Some(written);
        self.tool = Tool::Select;
        self.status = format!(
            "Applied {written} transfer values to the destination (one Undo). Source unchanged."
        );
    }

    pub(super) fn transfer_panel(&mut self, ui: &mut egui::Ui) {
        if !self.transfer.source.is_empty() && !self.transfer_source_current() {
            if !self.transfer.source_stale {
                self.transfer.clear_plan();
                self.transfer.reviewed = false;
            }
            self.transfer.source_stale = true;
        }
        if self.transfer.destination.is_some() && !self.transfer_destination_current() {
            self.transfer.clear_plan();
            self.transfer.destination = None;
            self.status = "Destination changed. Choose its current page again; previous preview was discarded.".into();
        }
        let busy = self.transfer_busy();
        ui.strong("1 · Source");
        ui.label("Scan is read-only. The source document, page and revision are pinned.");
        if ui
            .add_enabled(
                self.active.is_some() && !busy,
                egui::Button::new("Scan current page as source"),
            )
            .clicked()
        {
            self.execute("scan_transfer", json!({}), self.active, false);
        }
        if self.transfer.source.is_empty() {
            ui.label("Open a source PDF and scan the page containing the values to transfer.");
            return;
        }
        ui.label(format!(
            "{} · page {} · revision {}",
            self.transfer.source,
            self.transfer.source_meta["page"].as_u64().unwrap_or(0) + 1,
            self.transfer.source_meta["revision"].as_u64().unwrap_or(0)
        ));
        if self.transfer.source_stale {
            ui.colored_label(egui::Color32::YELLOW, "Source changed or closed. Rescan before transferring; your review text is retained.");
        }
        if let Some(warnings) = self.transfer.diagnostics["warnings"].as_array() {
            for warning in warnings.iter().filter_map(Value::as_str) {
                ui.colored_label(egui::Color32::YELLOW, warning);
            }
        }
        ui.small(format!(
            "Native words: {} · extracted words: {} · OCR used: {}",
            self.transfer.diagnostics["native_word_count"]
                .as_u64()
                .unwrap_or(0),
            self.transfer.diagnostics["extracted_word_count"]
                .as_u64()
                .unwrap_or(0),
            self.transfer.diagnostics["used_ocr"]
                .as_bool()
                .unwrap_or(false)
        ));
        egui::ScrollArea::vertical().id_salt("transfer-scroll").show(ui, |ui| {
            ui.separator();
            ui.strong("2 · Review extracted source");
            ui.small("Empty values stay empty. Correct OCR errors; no missing personal data is inferred.");
            let mut changed = false;
            let mut remove = None;
            for (index, (label, text)) in self.transfer.items.iter_mut().take(self.transfer.key_value_count).enumerate() {
                ui.push_id(("source", index), |ui| {
                    ui.horizontal(|ui| {
                        if ui.selectable_label(self.transfer.selected == index, (index + 1).to_string()).clicked() {
                            self.transfer.selected = index;
                        }
                        changed |= ui.text_edit_singleline(label).changed();
                        if ui.small_button("Remove").clicked() { remove = Some(index); }
                    });
                    changed |= ui.add(egui::TextEdit::multiline(text).desired_rows(1)).changed();
                });
            }
            if let Some(index) = remove {
                self.transfer.items.remove(index);
                self.transfer.key_value_count -= 1;
                changed = true;
            }
            if ui.button("Add reviewed source value").clicked() {
                self.transfer.items.insert(self.transfer.key_value_count, ("New field".into(), String::new()));
                self.transfer.key_value_count += 1;
                changed = true;
            }
            if !self.transfer.headers.is_empty() {
                ui.strong("Source table");
                egui::ScrollArea::horizontal().id_salt("transfer-table").show(ui, |ui| {
                    egui::Grid::new("transfer-source-grid").striped(true).show(ui, |ui| {
                        for header in &self.transfer.headers { ui.strong(header); }
                        ui.end_row();
                        for (index, row) in self.transfer.rows.iter_mut().enumerate() {
                            for header in &self.transfer.headers {
                                let mut text = row[header].as_str().unwrap_or("").to_owned();
                                if ui.add(egui::TextEdit::singleline(&mut text).id_salt((index, header)).desired_width(100.0)).changed() {
                                    row[header] = json!(text);
                                    changed = true;
                                }
                            }
                            ui.end_row();
                        }
                    });
                });
            }
            if changed {
                self.transfer.rebuild_table_items();
                self.transfer.edited();
            }
            let values = self.transfer.items.iter().filter(|(_, text)| !text.trim().is_empty() && text.trim() != "-").count();
            ui.label(format!("{values} nonempty values · {} source rows", self.transfer.rows.len()));
            if values == 0 { ui.colored_label(egui::Color32::YELLOW, "No transferable values. Scan another page or enter reviewed source text."); }
            if ui.add_enabled(values > 0 && !self.transfer.source_stale && !busy,
                egui::Button::new("Confirm source review").selected(self.transfer.reviewed)).clicked() {
                self.transfer.reviewed = true;
                self.status = "Review confirmed. Switch to a different destination document and choose its page.".into();
            }
            ui.separator();
            ui.strong("3 · Destination and formatting");
            ui.label("Switch to the destination tab and page, then choose it below. The source document cannot be the destination.");
            let can_choose = self.current().is_some_and(|doc| Some(doc.info.id) != self.transfer.source_meta["doc"].as_u64());
            if ui.add_enabled(self.transfer.reviewed && can_choose && !busy, egui::Button::new("Use current page as destination")).clicked() {
                if let Some(doc) = self.current() {
                    let destination = (doc.info.id, doc.page, doc.info.revision);
                    self.transfer.clear_plan();
                    self.transfer.destination = Some(destination);
                    self.transfer.review_revision += 1;
                }
            }
            if let Some((id, page, revision)) = self.transfer.destination {
                let title = self.docs.iter().find(|doc| doc.info.id == id).map_or("Destination", |doc| doc.info.title.as_str());
                ui.label(format!("{title} · page {} · revision {revision}", page + 1));
            }
            ui.small("Manual and table placements add text overlays; matched AcroForm fields update actual form fields. Source formatting is not copied.");
            egui::ComboBox::from_id_salt("transfer-font").selected_text(&self.prefs.font).show_ui(ui, |ui| {
                for font in ["Helvetica", "Times-Roman", "Courier"] {
                    ui.selectable_value(&mut self.prefs.font, font.to_owned(), font);
                }
            });
            ui.horizontal(|ui| {
                ui.label("Manual size (pt)");
                ui.add(egui::DragValue::new(&mut self.prefs.font_size).range(4.0..=72.0));
                ui.label("Overlay color");
                ui.color_edit_button_rgb(&mut self.transfer.color);
            });
            ui.checkbox(&mut self.transfer.auto_next, "Advance after staging each manual value");
            let ready = self.transfer.reviewed && !self.transfer.source_stale && self.transfer_destination_current() && !busy;
            ui.horizontal_wrapped(|ui| {
                if ui.add_enabled(ready, egui::Button::new("Manual placement").selected(self.tool == Tool::Paste)).clicked() {
                    self.tool = if self.tool == Tool::Paste { Tool::Select } else { Tool::Paste };
                    self.status = "Choose a value below, then click its destination position. This only stages a preview.".into();
                }
                if ui.add_enabled(ready, egui::Button::new("Match template → preview")).clicked() {
                    if let Some((doc, page, revision)) = self.transfer.destination {
                        self.transfer.clear_plan();
                        self.transfer.plan_request = Some(self.transfer.review_revision);
                        self.execute_at_revision("plan_template_fill",
                            json!({"page":page,"source":self.transfer.source_data(),"review_revision":self.transfer.review_revision}),
                            doc, revision);
                    }
                }
            });
            if self.tool == Tool::Paste {
                for (index, (label, text)) in self.transfer.items.iter().enumerate() {
                    if ui.selectable_label(self.transfer.selected == index, format!("{label}: {text}")).clicked() {
                        self.transfer.selected = index;
                    }
                }
            }
            ui.separator();
            ui.strong("4 · Preview, then Apply");
            ui.small("Nothing is written until Apply. Canvas text is an approximate placement guide; the chosen font, size and color are used on Apply.");
            let mut assign = None;
            let reviewed_items = &self.transfer.items;
            for (index, placement) in self.transfer.placements.iter_mut().enumerate() {
                ui.push_id(("placement", index), |ui| {
                    egui::Frame::group(ui.style()).show(ui, |ui| {
                        let kind = placement["kind"].as_str().unwrap_or("").to_owned();
                        let has_geometry = placement["rect"].as_array().is_some()
                            || (kind == "widget" && placement["widget_name"].as_str().is_some_and(|s| !s.is_empty()));
                        let mut enabled = placement["enabled"].as_bool().unwrap_or(false);
                        if ui.add_enabled(has_geometry && kind != "unmatched", egui::Checkbox::new(&mut enabled,
                            format!("{} → {}", placement["source_header"].as_str().unwrap_or(""), placement["target_header"].as_str().unwrap_or("Unmatched")))).changed() {
                            placement["enabled"] = json!(enabled);
                        }
                        ui.small(format!("{} · {}", if kind == "widget" { "AcroForm field" } else { "Text overlay" }, placement["status"].as_str().unwrap_or("")));
                        egui::ComboBox::from_id_salt(("mapping", index)).selected_text("Use reviewed source value…").show_ui(ui, |ui| {
                            for (label, value) in reviewed_items.iter().filter(|(_, value)| !value.trim().is_empty() && value.trim() != "-") {
                                if ui.selectable_label(false, format!("{label}: {value}")).clicked() {
                                    placement["source_header"] = json!(label);
                                    placement["text"] = json!(value);
                                    if placement["widget_name"].as_str().is_some_and(|name| !name.is_empty()) {
                                        placement["kind"] = json!("widget");
                                        placement["enabled"] = json!(true);
                                    }
                                    placement["status"] = json!("Manually mapped from reviewed source");
                                }
                            }
                        });
                        let mut text = placement["text"].as_str().unwrap_or("").to_owned();
                        if ui.text_edit_multiline(&mut text).changed() { placement["text"] = json!(text); }
                        if kind != "widget" {
                            let mut size = placement["fontsize"].as_f64().unwrap_or(9.0);
                            if ui.add(egui::DragValue::new(&mut size).range(4.0..=100.0).suffix(" pt")).changed() { placement["fontsize"] = json!(size); }
                            if let Some(rect) = placement["rect"].as_array().filter(|r| r.len() == 4) {
                                let mut coordinates = [rect[0].as_f64().unwrap_or(0.0), rect[1].as_f64().unwrap_or(0.0), rect[2].as_f64().unwrap_or(0.0), rect[3].as_f64().unwrap_or(0.0)];
                                ui.horizontal_wrapped(|ui| {
                                    for (axis, coordinate) in coordinates.iter_mut().enumerate() {
                                        ui.label(["x₀", "y₀", "x₁", "y₁"][axis]);
                                        ui.add(egui::DragValue::new(coordinate).speed(0.5));
                                    }
                                });
                                placement["rect"] = json!(coordinates);
                            }
                            if ui.add_enabled(ready, egui::Button::new("Assign manually by clicking destination")).clicked() { assign = Some(index); }
                        }
                    });
                });
            }
            if let Some(index) = assign { self.tool = Tool::Placement(index); }
            let enabled = self.transfer.placements.iter().filter(|p|
                p["enabled"].as_bool() == Some(true) && p["text"].as_str().is_some_and(|s| !s.trim().is_empty())).count();
            let disabled = self.transfer.placements.len() - enabled;
            ui.label(format!("{enabled} enabled · {disabled} empty, unmatched or disabled"));
            if disabled > 0 { ui.colored_label(egui::Color32::YELLOW, "Unmatched values are not guessed. Assign and review them manually or leave them disabled."); }
            if ui.add_enabled(ready && enabled > 0, egui::Button::new(format!("Apply {enabled} enabled placements (one Undo)"))).clicked() {
                if let Some((doc, _, revision)) = self.transfer.destination {
                    self.execute_at_revision("apply_placements",
                        json!({"placements":self.transfer.placements,"font":self.prefs.font,"color":self.transfer.color,"source":self.transfer.source_meta}),
                        doc, revision);
                }
            }
            if ui.add_enabled(!self.transfer.placements.is_empty() && !busy, egui::Button::new("Discard preview")).clicked() {
                self.transfer.clear_plan();
                self.tool = Tool::Select;
            }
            if let Some(count) = self.transfer.applied_count { ui.strong(format!("Applied {count} values. Source unchanged.")); }
        });
    }

    pub(super) fn paste_at(
        &mut self,
        doc: u64,
        page: usize,
        point: [f64; 2],
        width: f64,
        height: f64,
    ) {
        if self.transfer_busy()
            || !self.transfer.reviewed
            || !self.transfer_source_current()
            || !self.transfer_destination_current()
            || !self
                .transfer
                .destination
                .is_some_and(|(id, p, _)| id == doc && p == page)
        {
            self.status =
                "Review the source and choose the current destination page before staging values."
                    .into();
            return;
        }
        let Some((label, text)) = self.transfer.items.get(self.transfer.selected).cloned() else {
            return;
        };
        if text.trim().is_empty() || text.trim() == "-" {
            self.status = "This source value is empty; nothing was staged.".into();
            return;
        }
        if point[0] >= width - 2.0 || point[1] >= height - 2.0 {
            return;
        }
        self.transfer.preview_doc = Some(doc);
        self.transfer.placements.push(json!({
            "kind":"kv","row_label":"Manual","source_header":label,"target_header":"Manual overlay",
            "page":page,"rect":[point[0],point[1],(point[0]+300.0).min(width-2.0),(point[1]+self.prefs.font_size*2.4).min(height-2.0)],
            "text":text,"fontsize":self.prefs.font_size,"widget_name":"","enabled":true,"status":"Manually placed; review before Apply"
        }));
        self.status =
            format!("Staged {label}. Preview only; use Apply to write to the destination.");
        if self.transfer.auto_next {
            let (mut next, mut more) =
                workspace::paste_success(self.transfer.selected, self.transfer.items.len());
            while more
                && (self.transfer.items[next].1.trim().is_empty()
                    || self.transfer.items[next].1.trim() == "-")
            {
                (next, more) = workspace::paste_success(next, self.transfer.items.len());
            }
            self.transfer.selected = next;
            if !more {
                self.tool = Tool::Select;
                self.status =
                    "All values staged. Review the destination preview and choose Apply.".into();
            }
        }
    }

    pub(super) fn assign_placement(
        &mut self,
        index: usize,
        page: usize,
        point: [f64; 2],
        width: f64,
        height: f64,
    ) {
        if !self.transfer_source_current()
            || !self.transfer_destination_current()
            || self.active != self.transfer.preview_doc
            || !self.transfer.destination.is_some_and(|(_, p, _)| p == page)
        {
            self.status = "Choose the pinned destination page before assigning this value.".into();
            return;
        }
        if let Some(placement) = self.transfer.placements.get_mut(index) {
            let old = placement["rect"].as_array();
            let w = old
                .and_then(|r| Some(r.get(2)?.as_f64()? - r.first()?.as_f64()?))
                .unwrap_or(180.0);
            let h = old
                .and_then(|r| Some(r.get(3)?.as_f64()? - r.get(1)?.as_f64()?))
                .unwrap_or(24.0);
            placement["page"] = json!(page);
            placement["rect"] = json!([
                point[0],
                point[1],
                (point[0] + w).min(width),
                (point[1] + h).min(height)
            ]);
            placement["enabled"] = json!(true);
            placement["kind"] = json!("kv");
            placement["widget_name"] = json!("");
            placement["status"] = json!("Manually assigned; review before Apply");
        }
        self.tool = Tool::Select;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reviewed_source_preserves_blank_fields_and_edited_table_values() {
        let mut state = TransferState {
            source: "Synthetic source".into(),
            source_meta: json!({"doc":7,"page":2,"revision":11}),
            items: vec![
                ("NIK".into(), String::new()),
                ("Alamat".into(), "REVIEWED VALUE".into()),
            ],
            key_value_count: 2,
            headers: vec!["Nama Lengkap".into()],
            rows: vec![json!({"Nama Lengkap":"CORRECTED SAMPLE"})],
            ..Default::default()
        };
        state.rebuild_table_items();
        let source = state.source_data();
        assert_eq!(source["source"], json!({"doc":7,"page":2,"revision":11}));
        assert_eq!(
            source["key_values"],
            json!([["NIK", ""], ["Alamat", "REVIEWED VALUE"]])
        );
        assert_eq!(source["table_rows"][0]["Nama Lengkap"], "CORRECTED SAMPLE");
        assert_eq!(state.items[2].1, "CORRECTED SAMPLE");
        state.rows[0]["Nama Lengkap"] = json!("SECOND REVIEW");
        state.rebuild_table_items();
        assert_eq!(state.items.len(), 3);
        assert_eq!(state.items[2].1, "SECOND REVIEW");
    }

    #[test]
    fn source_review_change_discards_preview_but_retains_edited_source() {
        let mut state = TransferState {
            items: vec![("Field".into(), "USER CORRECTION".into())],
            key_value_count: 1,
            placements: vec![json!({"text":"OLD PREVIEW","enabled":true})],
            preview_doc: Some(9),
            reviewed: true,
            review_revision: 4,
            plan_request: Some(4),
            ..Default::default()
        };
        state.edited();
        assert_eq!(state.source_data()["key_values"][0][1], "USER CORRECTION");
        assert!(state.placements.is_empty());
        assert!(state.preview_doc.is_none());
        assert!(state.plan_request.is_none());
        assert!(!state.reviewed);
        assert_eq!(state.review_revision, 5);
    }
}

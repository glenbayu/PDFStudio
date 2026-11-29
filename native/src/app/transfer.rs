use super::*;

impl StudioApp {
    pub(super) fn accept_scan(&mut self, value: Value) {
        self.transfer.source = value["source_name"]
            .as_str()
            .unwrap_or("Scanned page")
            .into();
        self.transfer.items = value["paste_items"]
            .as_array()
            .map(|items| {
                items
                    .iter()
                    .filter_map(|item| {
                        Some((item[0].as_str()?.to_owned(), item[1].as_str()?.to_owned()))
                    })
                    .collect()
            })
            .unwrap_or_default();
        self.transfer.key_value_count = value["key_values"].as_array().map_or(0, Vec::len);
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
        self.transfer.selected = 0;
        self.transfer.placements.clear();
        self.transfer.preview_doc = None;
        self.inspector = Some("Transfer".into());
        self.status = format!(
            "Scanned {} values from {}{}",
            self.transfer.items.len(),
            self.transfer.source,
            if value["used_ocr"].as_bool().unwrap_or(false) {
                " using OCR"
            } else {
                ""
            }
        );
    }
    pub(super) fn transfer_panel(&mut self, ui: &mut egui::Ui) {
        ui.label("Scan a source PDF, switch to the destination tab, then click to paste or match a template.");
        if ui
            .add_enabled(
                self.active.is_some(),
                egui::Button::new("Scan current page / KK"),
            )
            .clicked()
        {
            self.execute("scan_transfer", json!({}), self.active, false);
        }
        if !self.transfer.source.is_empty() {
            ui.strong(format!("Source: {}", self.transfer.source));
        }
        ui.horizontal(|ui| {
            ui.label("Text size");
            ui.add(egui::DragValue::new(&mut self.prefs.font_size).range(4.0..=72.0));
            ui.color_edit_button_rgb(&mut self.transfer.color);
        });
        ui.checkbox(
            &mut self.transfer.auto_next,
            "Automatically advance after pasting",
        );
        let available = !self.transfer.items.is_empty() && self.active.is_some();
        ui.horizontal_wrapped(|ui|{
            if ui.add_enabled(available,egui::Button::new("Click-to-paste").selected(self.tool==Tool::Paste)).clicked(){self.tool=if self.tool==Tool::Paste{Tool::Select}else{Tool::Paste};}
            if ui.add_enabled(available,egui::Button::new("Match template / Preview")).clicked(){
                let key_values=self.transfer.items.iter().take(self.transfer.key_value_count).map(|(k,v)|json!([k,v])).collect::<Vec<_>>();
                let source=json!({"source_name":self.transfer.source,"key_values":key_values,"table_headers":self.transfer.headers,"table_rows":self.transfer.rows,"raw_lines":self.transfer.items.iter().map(|(_,v)|v).collect::<Vec<_>>()});
                self.execute("plan_template_fill",json!({"source":source}),self.active,false);
            }
        });
        egui::ScrollArea::vertical().id_salt("transfer-scroll").show(ui,|ui|{
            ui.separator();ui.strong("Editable paste list");
            let mut remove=None;
            for (i,(label,value)) in self.transfer.items.iter_mut().enumerate(){ui.push_id(i,|ui|{
                ui.horizontal(|ui|{
                    if ui.selectable_label(self.transfer.selected==i,format!("{}",i+1)).clicked(){self.transfer.selected=i;}
                    ui.add(egui::TextEdit::singleline(label).desired_width((ui.available_width()-26.0).max(80.0)));
                    if ui.small_button("×").clicked(){remove=Some(i);}
                });
                ui.add(egui::TextEdit::multiline(value).desired_rows(1).desired_width(f32::INFINITY));
            });}
            if let Some(i)=remove{self.transfer.items.remove(i);if i<self.transfer.key_value_count{self.transfer.key_value_count=self.transfer.key_value_count.saturating_sub(1);}self.transfer.selected=self.transfer.selected.min(self.transfer.items.len().saturating_sub(1));}
            if ui.button("Add value").clicked(){self.transfer.items.insert(self.transfer.key_value_count,("New field".into(),String::new()));self.transfer.key_value_count+=1;}
            if !self.transfer.headers.is_empty(){
                ui.separator();ui.strong("Extracted table");let mut table_changed=false;
                egui::ScrollArea::horizontal().id_salt("transfer-table").show(ui,|ui|{
                    egui::Grid::new("extracted-data-table").striped(true).show(ui,|ui|{
                        for header in &self.transfer.headers{ui.strong(header);}ui.end_row();
                        for (row_index,row) in self.transfer.rows.iter_mut().enumerate(){for header in &self.transfer.headers{
                            let mut text=row[header].as_str().unwrap_or("").to_owned();
                            if ui.add(egui::TextEdit::singleline(&mut text).id_salt((row_index,header)).desired_width(105.0)).changed(){row[header]=json!(text);table_changed=true;}
                        }ui.end_row();}
                    });
                });
                if table_changed{self.transfer.items.truncate(self.transfer.key_value_count);for (row_index,row) in self.transfer.rows.iter().enumerate(){for header in &self.transfer.headers{if let Some(value)=row[header].as_str().filter(|v|!v.trim().is_empty()&&*v!="-"){self.transfer.items.push((format!("Baris {} · {header}",row_index+1),value.into()));}}}}
            }
            if !self.transfer.placements.is_empty(){
                ui.separator();ui.strong("Template preview");ui.small("Enabled rows are drawn over the destination PDF. Edit text and placement before applying.");
                let mut assign=None;
                let pages=self.current().map_or(1,|d|d.info.pages.len());
                for (i,placement) in self.transfer.placements.iter_mut().enumerate(){ui.push_id(("placement",i),|ui|{
                    egui::Frame::group(ui.style()).show(ui,|ui|{
                        let mut enabled=placement["enabled"].as_bool().unwrap_or(true);
                        if ui.checkbox(&mut enabled,format!("{} → {}",placement["source_header"].as_str().unwrap_or(""),placement["target_header"].as_str().unwrap_or("Unmatched"))).changed(){placement["enabled"]=json!(enabled);}
                        ui.small(placement["status"].as_str().unwrap_or(""));
                        let mut text=placement["text"].as_str().unwrap_or("").to_owned();if ui.text_edit_multiline(&mut text).changed(){placement["text"]=json!(text);}
                        ui.horizontal(|ui|{let mut page=placement["page"].as_u64().unwrap_or(0)+1;ui.label("Page");if ui.add(egui::DragValue::new(&mut page).range(1..=pages.max(1))).changed(){placement["page"]=json!(page-1);}let mut size=placement["fontsize"].as_f64().unwrap_or(9.0);if ui.add(egui::DragValue::new(&mut size).range(4.0..=100.0).suffix(" pt")).changed(){placement["fontsize"]=json!(size);}});
                        if let Some(rect)=placement["rect"].as_array().filter(|r|r.len()==4){let mut values=[rect[0].as_f64().unwrap_or(0.0),rect[1].as_f64().unwrap_or(0.0),rect[2].as_f64().unwrap_or(0.0),rect[3].as_f64().unwrap_or(0.0)];ui.horizontal_wrapped(|ui|{for (j,v) in values.iter_mut().enumerate(){ui.label(["x₀","y₀","x₁","y₁"][j]);ui.add(egui::DragValue::new(v).speed(0.5));}});placement["rect"]=json!(values);}
                        if ui.add_enabled(self.active==self.transfer.preview_doc,egui::Button::new("Place by clicking destination page").small()).clicked(){assign=Some(i);}
                    });
                });}
                if let Some(index)=assign{self.tool=Tool::Placement(index);self.status="Click on the destination page to place the selected value".into();}
                if ui.add_enabled(self.active.is_some()&&self.active==self.transfer.preview_doc,egui::Button::new("Apply enabled placements (one undo)")).clicked(){self.execute("apply_placements",json!({"placements":self.transfer.placements,"font":self.prefs.font,"color":self.transfer.color}),self.transfer.preview_doc,false);}
            }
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
        if self.pending.values().any(|p| {
            matches!(
                p,
                Pending::Execute {
                    paste_index: Some(_),
                    ..
                }
            )
        }) {
            return;
        }
        let Some((label, text)) = self.transfer.items.get(self.transfer.selected).cloned() else {
            self.status = "Scan a source page before click-to-paste".into();
            return;
        };
        let rect = [
            point[0],
            point[1],
            (point[0] + 300.0).min(width - 2.0),
            (point[1] + self.prefs.font_size * 2.4).min(height - 2.0),
        ];
        self.execute("add_text",json!({"page":page,"rect":rect,"text":text,"fontsize":self.prefs.font_size,"font":self.prefs.font,"color":self.transfer.color,"align":0,"bold":false,"italic":false}),Some(doc),false);
        self.status = format!("Pasting {label}");
    }
    pub(super) fn assign_placement(
        &mut self,
        index: usize,
        page: usize,
        point: [f64; 2],
        width: f64,
        height: f64,
    ) {
        if self.active != self.transfer.preview_doc {
            self.status =
                "Switch to the matched destination tab before placing a preview value".into();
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
        }
        self.tool = Tool::Select;
    }
}

use super::*;

impl StudioApp {
    pub(super) fn document_unsaved(&self, id: u64) -> bool {
        self.docs.iter().any(|d| d.info.id == id && d.info.dirty)
            || self.edit_text.as_ref().is_some_and(|e| e.doc == id && (e.applying || e.dirty()))
            || self.pending.values().any(|p| matches!(p, Pending::TextApply { doc, .. } if *doc == id)
                || matches!(p,Pending::Execute{operation,doc:Some(doc),..}if *doc==id&&self.catalog.iter().any(|s|s.id==*operation&&s.mutates)))
    }
    pub(super) fn request_reload(&mut self, id: u64) {
        if !self.guard_text_editor() {
            return;
        }
        if self.document_unsaved(id) {
            self.confirmation = Some(Confirmation::Reload(id));
        } else {
            self.execute(
                "reload",
                json!({"discard":false,"password":null}),
                Some(id),
                false,
            );
        }
    }
    pub(super) fn external_changes(&mut self, value: Value) {
        if let Some(changes) = value["changes"].as_array() {
            for change in changes {
                if let Some(doc) = self
                    .docs
                    .iter_mut()
                    .find(|d| Some(d.info.id) == change["doc"].as_u64())
                {
                    let changed = change["changed"].as_bool().unwrap_or(false);
                    let missing = change["missing"].as_bool().unwrap_or(false);
                    if changed != doc.external_changed || missing != doc.external_missing {
                        doc.external_notice = changed || missing;
                    }
                    doc.external_changed = changed;
                    doc.external_missing = missing;
                }
            }
        }
    }
    pub(super) fn show_failures(&mut self, title: &str, value: &Value) -> bool {
        let Some(errors) = value["errors"].as_array().filter(|e| !e.is_empty()) else {
            return false;
        };
        let mut report = format!("{title}: {} item(s) failed.\n", errors.len());
        for error in errors {
            let label = error["path"]
                .as_str()
                .map(str::to_owned)
                .or_else(|| {
                    error["doc"].as_u64().map(|id| {
                        self.docs
                            .iter()
                            .find(|d| d.info.id == id)
                            .map_or_else(|| format!("Document {id}"), |d| d.info.title.clone())
                    })
                })
                .unwrap_or_else(|| "Item".into());
            report.push_str(&format!(
                "\n{label}: {}",
                error["message"].as_str().unwrap_or("Unknown failure")
            ));
        }
        self.status = format!("{title}: {} failure(s)", errors.len());
        self.error = Some(report);
        true
    }
    pub(super) fn handle_dropped_files(&mut self, paths: Vec<String>) {
        if paths.is_empty() {
            return;
        }
        if paths.iter().all(|p| is_image_path(p)) {
            self.image_drops.extend(paths);
        } else {
            self.enqueue_files(paths);
        }
    }
    pub(super) fn process_image_drops(&mut self) {
        if self.ready
            && self.edit_text.is_none()
            && self.dialog.is_none()
            && !self.image_drops.is_empty()
        {
            let images = std::mem::take(&mut self.image_drops);
            self.launch("create_pdf_from_images");
            if let Some(dialog) = &mut self.dialog {
                dialog.args["image_paths"] = json!(images.join("\n"));
            }
        }
    }
    pub(super) fn select_page(&mut self, page: usize, command: bool, shift: bool, jump: bool) {
        if !self.guard_text_editor() {
            return;
        }
        if let Some(view) = self.current_mut() {
            if view.selection_anchor.is_none() {
                view.selection_anchor = Some(view.page);
            }
            geometry::select_pages(
                &mut view.selected_pages,
                &mut view.selection_anchor,
                page,
                command,
                shift,
            );
            view.page = page;
            view.jump = jump;
            view.annotation = None;
            view.selection = None;
        }
    }
    pub(super) fn workspace_notices(&mut self, ui: &mut egui::Ui) {
        let Some(view) = self.current() else {
            return;
        };
        let (id, external, missing, signed) = (
            view.info.id,
            view.external_notice,
            view.external_missing,
            view.info.has_signatures,
        );
        if external {
            egui::Frame::new().fill(if ui.visuals().dark_mode{egui::Color32::from_rgb(80,64,24)}else{egui::Color32::from_rgb(255,244,211)}).inner_margin(10).show(ui,|ui|{ui.horizontal_wrapped(|ui|{
            ui.label(if missing{"The original PDF is no longer available. Your open document is still retained."}else{"This PDF changed outside PDF Studio. Reload to view the saved changes."});
            if ui.add_enabled(!missing,egui::Button::new("Reload from disk")).clicked(){self.request_reload(id);}
            if ui.button("Keep current document").clicked(){if let Some(doc)=self.docs.iter_mut().find(|d|d.info.id==id){doc.external_notice=false;}}
        });});
        }
        if signed {
            egui::Frame::new()
                .fill(ui.visuals().faint_bg_color)
                .inner_margin(8)
                .show(ui, |ui| {
                    ui.horizontal_wrapped(|ui| {
                        ui.label(
                            "This PDF contains digital signatures. Editing may invalidate them.",
                        );
                        if ui.button("Verify signatures").clicked() {
                            self.launch("verify_signatures");
                        }
                    });
                });
        }
    }
}
fn is_image_path(path: &str) -> bool {
    std::path::Path::new(path)
        .extension()
        .and_then(|s| s.to_str())
        .is_some_and(|extension| {
            ["png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp"]
                .iter()
                .any(|known| extension.eq_ignore_ascii_case(known))
        })
}
#[cfg(test)]
mod tests {
    use super::is_image_path;
    #[test]
    fn image_drops_are_classified_without_filesystem_access() {
        assert!(is_image_path("C:/scan.JPG"));
        assert!(is_image_path("signed.tiff"));
        assert!(!is_image_path("document.pdf"));
        assert!(!is_image_path("picture.png.pdf"));
    }
}

pub(super) fn paste_success(index: usize, len: usize) -> (usize, bool) {
    if len == 0 {
        return (0, false);
    }
    let current = index.min(len - 1);
    if current + 1 < len {
        (current + 1, true)
    } else {
        (current, false)
    }
}
#[cfg(test)]
mod paste_tests {
    use super::paste_success;
    #[test]
    fn successful_paste_stops_at_last_item_instead_of_wrapping() {
        assert_eq!(paste_success(0, 3), (1, true));
        assert_eq!(paste_success(1, 3), (2, true));
        assert_eq!(paste_success(2, 3), (2, false));
        assert_eq!(paste_success(0, 1), (0, false));
        assert_eq!(paste_success(0, 0), (0, false));
    }
}

use super::*;
use egui::{Align2, Color32, Pos2, Rect, Sense, Stroke, StrokeKind, Vec2};

impl StudioApp {
    pub(super) fn canvas(&mut self, ui: &mut egui::Ui) {
        let fill = if ui.visuals().dark_mode {
            Color32::from_gray(42)
        } else {
            theme::CANVAS
        };
        egui::CentralPanel::default()
            .frame(egui::Frame::new().fill(fill))
            .show(ui, |ui| {
                if self.active.is_none() {
                    self.home(ui);
                    return;
                }
                self.workspace_notices(ui);
                if self.current().is_some_and(|d| d.grid) {
                    self.page_grid(ui);
                    return;
                }
                let Some(view) = self.current() else {
                    return;
                };
                let id = view.info.id;
                let count = view.info.pages.len();
                let page = view.page;
                let layout = view.layout;
                if count == 0 {
                    return;
                }
                let pair = layout == PageLayout::TwoPage;
                let width = view.info.pages[page].width as f32;
                let available = (ui.available_width() - 100.0).max(120.0);
                let fit = (available / (width * if pair { 2.0 } else { 1.0 })).clamp(0.1, 6.0);
                let frozen = self
                    .edit_text
                    .as_ref()
                    .filter(|e| e.doc == id)
                    .map(|e| e.zoom);
                let mut zoom = frozen.unwrap_or(if view.fit_width { fit } else { view.zoom });
                let zoom_delta = ui.input(|i| i.zoom_delta());
                if frozen.is_none() && (zoom_delta - 1.0).abs() > 0.001 {
                    zoom = (zoom * zoom_delta).clamp(0.1, 6.0);
                    if let Some(view) = self.current_mut() {
                        view.fit_width = false;
                    }
                }
                if let Some(view) = self.current_mut() {
                    view.zoom = zoom;
                }
                let scroll = self.current().map_or(Vec2::ZERO, |d| d.scroll);
                let hand = self.tool == Tool::Hand;
                let source = egui::scroll_area::ScrollSource {
                    drag: if hand {
                        egui::scroll_area::DragScroll::Always
                    } else {
                        egui::scroll_area::DragScroll::Never
                    },
                    ..Default::default()
                };
                let output = egui::ScrollArea::both()
                    .id_salt(("document", id))
                    .scroll_offset(scroll)
                    .scroll_source(source)
                    .auto_shrink([false, false])
                    .show(ui, |ui| {
                        ui.add_space(24.0);
                        match layout {
                            PageLayout::Single => {
                                self.page_sheet(ui, page, zoom);
                            }
                            PageLayout::TwoPage => {
                                let first = (page / 2) * 2;
                                ui.horizontal_top(|ui| {
                                    ui.add_space(38.0);
                                    self.page_sheet(ui, first, zoom);
                                    if first + 1 < count {
                                        self.page_sheet(ui, first + 1, zoom);
                                    }
                                });
                            }
                            PageLayout::Continuous => {
                                for p in 0..count {
                                    let page_width = self
                                        .current()
                                        .map_or(0.0, |d| d.info.pages[p].width as f32 * zoom);
                                    let left = ((available + 100.0 - page_width) / 2.0).max(70.0);
                                    ui.horizontal_top(|ui| {
                                        ui.add_space(left);
                                        self.page_sheet(ui, p, zoom);
                                    });
                                    ui.add_space(20.0);
                                }
                            }
                        }
                        ui.add_space(32.0);
                    });
                if let Some(view) = self.current_mut() {
                    view.scroll = output.state.clamped_offset();
                }
            });
    }
    fn home(&mut self, ui: &mut egui::Ui) {
        egui::ScrollArea::vertical().show(ui, |ui| {
            ui.add_space(46.0);
            ui.vertical_centered(|ui| {
                ui.heading(egui::RichText::new("Welcome to PDF Studio").size(30.0));
                ui.add_space(8.0);
                ui.label("Everything you need to read, edit, convert and sign your PDFs.");
                ui.add_space(28.0);
                ui.horizontal(|ui| {
                    ui.add_space((ui.available_width() / 2.0 - 175.0).max(0.0));
                    if ui
                        .add_sized([165.0, 48.0], egui::Button::new("Open a PDF"))
                        .clicked()
                    {
                        self.open_dialog(ui.ctx());
                    }
                    if ui
                        .add_sized([165.0, 48.0], egui::Button::new("Create blank PDF"))
                        .clicked()
                    {
                        self.request("new", json!({}), Pending::New);
                    }
                });
            });
            ui.add_space(38.0);
            egui::Frame::new().inner_margin(32).show(ui, |ui| {
                ui.heading("Recent documents");
                ui.add_space(12.0);
                let mut open = None;
                for path in &self.prefs.recent {
                    let name = std::path::Path::new(path)
                        .file_name()
                        .map_or_else(|| path.clone(), |s| s.to_string_lossy().into_owned());
                    if theme::tool_row(ui, "file-text", &name, "File", false)
                        .on_hover_text(path)
                        .clicked()
                    {
                        open = Some(path.clone());
                    }
                }
                if let Some(path) = open {
                    self.initial_paths.push_back(path);
                }
                if self.prefs.recent.is_empty() {
                    ui.label("Drop PDF files anywhere in this window to open them.");
                }
                ui.add_space(30.0);
                ui.heading("Explore tools");
                ui.horizontal_wrapped(|ui| {
                    for (id, label, icon, group) in [
                        (
                            "create_pdf_from_images",
                            "Create from images",
                            "image-plus",
                            "File",
                        ),
                        ("ui.transfer", "Scan and transfer", "scan-text", "Transfer"),
                        ("export_docx", "Export PDF", "file-down", "Export"),
                        ("digital_sign", "Sign documents", "signature", "Sign"),
                    ] {
                        if ui
                            .add_enabled(
                                self.active.is_some() || id == "create_pdf_from_images",
                                egui::Button::image_and_text(
                                    theme::icon(icon, theme::group_color(group)),
                                    label,
                                )
                                .min_size(egui::vec2(170.0, 72.0)),
                            )
                            .clicked()
                        {
                            self.launch(id);
                        }
                    }
                });
            });
        });
    }
    fn page_sheet(&mut self, ui: &mut egui::Ui, page: usize, zoom: f32) {
        let Some(view) = self.current() else {
            return;
        };
        let (doc, revision) = (view.info.id, view.info.revision);
        let Some(info) = view.info.pages.get(page) else {
            return;
        };
        let (width, height) = (info.width, info.height);
        let size = egui::vec2(width as f32 * zoom, height as f32 * zoom);
        let (rect, response) = ui.allocate_exact_size(size, Sense::click_and_drag());
        let jump = self.current().is_some_and(|d| d.jump && d.page == page);
        if jump {
            response.scroll_to_me(Some(egui::Align::Min));
            if let Some(d) = self.current_mut() {
                d.jump = false;
            }
        }
        if !ui.is_rect_visible(rect) {
            return;
        }
        ui.painter().rect_filled(
            rect.translate(egui::vec2(3.0, 4.0)),
            0,
            Color32::from_black_alpha(28),
        );
        let mode = self
            .current()
            .map_or(ReadingMode::Normal, |d| d.reading_mode);
        ui.painter().rect_filled(rect, 0, reading::paper(mode));
        let key = RenderKey {
            doc,
            revision,
            page,
            scale: (zoom * ui.ctx().pixels_per_point() * 100.0)
                .round()
                .max(10.0) as u32,
            mode,
        };
        if let Some(rendered) = self.rendered.get_mut(&key) {
            rendered.used = self.frame_number;
            ui.painter().image(
                rendered.texture.id(),
                rect,
                Rect::from_min_max(egui::pos2(0.0, 0.0), egui::pos2(1.0, 1.0)),
                Color32::WHITE,
            );
            if self.active == Some(doc) {
                self.smoke_drawn = true;
            }
        } else {
            self.queue_render(key);
            ui.painter().text(
                rect.center(),
                Align2::CENTER_CENTER,
                "Rendering…",
                egui::FontId::proportional(13.0),
                Color32::from_gray(120),
            );
        }
        let visible_center = ui.clip_rect().center();
        if rect.contains(visible_center) && !self.current().is_some_and(|d| d.jump) {
            if let Some(view) = self.current_mut() {
                if view.page != page {
                    view.page = page;
                    view.annotation = None;
                    view.selection = None;
                }
            }
        }
        let to_pdf = |p: Pos2| {
            [
                ((p.x - rect.min.x) / zoom) as f64,
                ((p.y - rect.min.y) / zoom) as f64,
            ]
        };
        self.page_overlays(ui, page, rect, zoom);
        if self.edit_text.is_some() {
            self.paragraph_overlay(ui, page, rect, zoom);
            return;
        }
        if self.tool == Tool::Hand {
            return;
        }
        if response.drag_started() {
            let pos = ui
                .input(|i| i.pointer.press_origin())
                .or_else(|| response.interact_pointer_pos());
            if let Some(pos) = pos {
                let point = to_pdf(pos);
                let mut resize = None;
                if self.tool == Tool::Select {
                    let handle_hit = self
                        .current()
                        .filter(|d| d.page == page)
                        .and_then(|d| d.annotation.as_ref())
                        .and_then(|a| {
                            value_rect(&a["rect"]).and_then(|r| {
                                geometry::hit_handle(r, point, 8.0 / zoom as f64)
                                    .map(|h| (a.clone(), h))
                            })
                        });
                    let hit = if let Some((annotation, handle)) = handle_hit {
                        resize = Some(handle);
                        Some(annotation)
                    } else {
                        self.current()
                            .filter(|d| d.page == page)
                            .and_then(|d| d.annotation.as_ref())
                            .filter(|a| contains(&a["rect"], point))
                            .cloned()
                            .or_else(|| self.hit_annotation(page, point))
                    };
                    if let Some(annotation) = hit {
                        if let Some(r) = value_rect(&annotation["rect"]) {
                            if let Some(d) = self.current_mut() {
                                d.annotation_original = Some(r);
                                d.annotation = Some(annotation);
                                d.selection = None;
                            }
                        }
                    } else if let Some(d) = self.current_mut() {
                        d.annotation = None;
                        d.annotation_original = None;
                    }
                }
                if self.tool == Tool::Select
                    && self.current().is_some_and(|d| d.annotation.is_none())
                {
                    let additive = commands::exact_modifiers(
                        ui.input(|i| i.modifiers),
                        egui::Modifiers::COMMAND,
                    );
                    self.select_word_at(page, point, additive, true);
                }
                self.gesture = Some(Gesture {
                    doc,
                    page,
                    start: point,
                    end: point,
                    points: vec![point],
                    resize,
                });
            }
        }
        if response.dragged() {
            if let Some(point) = response.interact_pointer_pos().map(to_pdf) {
                if let Some(gesture) = &mut self.gesture {
                    if gesture.doc == doc && gesture.page == page {
                        gesture.end = point;
                        if gesture
                            .points
                            .last()
                            .is_none_or(|p| (p[0] - point[0]).abs() + (p[1] - point[1]).abs() > 0.8)
                        {
                            gesture.points.push(point);
                        }
                    }
                }
                self.update_annotation_drag();
                if self.tool == Tool::Select
                    && self.current().is_some_and(|d| d.annotation.is_none())
                {
                    if let Some(view) = self.current_mut().filter(|d| d.inspect_page == Some(page))
                    {
                        if let Some(end) =
                            selection::word_at(&view.inspect["text_model"], point, true)
                        {
                            if let Some(selected) = &mut view.selection {
                                selected.extend(&view.inspect["text_model"], end);
                            }
                        }
                    }
                }
            }
        }
        if response.drag_stopped() {
            if let Some(gesture) = self.gesture.take() {
                if gesture.doc == doc && gesture.page == page {
                    self.finish_gesture(gesture, width, height);
                }
            }
        }
        if response.clicked() {
            if let Some(point) = response.interact_pointer_pos().map(to_pdf) {
                if let Some(view) = self.current_mut() {
                    if view.page != page {
                        view.selection = None;
                    }
                    view.page = page;
                }
                match &self.tool {
                    Tool::EditText => self.request(
                        "text_at",
                        json!({"doc":doc,"page":page,"point":point,"scope":"line"}),
                        Pending::TextAt(doc, page, revision),
                    ),
                    Tool::Paste => self.paste_at(doc, page, point, width, height),
                    Tool::Placement(index) => {
                        self.assign_placement(*index, page, point, width, height)
                    }
                    Tool::Signature(_) => self.finish_gesture(
                        Gesture {
                            doc,
                            page,
                            start: point,
                            end: point,
                            points: vec![point],
                            resize: None,
                        },
                        width,
                        height,
                    ),
                    Tool::Operation(_) => {
                        self.finish_gesture(
                            Gesture {
                                doc,
                                page,
                                start: point,
                                end: point,
                                points: vec![point],
                                resize: None,
                            },
                            width,
                            height,
                        );
                    }
                    Tool::Select => {
                        let additive = commands::exact_modifiers(
                            ui.input(|i| i.modifiers),
                            egui::Modifiers::COMMAND,
                        );
                        if additive {
                            self.select_word_at(page, point, true, false);
                        } else if let Some(annotation) = self.hit_annotation(page, point) {
                            if let Some(view) = self.current_mut() {
                                view.annotation = Some(annotation);
                                view.selection = None;
                            }
                            self.inspector = Some("Comments".into());
                        } else if !self.follow_link(page, point) {
                            let widget = self
                                .current()
                                .and_then(|d| d.inspect["widgets"].as_array())
                                .and_then(|w| w.iter().find(|w| contains(&w["rect"], point)))
                                .cloned();
                            if widget.is_some() {
                                self.inspector = Some("Forms".into());
                            } else {
                                self.select_word_at(page, point, false, false);
                            }
                        }
                    }
                    _ => {}
                }
            }
        }
        if response.double_clicked() && self.tool == Tool::Select {
            if let Some(point) = response.interact_pointer_pos().map(to_pdf) {
                self.request(
                    "text_at",
                    json!({"doc":doc,"page":page,"point":point,"scope":"line"}),
                    Pending::TextAt(doc, page, revision),
                );
            }
        }
        let context_point = response.interact_pointer_pos().map(to_pdf);
        response.context_menu(|ui| {
            if ui.button("Copy selected text").clicked() {
                self.copy_selection(ui.ctx());
                ui.close();
            }
            if ui.button("Delete selected text").clicked() {
                self.delete_selection();
                ui.close();
            }
            for scope in ["word", "line", "cell", "paragraph"] {
                if ui.button(format!("Edit {scope}…")).clicked() {
                    if let Some(point) = context_point {
                        self.request(
                            "text_at",
                            json!({"doc":doc,"page":page,"point":point,"scope":scope}),
                            Pending::TextAt(doc, page, revision),
                        );
                    }
                    ui.close();
                }
            }
            if let Some(annotation) = self.current().and_then(|d| d.annotation.clone()) {
                if ui.button("Annotation properties…").clicked() {
                    self.annotation_properties(&annotation);
                    ui.close();
                }
                if ui.button("Delete annotation").clicked() {
                    self.execute(
                        "delete_annotation",
                        json!({"page":page,"xref":annotation["xref"]}),
                        self.active,
                        false,
                    );
                    ui.close();
                }
            }
            if ui.button("Rotate clockwise").clicked() {
                self.execute(
                    "rotate_page",
                    json!({"page":page,"delta":90}),
                    self.active,
                    false,
                );
                ui.close();
            }
        });
        self.paragraph_overlay(ui, page, rect, zoom);
    }
    fn page_overlays(&self, ui: &egui::Ui, page: usize, rect: Rect, zoom: f32) {
        if let Some(view) = self.current() {
            for hit in view
                .search
                .iter()
                .filter(|h| h["page"].as_u64() == Some(page as u64))
            {
                if let Some(r) = value_rect(&hit["rect"]) {
                    ui.painter().rect_filled(
                        screen_rect(rect, zoom, r),
                        0,
                        Color32::from_rgba_unmultiplied(255, 205, 30, 90),
                    );
                }
            }
            if view.page == page {
                if let Some(selected) = view
                    .selection
                    .as_ref()
                    .filter(|s| s.valid(page, view.info.revision))
                {
                    for word in view.inspect["text_model"]["words"]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .filter(|w| {
                            w["id"]
                                .as_u64()
                                .is_some_and(|id| selected.ids.contains(&id))
                        })
                    {
                        if let Some(r) = value_rect(&word["rect"]) {
                            ui.painter().rect_filled(
                                screen_rect(rect, zoom, r),
                                0,
                                theme::BLUE.linear_multiply(0.2),
                            );
                        }
                    }
                }
                if let Some(annotation) = &view.annotation {
                    if let Some(r) = value_rect(&annotation["rect"]) {
                        ui.painter().rect_stroke(
                            screen_rect(rect, zoom, r),
                            0,
                            Stroke::new(1.5, theme::BLUE),
                            StrokeKind::Outside,
                        );
                        for (_, point) in geometry::handles(r) {
                            let center = rect.min
                                + egui::vec2(point[0] as f32 * zoom, point[1] as f32 * zoom);
                            ui.painter().rect_filled(
                                Rect::from_center_size(center, Vec2::splat(7.0)),
                                0,
                                theme::BLUE,
                            );
                        }
                    }
                }
            }
        }
        if let Some(g) = &self.gesture {
            if g.page == page {
                let to_screen =
                    |p: [f64; 2]| rect.min + egui::vec2(p[0] as f32 * zoom, p[1] as f32 * zoom);
                if matches!(&self.tool,Tool::Operation(id)if id=="add_ink"||id=="add_polyline") {
                    for points in g.points.windows(2) {
                        ui.painter().line_segment(
                            [to_screen(points[0]), to_screen(points[1])],
                            Stroke::new(2.0, theme::BLUE),
                        );
                    }
                } else if self.tool != Tool::Select
                    || self.current().is_some_and(|d| d.annotation.is_some())
                {
                    ui.painter().rect_stroke(
                        Rect::from_two_pos(to_screen(g.start), to_screen(g.end)),
                        0,
                        Stroke::new(1.0, theme::BLUE),
                        StrokeKind::Inside,
                    );
                }
            }
        }
        for placement in self
            .transfer
            .placements
            .iter()
            .filter(|_| self.transfer.preview_doc == self.active)
        {
            if placement["enabled"].as_bool().unwrap_or(true)
                && placement["page"].as_u64() == Some(page as u64)
            {
                if let Some(r) = value_rect(&placement["rect"]) {
                    let r = screen_rect(rect, zoom, r);
                    ui.painter().rect_filled(
                        r,
                        0,
                        Color32::from_rgba_unmultiplied(100, 190, 145, 35),
                    );
                    ui.painter().text(
                        r.min,
                        Align2::LEFT_TOP,
                        placement["text"].as_str().unwrap_or(""),
                        egui::FontId::proportional(
                            placement["fontsize"].as_f64().unwrap_or(9.0) as f32 * zoom,
                        ),
                        Color32::from_rgb(20, 100, 60),
                    );
                }
            }
        }
    }
    fn hit_annotation(&self, page: usize, point: [f64; 2]) -> Option<Value> {
        self.current()
            .filter(|d| d.inspect_page == Some(page))
            .and_then(|d| d.inspect["annotations"].as_array())
            .and_then(|a| a.iter().rev().find(|a| contains(&a["rect"], point)))
            .cloned()
    }
    fn update_annotation_drag(&mut self) {
        if self.tool != Tool::Select {
            return;
        }
        let Some(g) = &self.gesture else {
            return;
        };
        let (dx, dy, resize) = (g.end[0] - g.start[0], g.end[1] - g.start[1], g.resize);
        if let Some(d) = self.current_mut() {
            if let (Some(original), Some(annotation)) =
                (d.annotation_original, d.annotation.as_mut())
            {
                let r = if let Some(handle) = resize {
                    geometry::resize(original, handle, dx, dy, 2.0)
                } else {
                    [
                        original[0] + dx,
                        original[1] + dy,
                        original[2] + dx,
                        original[3] + dy,
                    ]
                };
                annotation["rect"] = json!(r);
            }
        }
    }
    fn finish_gesture(&mut self, g: Gesture, width: f64, height: f64) {
        let rect = [
            g.start[0].min(g.end[0]).clamp(0.0, width),
            g.start[1].min(g.end[1]).clamp(0.0, height),
            g.start[0].max(g.end[0]).clamp(0.0, width),
            g.start[1].max(g.end[1]).clamp(0.0, height),
        ];
        match self.tool.clone() {
            Tool::Select => {
                if let Some(annotation) = self.current().and_then(|d| d.annotation.clone()) {
                    self.execute(
                        "update_annotation",
                        json!({"page":g.page,"xref":annotation["xref"],"rect":annotation["rect"]}),
                        Some(g.doc),
                        false,
                    );
                } else {
                    self.status = "Words selected. Ctrl-click adds/removes words · Ctrl+C copies · Delete removes selected text.".into();
                }
            }
            Tool::Paste => self.paste_at(g.doc, g.page, g.start, width, height),
            Tool::Placement(index) => self.assign_placement(index, g.page, g.start, width, height),
            Tool::Signature(path) => {
                let rect = if rect[2] - rect[0] < 2.0 {
                    [
                        rect[0],
                        rect[1],
                        (rect[0] + 160.0).min(width),
                        (rect[1] + 65.0).min(height),
                    ]
                } else {
                    rect
                };
                self.execute(
                    "insert_image",
                    json!({"page":g.page,"rect":rect,"image_path":path,"keep_proportion":true}),
                    Some(g.doc),
                    false,
                );
            }
            Tool::Operation(id) => {
                let Some(spec) = self.catalog.iter().find(|s| s.id == id).cloned() else {
                    return;
                };
                let mut args = json!({});
                if id == "add_ink" && g.points.len() < 2 {
                    return;
                }
                for field in &spec.fields {
                    args[&field.key] = match field.key.as_str() {
                        "page" => json!(g.page),
                        "rect" => json!(if rect[2] - rect[0] < 2.0 {
                            [
                                rect[0],
                                rect[1],
                                (rect[0] + 160.0).min(width),
                                (rect[1] + 32.0).min(height),
                            ]
                        } else {
                            rect
                        }),
                        "pages" if id == "crop_pages" => json!([g.page]),
                        "top" if id == "crop_pages" => json!(rect[1]),
                        "bottom" if id == "crop_pages" => json!(height - rect[3]),
                        "left" if id == "crop_pages" => json!(rect[0]),
                        "right" if id == "crop_pages" => json!(width - rect[2]),
                        "point" | "p1" => json!(g.start),
                        "p2" => json!(g.end),
                        "target" => json!(g.start),
                        "strokes" => json!([&g.points]),
                        "points" => json!(&g.points),
                        "font" => json!(self.prefs.font),
                        "fontsize" => json!(self.prefs.font_size),
                        "color"
                            if [
                                "annot_text_markup",
                                "add_note",
                                "add_ink",
                                "add_shape",
                                "add_line",
                                "add_polyline",
                            ]
                            .contains(&id.as_str()) =>
                        {
                            json!(self.prefs.annotation_color)
                        }
                        _ => field.default.clone(),
                    };
                }
                let dialog = OperationDialog {
                    spec,
                    doc: Some(g.doc),
                    args,
                    error: String::new(),
                };
                if ["annot_text_markup", "add_ink", "redact"].contains(&id.as_str()) {
                    self.submit_dialog(dialog);
                } else {
                    self.dialog = Some(dialog);
                }
            }
            _ => {}
        }
    }
    fn follow_link(&mut self, page: usize, point: [f64; 2]) -> bool {
        let link = self
            .current()
            .filter(|d| d.inspect_page == Some(page))
            .and_then(|d| d.inspect["links"].as_array())
            .and_then(|links| links.iter().find(|l| contains(&l["rect"], point)))
            .cloned();
        if let Some(link) = link {
            if let Some(url) = link["uri"].as_str().filter(|s| !s.is_empty()) {
                if allowed_external_uri(url) {
                    self.confirmation = Some(Confirmation::Link(url.into()));
                } else {
                    self.status = "Blocked unsafe or unsupported link address".into();
                }
            } else if let Some(page) = link["page"].as_i64().filter(|p| *p >= 0) {
                self.navigate(page as usize);
            }
            return true;
        }
        false
    }
    fn select_word_at(&mut self, page: usize, point: [f64; 2], additive: bool, drag: bool) {
        let Some(view) = self.current_mut() else {
            return;
        };
        if view.page != page {
            view.page = page;
            view.selection = None;
        }
        if view.inspect_page != Some(page) {
            self.status = "Loading this page's text model; select after it is ready.".into();
            return;
        }
        let Some(word) = selection::word_at(&view.inspect["text_model"], point, false) else {
            if !additive {
                view.selection = None;
            }
            view.annotation = None;
            return;
        };
        view.annotation = None;
        view.annotation_original = None;
        if view
            .selection
            .as_ref()
            .is_none_or(|s| !s.valid(page, view.info.revision))
        {
            view.selection = Some(selection::WordSelection::new(
                page,
                view.info.revision,
                word,
            ));
            if drag {
                view.selection.as_mut().unwrap().begin_drag(word, false);
            }
        } else if let Some(selected) = &mut view.selection {
            if drag {
                selected.begin_drag(word, additive);
            } else {
                selected.click(word, additive);
            }
        }
        self.status = "Words selected. Ctrl-click adds/removes words · Ctrl+C copies · Delete removes selected text.".into();
    }
    pub(super) fn copy_selection(&mut self, ctx: &egui::Context) {
        let Some(view) = self.current().filter(|d| d.inspect_page == Some(d.page)) else {
            return;
        };
        let Some(selection) = view
            .selection
            .as_ref()
            .filter(|s| s.valid(view.page, view.info.revision))
        else {
            return;
        };
        let text = selection.text(&view.inspect["text_model"]);
        if !text.is_empty() {
            ctx.copy_text(text);
            self.status = "Selected text copied in reading order".into();
        }
    }
    pub(super) fn delete_selection(&mut self) {
        let Some(view) = self.current().filter(|d| d.inspect_page == Some(d.page)) else {
            return;
        };
        let Some(selected) = view
            .selection
            .as_ref()
            .filter(|s| s.valid(view.page, view.info.revision))
        else {
            return;
        };
        let ids = selected.char_ids(&view.inspect["text_model"]);
        if ids.is_empty() {
            return;
        }
        let (doc, revision, page) = (view.info.id, view.info.revision, view.page);
        if self.pending.values().any(|p| matches!(p,Pending::Execute { operation,doc:Some(id),.. } if *id==doc && operation=="delete_text")) { return; }
        self.execute_at_revision(
            "delete_text",
            json!({"page":page,"char_ids":ids}),
            doc,
            revision,
        );
    }
    fn paragraph_overlay(&mut self, ui: &mut egui::Ui, page: usize, sheet: Rect, zoom: f32) {
        let Some(mut editor) = self.edit_text.take() else {
            return;
        };
        if self.active != Some(editor.doc) || page != editor.page {
            self.edit_text = Some(editor);
            return;
        }
        let rect = value_rect(&editor.info["rect"]).unwrap_or_else(|| {
            editor.error =
                Some("Text geometry is unavailable. Draft retained; cancel to reselect.".into());
            [0.0, 0.0, 360.0 / zoom as f64, 100.0 / zoom as f64]
        });
        match editor.show(ui, screen_rect(sheet, zoom, rect)) {
            editor::EditOutcome::Keep => self.edit_text = Some(editor),
            editor::EditOutcome::Commit => {
                self.edit_text = Some(editor);
                self.commit_text_editor();
            }
            editor::EditOutcome::Preview => {
                self.edit_text = Some(editor);
                self.preview_text_editor();
            }
            editor::EditOutcome::Cancel => {}
        }
    }
    fn page_grid(&mut self, ui: &mut egui::Ui) {
        ui.horizontal(|ui| {
            ui.heading("Organize pages");
            if ui.button("Back to document").clicked() {
                if let Some(d) = self.current_mut() {
                    d.grid = false;
                }
            }
        });
        let Some(view) = self.current() else {
            return;
        };
        let count = view.info.pages.len();
        let doc = view.info.id;
        let revision = view.info.revision;
        let columns = ((ui.available_width() - 24.0) / 165.0).floor().max(1.0) as usize;
        egui::ScrollArea::vertical().show_rows(ui, 240.0, count.div_ceil(columns), |ui, rows| {
            for row in rows {
                ui.horizontal_top(|ui| {
                    for column in 0..columns {
                        let page = row * columns + column;
                        if page >= count {
                            break;
                        }
                        ui.vertical(|ui| {
                            ui.set_width(155.0);
                            let (rect, response) = ui.allocate_exact_size(
                                egui::vec2(145.0, 205.0),
                                Sense::click_and_drag(),
                            );
                            let (pw, ph) = self.current().map_or((595.0, 842.0), |d| {
                                (
                                    d.info.pages[page].width as f32,
                                    d.info.pages[page].height as f32,
                                )
                            });
                            let factor = (rect.width() / pw).min(rect.height() / ph);
                            let rect = Rect::from_center_size(
                                rect.center(),
                                egui::vec2(pw * factor, ph * factor),
                            );
                            let key = RenderKey {
                                doc,
                                revision,
                                page,
                                scale: 25,
                                mode: self
                                    .current()
                                    .map_or(ReadingMode::Normal, |d| d.reading_mode),
                            };
                            if let Some(render) = self.rendered.get_mut(&key) {
                                render.used = self.frame_number;
                                ui.painter().image(
                                    render.texture.id(),
                                    rect,
                                    Rect::from_min_max(Pos2::ZERO, egui::pos2(1.0, 1.0)),
                                    Color32::WHITE,
                                );
                            } else {
                                ui.painter().rect_filled(rect, 0, reading::paper(key.mode));
                                self.queue_render(key);
                            }
                            if response.clicked() {
                                let modifiers = ui.input(|i| i.modifiers);
                                self.select_page(page, modifiers.command, modifiers.shift, false);
                            }
                            if response.double_clicked() {
                                self.navigate(page);
                                if let Some(d) = self.current_mut() {
                                    d.grid = false;
                                }
                            }
                            let mut selected = self
                                .current()
                                .is_some_and(|d| d.selected_pages.contains(&page));
                            if ui
                                .checkbox(&mut selected, format!("Page {}", page + 1))
                                .changed()
                            {
                                self.select_page(page, true, false, false);
                            }
                            if self
                                .current()
                                .is_some_and(|d| d.selected_pages.contains(&page))
                            {
                                ui.painter().rect_stroke(
                                    rect,
                                    0,
                                    Stroke::new(3.0, theme::BLUE),
                                    StrokeKind::Inside,
                                );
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
                        });
                    }
                });
            }
        });
    }
}
fn value_rect(value: &Value) -> Option<[f64; 4]> {
    let a = value.as_array()?;
    if a.len() != 4 {
        return None;
    }
    Some([
        a[0].as_f64()?,
        a[1].as_f64()?,
        a[2].as_f64()?,
        a[3].as_f64()?,
    ])
}
fn contains(value: &Value, p: [f64; 2]) -> bool {
    value_rect(value).is_some_and(|r| p[0] >= r[0] && p[0] <= r[2] && p[1] >= r[1] && p[1] <= r[3])
}
fn screen_rect(sheet: Rect, zoom: f32, r: [f64; 4]) -> Rect {
    Rect::from_min_max(
        sheet.min + egui::vec2(r[0] as f32 * zoom, r[1] as f32 * zoom),
        sheet.min + egui::vec2(r[2] as f32 * zoom, r[3] as f32 * zoom),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn pdf_coordinates_map_to_current_sheet_zoom() {
        let sheet = Rect::from_min_size(egui::pos2(100.0, 50.0), egui::vec2(1190.0, 1684.0));
        assert_eq!(
            screen_rect(sheet, 2.0, [10.0, 20.0, 80.0, 100.0]),
            Rect::from_min_max(egui::pos2(120.0, 90.0), egui::pos2(260.0, 250.0))
        );
    }
    #[test]
    fn annotation_hit_tests_use_pdf_points_and_reject_missing_geometry() {
        let rect = json!([10.0, 20.0, 80.0, 100.0]);
        assert!(contains(&rect, [10.0, 20.0]));
        assert!(contains(&rect, [80.0, 100.0]));
        assert!(!contains(&rect, [9.9, 20.0]));
        assert!(!contains(&Value::Null, [0.0, 0.0]));
        assert!(value_rect(&json!([1.0, 2.0])).is_none());
    }
}

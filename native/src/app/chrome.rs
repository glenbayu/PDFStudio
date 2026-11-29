use super::*;
use egui::{Align, Color32, Layout};

impl StudioApp {
    pub(super) fn chrome(&mut self, ui: &mut egui::Ui) {
        let ctx = ui.ctx().clone();
        egui::Panel::top("window-tabs")
            .exact_size(42.0)
            .frame(
                egui::Frame::new()
                    .fill(if ui.visuals().dark_mode {
                        Color32::from_gray(30)
                    } else {
                        Color32::from_rgb(240, 242, 245)
                    })
                    .inner_margin(egui::Margin::symmetric(10, 4)),
            )
            .show(ui, |ui| {
                ui.horizontal(|ui| {
                    if theme::icon_button(ui, "house", "PDF Studio Home", self.active.is_none())
                        .clicked()
                    {
                        self.switch_document(None);
                    }
                    let available = (ui.available_width() - 230.0).max(100.0);
                    let mut activate = None;
                    let mut close = None;
                    egui::ScrollArea::horizontal()
                        .id_salt("tab-scroll")
                        .max_width(available)
                        .show(ui, |ui| {
                            ui.horizontal(|ui| {
                                for doc in &self.docs {
                                    let title = format!(
                                        "{}{}",
                                        if doc.info.dirty { "• " } else { "" },
                                        doc.info.title
                                    );
                                    egui::Frame::new()
                                        .fill(if self.active == Some(doc.info.id) {
                                            ui.visuals().panel_fill
                                        } else {
                                            Color32::TRANSPARENT
                                        })
                                        .inner_margin(egui::Margin::symmetric(8, 1))
                                        .corner_radius(6)
                                        .show(ui, |ui| {
                                            ui.horizontal(|ui| {
                                                if ui
                                                    .add(
                                                        egui::Button::image_and_text(
                                                            theme::icon("file-text", theme::BLUE),
                                                            title,
                                                        )
                                                        .frame(false),
                                                    )
                                                    .clicked()
                                                {
                                                    activate = Some(doc.info.id);
                                                }
                                                if ui
                                                    .small_button("×")
                                                    .on_hover_text("Close document")
                                                    .clicked()
                                                {
                                                    close = Some(doc.info.id);
                                                }
                                            });
                                        });
                                }
                            });
                        });
                    if let Some(id) = activate {
                        self.switch_document(Some(id));
                    }
                    if let Some(id) = close {
                        self.close_document(id, false);
                    }
                    if ui.add(egui::Button::new("+ Open").frame(false)).clicked() {
                        self.open_dialog(&ctx);
                    }
                    let drag_width = (ui.available_width() - 126.0).max(8.0);
                    let (_, drag) = ui.allocate_exact_size(
                        egui::vec2(drag_width, 30.0),
                        egui::Sense::click_and_drag(),
                    );
                    if drag.drag_started() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::StartDrag);
                    }
                    if drag.double_clicked() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::Maximized(
                            !ctx.input(|i| i.viewport().maximized.unwrap_or(false)),
                        ));
                    }
                    if ui.button("—").on_hover_text("Minimize").clicked() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::Minimized(true));
                    }
                    if ui.button("□").on_hover_text("Maximize / restore").clicked() {
                        ctx.send_viewport_cmd(egui::ViewportCommand::Maximized(
                            !ctx.input(|i| i.viewport().maximized.unwrap_or(false)),
                        ));
                    }
                    if ui.button("×").on_hover_text("Close PDF Studio").clicked() {
                        self.ask_exit(&ctx);
                    }
                });
            });
        egui::Panel::top("mode-bar")
            .exact_size(48.0)
            .show(ui, |ui| {
                ui.horizontal_centered(|ui| {
                    ui.menu_button("Menu", |ui| {
                        if ui.button("Open PDF…     Ctrl+O").clicked() {
                            self.launch("ui.open");
                            ui.close();
                        }
                        if ui.button("New PDF     Ctrl+N").clicked() {
                            self.launch("ui.new");
                            ui.close();
                        }
                        ui.separator();
                        ui.menu_button("View", |ui| {
                            for (id, label) in [
                                ("ui.fit_width", "Fit page width"),
                                ("ui.zoom_actual", "Actual size (100%)"),
                                ("ui.zoom_in", "Zoom in"),
                                ("ui.zoom_out", "Zoom out"),
                                ("ui.reading.normal", "Normal reading colors"),
                                ("ui.reading.night", "Night reading colors"),
                                ("ui.reading.sepia", "Sepia reading colors"),
                                ("ui.organize", "Organize pages"),
                            ] {
                                if ui
                                    .add_enabled(self.active.is_some(), egui::Button::new(label))
                                    .clicked()
                                {
                                    self.launch(id);
                                    ui.close();
                                }
                            }
                            if ui.button("Keyboard shortcuts…    F1").clicked() {
                                self.launch("ui.shortcuts");
                                ui.close();
                            }
                        });
                        let groups: Vec<String> = self
                            .catalog
                            .iter()
                            .map(|s| s.group.clone())
                            .collect::<std::collections::BTreeSet<_>>()
                            .into_iter()
                            .collect();
                        for group in groups {
                            ui.menu_button(&group, |ui| {
                                let mut command = None;
                                for spec in self.catalog.iter().filter(|s| s.group == group) {
                                    if ui
                                        .add_enabled(
                                            !spec.needs_document || self.active.is_some(),
                                            egui::Button::new(&spec.label),
                                        )
                                        .clicked()
                                    {
                                        command = Some(spec.id.clone());
                                    }
                                }
                                if let Some(command) = command {
                                    self.launch(&command);
                                    ui.close();
                                }
                            });
                        }
                        ui.separator();
                        if ui.button("Preferences…").clicked() {
                            self.launch("ui.preferences");
                            ui.close();
                        }
                        if ui.button("Exit").clicked() {
                            self.ask_exit(&ctx);
                            ui.close();
                        }
                    });
                    for mode in ["All tools", "Edit", "Convert", "E-Sign"] {
                        let selected = self.mode == mode;
                        let response = ui.add(
                            egui::Button::new(mode)
                                .frame(false)
                                .min_size(egui::vec2(60.0, 34.0)),
                        );
                        if selected {
                            let rect = response.rect;
                            ui.painter().hline(
                                rect.x_range(),
                                rect.bottom() + 4.0,
                                egui::Stroke::new(2.0, ui.visuals().text_color()),
                            );
                        }
                        if response.clicked() {
                            self.activate_mode(mode);
                        }
                    }
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(ui, "printer", "Print", false).clicked() {
                            self.launch("print");
                        }
                        if ui
                            .add_enabled(
                                self.active.is_some(),
                                egui::Button::image(theme::icon("save", ui.visuals().text_color()))
                                    .frame(false),
                            )
                            .on_hover_text("Save (Ctrl+S)")
                            .clicked()
                        {
                            if let Some(id) = self.active {
                                self.save_document(id, false);
                            }
                        }
                        if ui
                            .add(
                                egui::Button::image_and_text(
                                    theme::icon("search", ui.visuals().text_color()),
                                    if ui.available_width() < 190.0 {
                                        ""
                                    } else {
                                        "Find tools and commands"
                                    },
                                )
                                .fill(ui.visuals().faint_bg_color)
                                .corner_radius(18),
                            )
                            .clicked()
                        {
                            self.launch("ui.palette");
                        }
                    });
                });
            });
        egui::Panel::bottom("status-bar")
            .exact_size(36.0)
            .show(ui, |ui| {
                ui.horizontal_centered(|ui| {
                    if ui
                        .small_button(if self.prefs.tools_open {
                            "‹ Tools"
                        } else {
                            "Tools ›"
                        })
                        .clicked()
                    {
                        self.prefs.tools_open = !self.prefs.tools_open;
                    }
                    if !self.pending.is_empty() {
                        ui.spinner();
                    }
                    ui.label(egui::RichText::new(&self.status).small());
                    ui.with_layout(Layout::right_to_left(Align::Center), |ui| {
                        if theme::icon_button(
                            ui,
                            "settings-2",
                            "Preferences",
                            self.preferences_open,
                        )
                        .clicked()
                        {
                            self.preferences_open = true;
                        }
                        if let Some(view) = self.current_mut() {
                            let mut zoom = view.zoom * 100.0;
                            if ui
                                .add(
                                    egui::DragValue::new(&mut zoom)
                                        .range(10.0..=600.0)
                                        .suffix("%")
                                        .speed(1.0),
                                )
                                .changed()
                            {
                                view.zoom = zoom / 100.0;
                                view.fit_width = false;
                            }
                            if ui.small_button("Fit width").clicked() {
                                view.fit_width = true;
                            }
                            if ui.small_button("+").clicked() {
                                view.zoom = (view.zoom * 1.2).min(6.0);
                                view.fit_width = false;
                            }
                            if ui.small_button("−").clicked() {
                                view.zoom = (view.zoom / 1.2).max(0.1);
                                view.fit_width = false;
                            }
                            let mut page = view.page + 1;
                            ui.label(format!("/ {}", view.info.pages.len()));
                            if ui
                                .add(
                                    egui::DragValue::new(&mut page)
                                        .range(1..=view.info.pages.len().max(1)),
                                )
                                .changed()
                            {
                                view.page = page - 1;
                                view.jump = true;
                            }
                            if ui.small_button("‹").clicked() {
                                view.page = view.page.saturating_sub(1);
                                view.jump = true;
                            }
                            if ui.small_button("›").clicked() {
                                view.page =
                                    (view.page + 1).min(view.info.pages.len().saturating_sub(1));
                                view.jump = true;
                            }
                        }
                    });
                });
            });
    }
    pub(super) fn floating_tools(&mut self, ctx: &egui::Context) {
        if !self.prefs.quick_tools || self.active.is_none() {
            return;
        }
        let x = if self.prefs.tools_open && !self.prefs.tools_right {
            self.prefs.panel_width + 14.0
        } else {
            14.0
        };
        let mut position = self
            .prefs
            .quick_position
            .map_or(egui::pos2(x, 110.0), |p| egui::pos2(p[0], p[1]));
        if self
            .quick_anchor
            .is_some_and(|old| (position.x - old).abs() < 40.0)
        {
            position.x = x;
        }
        self.quick_anchor = Some(x);
        let shown = egui::Area::new(egui::Id::unique("quick-tools"))
            .current_pos(position)
            .movable(true)
            .show(ctx, |ui| {
                egui::Frame::window(ui.style())
                    .inner_margin(5)
                    .corner_radius(8)
                    .show(ui, |ui| {
                        ui.vertical(|ui| {
                            if theme::icon_button(
                                ui,
                                "mouse-pointer-2",
                                "Select text and annotations (V)",
                                self.tool == Tool::Select,
                            )
                            .clicked()
                            {
                                self.tool = Tool::Select;
                            }
                            if theme::icon_button(
                                ui,
                                "hand",
                                "Hand / pan (H)",
                                self.tool == Tool::Hand,
                            )
                            .clicked()
                            {
                                self.tool = Tool::Hand;
                            }
                            ui.separator();
                            for (id, icon, label) in [
                                ("add_note", "sticky-note", "Add a comment"),
                                ("annot_text_markup", "highlighter", "Highlight text"),
                                ("add_ink", "pen-line", "Draw freehand"),
                            ] {
                                if theme::icon_button(
                                    ui,
                                    icon,
                                    label,
                                    matches!(&self.tool,Tool::Operation(current)if current==id),
                                )
                                .clicked()
                                {
                                    self.launch(id);
                                }
                            }
                            if theme::icon_button(
                                ui,
                                "file-pen-line",
                                "Edit paragraph",
                                self.tool == Tool::EditText,
                            )
                            .clicked()
                            {
                                self.tool = Tool::EditText;
                            }
                            let mut custom_command = None;
                            for id in &self.prefs.custom_tools {
                                if let Some(command) = self.command_entries().find(|s| s.id == id) {
                                    let icon = self
                                        .catalog
                                        .iter()
                                        .find(|s| s.id == *id)
                                        .map_or("file-text", |s| s.icon.as_str());
                                    if theme::icon_button(ui, icon, command.label, false).clicked()
                                    {
                                        custom_command = Some(id.clone());
                                    }
                                }
                            }
                            if let Some(id) = custom_command {
                                self.launch(&id);
                            }
                            if theme::icon_button(ui, "settings-2", "Customize quick tools", false)
                                .clicked()
                            {
                                self.preferences_open = true;
                            }
                        });
                    });
            });
        self.prefs.quick_position = Some([shown.response.rect.min.x, shown.response.rect.min.y]);
    }
}

pub(super) fn resize_edges(ctx: &egui::Context) {
    if ctx.input(|i| i.viewport().maximized.unwrap_or(false)) {
        return;
    }
    let rect = ctx.viewport_rect();
    let w = rect.width();
    let h = rect.height();
    use egui::ResizeDirection::*;
    for (index, (position, size, direction, cursor)) in [
        (
            egui::pos2(0.0, 0.0),
            egui::vec2(8.0, 8.0),
            NorthWest,
            egui::CursorIcon::ResizeNwSe,
        ),
        (
            egui::pos2(w - 8.0, 0.0),
            egui::vec2(8.0, 8.0),
            NorthEast,
            egui::CursorIcon::ResizeNeSw,
        ),
        (
            egui::pos2(0.0, h - 8.0),
            egui::vec2(8.0, 8.0),
            SouthWest,
            egui::CursorIcon::ResizeNeSw,
        ),
        (
            egui::pos2(w - 8.0, h - 8.0),
            egui::vec2(8.0, 8.0),
            SouthEast,
            egui::CursorIcon::ResizeNwSe,
        ),
        (
            egui::pos2(8.0, 0.0),
            egui::vec2(w - 16.0, 4.0),
            North,
            egui::CursorIcon::ResizeVertical,
        ),
        (
            egui::pos2(8.0, h - 4.0),
            egui::vec2(w - 16.0, 4.0),
            South,
            egui::CursorIcon::ResizeVertical,
        ),
        (
            egui::pos2(0.0, 8.0),
            egui::vec2(4.0, h - 16.0),
            West,
            egui::CursorIcon::ResizeHorizontal,
        ),
        (
            egui::pos2(w - 4.0, 8.0),
            egui::vec2(4.0, h - 16.0),
            East,
            egui::CursorIcon::ResizeHorizontal,
        ),
    ]
    .into_iter()
    .enumerate()
    {
        egui::Area::new(egui::Id::unique(("window-resize", index)))
            .fixed_pos(position)
            .order(egui::Order::Foreground)
            .show(ctx, |ui| {
                let (_, response) = ui.allocate_exact_size(size, egui::Sense::drag());
                if response.hovered() {
                    ctx.set_cursor_icon(cursor);
                }
                if response.drag_started() {
                    ctx.send_viewport_cmd(egui::ViewportCommand::BeginResize(direction));
                }
            });
    }
}

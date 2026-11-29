use super::*;
use egui::{Color32, RichText};

const PAGES: [&str; 6] = [
    "General & Interface",
    "Appearance",
    "Documents and view",
    "Comments",
    "Quick tools",
    "Signatures",
];

fn card(ui: &mut egui::Ui, title: &str, content: impl FnOnce(&mut egui::Ui)) {
    egui::Frame::group(ui.style())
        .corner_radius(8)
        .inner_margin(14)
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.label(RichText::new(title).strong().size(15.0));
            ui.add_space(10.0);
            content(ui);
        });
    ui.add_space(12.0);
}

impl StudioApp {
    pub(super) fn preferences_dialog(&mut self, ctx: &egui::Context) {
        let page_key = egui::Id::unique("studio.preferences.page");
        let query_key = egui::Id::unique("studio.preferences.search");
        let mut page = ctx
            .data(|data| data.get_temp::<usize>(page_key).unwrap_or(0))
            .min(PAGES.len() - 1);
        let mut query = ctx.data(|data| data.get_temp::<String>(query_key).unwrap_or_default());
        let mut open = true;
        let mut open_library = false;
        let mut appearance_changed = false;
        if ctx.input_mut(|input| input.consume_key(egui::Modifiers::NONE, egui::Key::Escape)) {
            self.preferences_open = false;
            return;
        }
        egui::Window::new("Preferences")
            .open(&mut open)
            .collapsible(false)
            .resizable(true)
            .default_size([830.0, 590.0])
            .min_size([660.0, 420.0])
            .anchor(egui::Align2::CENTER_CENTER, egui::Vec2::ZERO)
            .show(ctx, |ui| {
                theme::form_style(ui);
                ui.add_space(4.0);
                ui.add(egui::TextEdit::singleline(&mut query).hint_text("Find a setting…").desired_width(f32::INFINITY));
                ui.add_space(12.0);
                let needle = query.trim().to_lowercase();
                let selected_page = page;
                let show = |index: usize, terms: &str| {
                    if needle.is_empty() { selected_page == index }
                    else { PAGES[index].to_lowercase().contains(&needle) || terms.contains(&needle) }
                };
                ui.horizontal_top(|ui| {
                    ui.vertical(|ui| {
                        ui.set_width(182.0);
                        for (index, title) in PAGES.iter().enumerate() {
                            if ui.add(egui::Button::new(*title).selected(page == index && needle.is_empty())
                                .min_size(egui::vec2(180.0, 34.0))).clicked() {
                                page = index;
                                query.clear();
                            }
                        }
                        ui.add_space(18.0);
                        ui.label(RichText::new("PDF Studio").strong());
                        ui.small("Your files stay on this PC.");
                    });
                    ui.separator();
                    ui.vertical(|ui| {
                        ui.set_width(ui.available_width());
                        egui::ScrollArea::vertical().id_salt("preference-cards")
                            .max_height((ui.available_height() - 48.0).max(280.0))
                            .show(ui, |ui| {
                                if show(0, "session recent remember restore interface tools panel side floating") {
                                    card(ui, "When PDF Studio starts", |ui| {
                                        ui.checkbox(&mut self.prefs.remember_session, "Reopen the previous session");
                                        ui.checkbox(&mut self.prefs.remember_views, "Remember each document's last view");
                                        ui.small("Saved PDFs are reopened from disk. Crash recovery is offered separately.");
                                    });
                                    card(ui, "Interface", |ui| {
                                        ui.checkbox(&mut self.prefs.tools_open, "Show the All tools panel");
                                        ui.checkbox(&mut self.prefs.tools_right, "Place the Tools panel on the right");
                                        ui.checkbox(&mut self.prefs.quick_tools, "Show the floating quick-action toolbar");
                                        ui.add(egui::Slider::new(&mut self.prefs.panel_width, 220.0..=460.0).text("Tools panel width"));
                                        ui.add(egui::Slider::new(&mut self.prefs.inspector_width, 240.0..=460.0).text("Inspector width"));
                                    });
                                    card(ui, "Recent files", |ui| {
                                        ui.label(format!("{} recent documents", self.prefs.recent.len()));
                                        if ui.add_enabled(!self.prefs.recent.is_empty(), egui::Button::new("Clear recent files")).clicked() {
                                            self.prefs.recent.clear();
                                        }
                                        ui.small("Clearing this list does not delete any PDF.");
                                    });
                                }
                                if show(1, "theme light dark system display scale appearance size normal night sepia reading colors") {
                                    card(ui, "Display theme", |ui| {
                                        for (value, label) in [("light", "Light gray"), ("dark", "Dark gray"), ("system", "Use system setting")] {
                                            appearance_changed |= ui.radio_value(&mut self.prefs.theme, value.to_owned(), label).changed();
                                        }
                                        ui.add_space(8.0);
                                        appearance_changed |= ui.add(egui::Slider::new(&mut self.prefs.scale, 0.75..=2.0)
                                            .text("Interface scale").step_by(0.05)).changed();
                                        ui.small("Interface appearance does not change the contents of your PDF.");
                                    });
                                    card(ui, "Default reading colors", |ui| {
                                        for (mode, label) in [(ReadingMode::Normal, "Normal"), (ReadingMode::Night, "Night"), (ReadingMode::Sepia, "Sepia")] {
                                            ui.radio_value(&mut self.prefs.reading_mode, mode, label);
                                        }
                                        ui.small("New documents use this setting. Change an open document with View → Reading colors.");
                                    });
                                }
                                if show(2, "layout continuous single two page zoom width autosave recovery default document") {
                                    card(ui, "Default document view", |ui| {
                                        egui::ComboBox::from_id_salt("preferences-layout")
                                            .selected_text(match self.prefs.layout { PageLayout::Continuous => "Continuous", PageLayout::Single => "Single page", PageLayout::TwoPage => "Two pages" })
                                            .show_ui(ui, |ui| {
                                                ui.selectable_value(&mut self.prefs.layout, PageLayout::Continuous, "Continuous");
                                                ui.selectable_value(&mut self.prefs.layout, PageLayout::Single, "Single page");
                                                ui.selectable_value(&mut self.prefs.layout, PageLayout::TwoPage, "Two pages");
                                            });
                                        ui.checkbox(&mut self.prefs.fit_width, "Fit new documents to page width");
                                        if ui.add(egui::Slider::new(&mut self.prefs.zoom, 0.25..=3.0).text("Default zoom")).changed() {
                                            self.prefs.fit_width = false;
                                        }
                                        ui.small("These defaults apply when opening documents without a remembered view.");
                                    });
                                    card(ui, "Recovery", |ui| {
                                        ui.horizontal(|ui| {
                                            ui.label("Autosave interval");
                                            ui.add(egui::DragValue::new(&mut self.prefs.autosave_seconds).range(0..=3600).suffix(" seconds"));
                                        });
                                        ui.small("All modified tabs are protected by recovery snapshots. Set 0 to disable autosave.");
                                    });
                                }
                                if show(3, "comment annotation font size color colour text default") {
                                    card(ui, "Annotation defaults", |ui| {
                                        ui.horizontal(|ui| {
                                            ui.label("Font");
                                            egui::ComboBox::from_id_salt("preferences-font").selected_text(&self.prefs.font)
                                                .show_ui(ui, |ui| {
                                                    for font in ["Helvetica", "Times", "Courier"] {
                                                        ui.selectable_value(&mut self.prefs.font, font.to_owned(), font);
                                                    }
                                                });
                                        });
                                        ui.horizontal(|ui| {
                                            ui.label("Text size");
                                            ui.add(egui::DragValue::new(&mut self.prefs.font_size).range(4.0..=144.0).suffix(" pt"));
                                        });
                                        ui.horizontal(|ui| {
                                            ui.label("Annotation color");
                                            ui.color_edit_button_rgb(&mut self.prefs.annotation_color);
                                        });
                                        ui.small("Defaults affect new marks; existing annotations keep their own appearance.");
                                    });
                                }
                                if show(4, "quick tools toolbar customize favourite favorite commands order") {
                                    card(ui, "Pinned quick tools", |ui| {
                                        ui.small("Choose commands below. When none are pinned, the standard tools are shown.");
                                        let mut movement = None;
                                        for (index, id) in self.prefs.custom_tools.iter().enumerate() {
                                            let label = self.command_entries().find(|spec| spec.id == id).map_or(id.as_str(), |spec| spec.label);
                                            ui.horizontal(|ui| {
                                                ui.label(label);
                                                if ui.add_enabled(index > 0, egui::Button::new("Move up")).clicked() { movement = Some((index, index - 1)); }
                                                if ui.add_enabled(index + 1 < self.prefs.custom_tools.len(), egui::Button::new("Move down")).clicked() { movement = Some((index, index + 1)); }
                                            });
                                        }
                                        if let Some((from, to)) = movement { self.prefs.custom_tools.swap(from, to); }
                                        ui.separator();
                                        let mut toggled = None;
                                        for spec in self.command_entries() {
                                            let mut selected = self.prefs.custom_tools.iter().any(|id| id == spec.id);
                                            if ui.checkbox(&mut selected, format!("{} · {}", spec.label, spec.group)).changed() {
                                                toggled = Some((spec.id.to_owned(), selected));
                                            }
                                        }
                                        if let Some((id, selected)) = toggled {
                                            if selected { self.prefs.custom_tools.push(id); }
                                            else { self.prefs.custom_tools.retain(|pinned| pinned != &id); }
                                        }
                                    });
                                }
                                if show(5, "signature sign drawing image library certificate") {
                                    card(ui, "Saved signatures", |ui| {
                                        ui.label(format!("{} saved signature images", self.signatures.len()));
                                        ui.label("Draw or import a signature in the signature library, then place it on your document.");
                                        if ui.button("Open signature library").clicked() {
                                            self.inspector = Some("Signatures".into());
                                            open_library = true;
                                        }
                                        ui.small("A signature image is not a digital certificate. Use Digital sign for cryptographic signing.");
                                    });
                                }
                            });
                        ui.separator();
                        ui.horizontal(|ui| {
                            if page != 5 && query.trim().is_empty() && ui.button("Reset this page").clicked() {
                                let defaults = Preferences::default();
                                match page {
                                    0 => { self.prefs.remember_session = defaults.remember_session; self.prefs.remember_views = defaults.remember_views; self.prefs.tools_open = defaults.tools_open; self.prefs.tools_right = defaults.tools_right; self.prefs.quick_tools = defaults.quick_tools; self.prefs.panel_width = defaults.panel_width; self.prefs.inspector_width = defaults.inspector_width; }
                                    1 => { self.prefs.theme = defaults.theme; self.prefs.scale = defaults.scale; self.prefs.reading_mode = defaults.reading_mode; appearance_changed = true; }
                                    2 => { self.prefs.layout = defaults.layout; self.prefs.zoom = defaults.zoom; self.prefs.fit_width = defaults.fit_width; self.prefs.autosave_seconds = defaults.autosave_seconds; }
                                    3 => { self.prefs.font = defaults.font; self.prefs.font_size = defaults.font_size; self.prefs.annotation_color = defaults.annotation_color; }
                                    4 => { self.prefs.custom_tools.clear(); self.prefs.quick_position = None; }
                                    _ => {}
                                }
                            }
                            ui.label(RichText::new("Changes apply immediately.").small().color(if ui.visuals().dark_mode { Color32::from_gray(170) } else { Color32::from_gray(100) }));
                        });
                    });
                });
            });
        self.preferences_open = open && !open_library;
        if appearance_changed {
            theme::apply(ctx, &self.prefs);
        }
        ctx.data_mut(|data| {
            data.insert_temp(page_key, page);
            data.insert_temp(query_key, query);
        });
    }
}

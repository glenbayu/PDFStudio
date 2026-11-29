use super::*;

#[derive(Default)]
pub(super) struct SignaturePad {
    pub name: String,
    pub strokes: Vec<Vec<[f64; 2]>>,
    pub saving: bool,
}
impl SignaturePad {
    fn pixel_strokes(&self, width: f64, height: f64) -> Vec<Vec<[f64; 2]>> {
        self.strokes
            .iter()
            .filter(|stroke| stroke.len() > 1)
            .map(|stroke| {
                stroke
                    .iter()
                    .map(|p| [p[0] * width, p[1] * height])
                    .collect()
            })
            .collect()
    }
}
impl StudioApp {
    pub(super) fn signature_dialog(&mut self, ctx: &egui::Context) {
        let Some(mut pad) = self.signature_pad.take() else {
            return;
        };
        let mut open = true;
        let mut save = false;
        egui::Window::new("Draw a signature")
            .open(&mut open)
            .collapsible(false)
            .default_width(640.0)
            .anchor(egui::Align2::CENTER_CENTER, egui::Vec2::ZERO)
            .show(ctx, |ui| {
                theme::form_style(ui);
                ui.label(
                    "Draw with your mouse or pen. The saved image has a transparent background.",
                );
                ui.horizontal(|ui| {
                    ui.label("Name");
                    ui.text_edit_singleline(&mut pad.name);
                });
                let width = ui.available_width().min(600.0);
                let size = egui::vec2(width, width * 220.0 / 600.0);
                let (rect, response) = ui.allocate_exact_size(size, egui::Sense::drag());
                ui.painter().rect_filled(rect, 4, egui::Color32::WHITE);
                ui.painter().rect_stroke(
                    rect,
                    4,
                    egui::Stroke::new(1.0, egui::Color32::from_gray(190)),
                    egui::StrokeKind::Inside,
                );
                if !pad.saving {
                    let point = |pos: egui::Pos2| {
                        [
                            ((pos.x - rect.left()) / rect.width()).clamp(0.0, 1.0) as f64,
                            ((pos.y - rect.top()) / rect.height()).clamp(0.0, 1.0) as f64,
                        ]
                    };
                    if response.drag_started() {
                        if let Some(pos) = ui.input(|i| i.pointer.press_origin()) {
                            pad.strokes.push(vec![point(pos)]);
                        }
                    }
                    if response.dragged() || response.drag_stopped() {
                        if let Some(pos) = response.interact_pointer_pos() {
                            if let Some(stroke) = pad.strokes.last_mut() {
                                let p = point(pos);
                                if stroke.last().is_none_or(|last| {
                                    (last[0] - p[0]).abs() + (last[1] - p[1]).abs() > 0.001
                                }) {
                                    stroke.push(p);
                                }
                            }
                        }
                    }
                }
                for stroke in &pad.strokes {
                    for pair in stroke.windows(2) {
                        let point = |p: [f64; 2]| {
                            rect.min
                                + egui::vec2(
                                    p[0] as f32 * rect.width(),
                                    p[1] as f32 * rect.height(),
                                )
                        };
                        ui.painter().line_segment(
                            [point(pair[0]), point(pair[1])],
                            egui::Stroke::new(2.0, egui::Color32::BLACK),
                        );
                    }
                }
                ui.horizontal(|ui| {
                    if ui
                        .add_enabled(
                            !pad.saving && !pad.strokes.is_empty(),
                            egui::Button::new("Undo stroke"),
                        )
                        .clicked()
                    {
                        pad.strokes.pop();
                    }
                    if ui
                        .add_enabled(
                            !pad.saving && !pad.strokes.is_empty(),
                            egui::Button::new("Clear"),
                        )
                        .clicked()
                    {
                        pad.strokes.clear();
                    }
                    if ui
                        .add_enabled(
                            !pad.saving && pad.strokes.iter().any(|s| s.len() > 1),
                            egui::Button::new("Save to signature library"),
                        )
                        .clicked()
                    {
                        save = true;
                    }
                    if pad.saving {
                        ui.spinner();
                        ui.label("Saving signature…");
                    }
                });
            });
        if save {
            pad.saving = true;
            self.execute("save_signature",json!({"name":pad.name,"image_path":null,"strokes":pad.pixel_strokes(600.0,220.0),"width":600,"height":220}),None,false);
        }
        if open {
            self.signature_pad = Some(pad);
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn normalized_pad_points_become_backend_canvas_pixels() {
        let pad = SignaturePad {
            name: "Test".into(),
            strokes: vec![vec![[0.0, 0.0], [0.5, 1.0]], vec![[0.2, 0.3]]],
            saving: false,
        };
        assert_eq!(
            pad.pixel_strokes(600.0, 220.0),
            vec![vec![[0.0, 0.0], [300.0, 220.0]]]
        );
    }
}

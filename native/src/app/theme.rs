use super::model::Preferences;
use eframe::egui::{
    self, Color32, FontData, FontDefinitions, FontFamily, FontId, RichText, Stroke, TextStyle,
};

pub const BLUE: Color32 = Color32::from_rgb(20, 100, 220);
pub const CANVAS: Color32 = Color32::from_rgb(231, 233, 237);
pub fn install(ctx: &egui::Context, prefs: &Preferences) {
    let mut fonts = FontDefinitions::default();
    fonts.font_data.insert(
        "Inter".into(),
        FontData::from_static(include_bytes!("../../assets/fonts/Inter-Regular.ttf")).into(),
    );
    fonts
        .families
        .entry(FontFamily::Proportional)
        .or_default()
        .insert(0, "Inter".into());
    for (name, bytes) in [
        (
            "medium",
            include_bytes!("../../assets/fonts/Inter-Medium.ttf").as_slice(),
        ),
        (
            "semibold",
            include_bytes!("../../assets/fonts/Inter-SemiBold.ttf").as_slice(),
        ),
    ] {
        fonts
            .font_data
            .insert(name.into(), FontData::from_static(bytes).into());
        let mut stack = fonts.families[&FontFamily::Proportional].clone();
        stack.insert(0, name.into());
        fonts.families.insert(FontFamily::Name(name.into()), stack);
    }
    fonts.font_data.insert(
        "JetBrainsMono".into(),
        FontData::from_static(include_bytes!(
            "../../assets/fonts/JetBrainsMono-Regular.ttf"
        ))
        .into(),
    );
    fonts
        .families
        .entry(FontFamily::Monospace)
        .or_default()
        .insert(0, "JetBrainsMono".into());
    ctx.set_fonts(fonts);
    egui_extras::install_image_loaders(ctx);
    ctx.all_styles_mut(|s| {
        s.text_styles
            .insert(TextStyle::Body, FontId::proportional(13.0));
        s.text_styles.insert(
            TextStyle::Button,
            FontId::new(13.0, FontFamily::Name("medium".into())),
        );
        s.text_styles
            .insert(TextStyle::Small, FontId::proportional(11.0));
        s.text_styles.insert(
            TextStyle::Heading,
            FontId::new(20.0, FontFamily::Name("semibold".into())),
        );
        s.spacing.item_spacing = egui::vec2(8.0, 6.0);
        s.spacing.button_padding = egui::vec2(10.0, 7.0);
        s.visuals.selection.bg_fill = BLUE.linear_multiply(0.2);
        s.visuals.selection.stroke = Stroke::new(1.0, BLUE);
        s.visuals.widgets.inactive.weak_bg_fill = Color32::TRANSPARENT;
        s.visuals.widgets.inactive.bg_stroke = Stroke::NONE;
    });
    ctx.style_mut_of(egui::Theme::Light, |s| {
        s.visuals.panel_fill = Color32::from_rgb(250, 250, 251);
        s.visuals.window_fill = Color32::WHITE;
        s.visuals.extreme_bg_color = Color32::WHITE;
        s.visuals.faint_bg_color = Color32::from_rgb(242, 243, 246);
        s.visuals.widgets.noninteractive.bg_stroke =
            Stroke::new(1.0, Color32::from_rgb(220, 223, 228));
        s.visuals.widgets.inactive.bg_fill = Color32::from_rgb(246, 247, 249);
        s.visuals.widgets.hovered.bg_fill = Color32::from_rgb(232, 239, 250);
        s.visuals.widgets.hovered.weak_bg_fill = Color32::from_rgb(232, 236, 242);
        s.visuals.widgets.active.weak_bg_fill = Color32::from_rgb(220, 228, 239);
    });
    apply(ctx, prefs);
}
pub fn apply(ctx: &egui::Context, prefs: &Preferences) {
    ctx.set_theme(match prefs.theme.as_str() {
        "dark" => egui::ThemePreference::Dark,
        "light" => egui::ThemePreference::Light,
        _ => egui::ThemePreference::System,
    });
    ctx.set_zoom_factor(prefs.scale);
}
pub fn form_style(ui: &mut egui::Ui) {
    let border = ui.visuals().widgets.noninteractive.bg_stroke;
    ui.visuals_mut().widgets.inactive.bg_stroke = border;
}

pub fn group_color(group: &str) -> Color32 {
    match group {
        "Edit" | "blue" => Color32::from_rgb(40, 111, 211),
        "Pages" | "Forms" | "purple" => Color32::from_rgb(122, 74, 207),
        "Comments" | "amber" => Color32::from_rgb(216, 144, 24),
        "Sign" | "teal" => Color32::from_rgb(31, 145, 133),
        "Export" | "green" => Color32::from_rgb(36, 151, 111),
        "red" => Color32::from_rgb(211, 64, 70),
        "Transfer" => Color32::from_rgb(213, 91, 52),
        _ => Color32::from_rgb(70, 120, 190),
    }
}
pub fn icon(name: &str, color: Color32) -> egui::Image<'static> {
    let source = match name {
        "house" => egui::include_image!("../../assets/icons/house.svg"),
        "search" => egui::include_image!("../../assets/icons/search.svg"),
        "save" => egui::include_image!("../../assets/icons/save.svg"),
        "hand" => egui::include_image!("../../assets/icons/hand.svg"),
        "mouse-pointer-2" => egui::include_image!("../../assets/icons/mouse-pointer-2.svg"),
        "pencil" | "file-pen-line" => egui::include_image!("../../assets/icons/file-pen-line.svg"),
        "file-output" => egui::include_image!("../../assets/icons/file-output.svg"),
        "file-plus" | "file-plus-2" => egui::include_image!("../../assets/icons/file-plus-2.svg"),
        "copy-plus" => egui::include_image!("../../assets/icons/copy-plus.svg"),
        "file-scan" => egui::include_image!("../../assets/icons/file-scan.svg"),
        "squares-subtract" => egui::include_image!("../../assets/icons/squares-subtract.svg"),
        "badge-check" => egui::include_image!("../../assets/icons/badge-check.svg"),
        "stamp" => egui::include_image!("../../assets/icons/stamp.svg"),
        "scan-text" => egui::include_image!("../../assets/icons/scan-text.svg"),
        "signature" => egui::include_image!("../../assets/icons/signature.svg"),
        "highlighter" => egui::include_image!("../../assets/icons/highlighter.svg"),
        "sticky-note" => egui::include_image!("../../assets/icons/sticky-note.svg"),
        "pen-line" => egui::include_image!("../../assets/icons/pen-line.svg"),
        "type" => egui::include_image!("../../assets/icons/type.svg"),
        "printer" => egui::include_image!("../../assets/icons/printer.svg"),
        "files" => egui::include_image!("../../assets/icons/files.svg"),
        "file-down" => egui::include_image!("../../assets/icons/file-down.svg"),
        "file-lock-2" => egui::include_image!("../../assets/icons/file-lock-2.svg"),
        "clipboard-paste" => egui::include_image!("../../assets/icons/clipboard-paste.svg"),
        "settings-2" => egui::include_image!("../../assets/icons/settings-2.svg"),
        "text-select" => egui::include_image!("../../assets/icons/text-select.svg"),
        "image-plus" => egui::include_image!("../../assets/icons/image-plus.svg"),
        "paperclip" => egui::include_image!("../../assets/icons/paperclip.svg"),
        "list-checks" => egui::include_image!("../../assets/icons/list-checks.svg"),
        "book-open" => egui::include_image!("../../assets/icons/book-open.svg"),
        "file-search" => egui::include_image!("../../assets/icons/file-search.svg"),
        "trash-2" => egui::include_image!("../../assets/icons/trash-2.svg"),
        "replace" => egui::include_image!("../../assets/icons/replace.svg"),
        "columns-2" => egui::include_image!("../../assets/icons/columns-2.svg"),
        _ => egui::include_image!("../../assets/icons/file-text.svg"),
    };
    egui::Image::new(source)
        .fit_to_exact_size(egui::vec2(20.0, 20.0))
        .tint(color)
}
pub fn icon_button(ui: &mut egui::Ui, name: &str, label: &str, selected: bool) -> egui::Response {
    ui.add(
        egui::Button::image(icon(
            name,
            if selected {
                BLUE
            } else {
                ui.visuals().text_color()
            },
        ))
        .selected(selected)
        .frame(selected)
        .min_size(egui::vec2(34.0, 34.0)),
    )
    .on_hover_text(label)
}
pub fn tool_row(
    ui: &mut egui::Ui,
    name: &str,
    label: &str,
    group: &str,
    selected: bool,
) -> egui::Response {
    ui.add(
        egui::Button::image_and_text(
            icon(name, group_color(group)),
            RichText::new(label).size(13.0),
        )
        .selected(selected)
        .frame(selected)
        .min_size(egui::vec2(ui.available_width(), 30.0)),
    )
}

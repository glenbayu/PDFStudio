use super::*;
use egui::Key;

#[derive(Clone, Copy)]
enum Mod {
    None,
    Shift,
    Command,
    ShiftCommand,
}
pub(super) struct NativeCommand {
    pub id: &'static str,
    pub label: &'static str,
    pub group: &'static str,
    pub needs_document: bool,
    keys: &'static [Key],
    modifiers: Mod,
    pub shortcut: &'static str,
    text_safe: bool,
}
macro_rules! command {
    ($id:literal,$label:literal,$group:literal,$doc:literal,$keys:expr,$mods:ident,$shortcut:literal,$safe:literal) => {
        NativeCommand {
            id: $id,
            label: $label,
            group: $group,
            needs_document: $doc,
            keys: $keys,
            modifiers: Mod::$mods,
            shortcut: $shortcut,
            text_safe: $safe,
        }
    };
}
pub(super) static COMMANDS: &[NativeCommand] = &[
    command!(
        "ui.edit_pdf",
        "Edit a PDF",
        "Edit",
        true,
        &[],
        None,
        "",
        true
    ),
    command!(
        "ui.export_pdf",
        "Export a PDF",
        "Export",
        true,
        &[],
        None,
        "",
        true
    ),
    command!(
        "ui.fill_sign",
        "Fill & Sign",
        "Sign",
        true,
        &[],
        None,
        "",
        true
    ),
    command!(
        "ui.open",
        "Open PDF…",
        "File",
        false,
        &[Key::O],
        Command,
        "Ctrl+O",
        true
    ),
    command!(
        "ui.new",
        "New PDF",
        "File",
        false,
        &[Key::N],
        Command,
        "Ctrl+N",
        true
    ),
    command!(
        "save",
        "Save",
        "File",
        true,
        &[Key::S],
        Command,
        "Ctrl+S",
        true
    ),
    command!(
        "save_as",
        "Save as…",
        "File",
        true,
        &[Key::S],
        ShiftCommand,
        "Ctrl+Shift+S",
        true
    ),
    command!(
        "print",
        "Print…",
        "File",
        true,
        &[Key::P],
        Command,
        "Ctrl+P",
        true
    ),
    command!(
        "ui.close_document",
        "Close document",
        "File",
        true,
        &[Key::W],
        Command,
        "Ctrl+W",
        true
    ),
    command!(
        "undo",
        "Undo",
        "Edit",
        true,
        &[Key::Z],
        Command,
        "Ctrl+Z",
        false
    ),
    command!(
        "redo",
        "Redo",
        "Edit",
        true,
        &[Key::Z],
        ShiftCommand,
        "Ctrl+Shift+Z",
        false
    ),
    command!(
        "redo",
        "Redo",
        "Edit",
        true,
        &[Key::Y],
        Command,
        "Ctrl+Y",
        false
    ),
    command!(
        "ui.copy",
        "Copy selected text",
        "Edit",
        true,
        &[Key::C],
        Command,
        "Ctrl+C",
        false
    ),
    command!(
        "ui.palette",
        "Find tools and commands",
        "View",
        false,
        &[Key::K],
        Command,
        "Ctrl+K",
        true
    ),
    command!(
        "ui.preferences",
        "Preferences…",
        "View",
        false,
        &[Key::Comma],
        Command,
        "Ctrl+,",
        true
    ),
    command!(
        "ui.shortcuts",
        "Keyboard shortcuts",
        "Help",
        false,
        &[Key::F1],
        None,
        "F1",
        true
    ),
    command!(
        "ui.page_next",
        "Next page",
        "View",
        true,
        &[Key::PageDown, Key::ArrowRight],
        None,
        "PageDown / Right",
        false
    ),
    command!(
        "ui.page_previous",
        "Previous page",
        "View",
        true,
        &[Key::PageUp, Key::ArrowLeft],
        None,
        "PageUp / Left",
        false
    ),
    command!(
        "ui.page_first",
        "First page",
        "View",
        true,
        &[Key::Home],
        None,
        "Home",
        false
    ),
    command!(
        "ui.page_last",
        "Last page",
        "View",
        true,
        &[Key::End],
        None,
        "End",
        false
    ),
    command!(
        "ui.hand",
        "Hand / pan",
        "View",
        true,
        &[Key::H],
        None,
        "H",
        false
    ),
    command!(
        "ui.select",
        "Select text and annotations",
        "View",
        true,
        &[Key::V],
        None,
        "V",
        false
    ),
    command!(
        "ui.search",
        "Find in document",
        "View",
        true,
        &[Key::F],
        Command,
        "Ctrl+F",
        true
    ),
    command!(
        "ui.fit_width",
        "Fit page width",
        "View",
        true,
        &[Key::Num0],
        Command,
        "Ctrl+0",
        false
    ),
    command!(
        "ui.zoom_actual",
        "Actual size (100%)",
        "View",
        true,
        &[],
        None,
        "",
        false
    ),
    command!("ui.zoom_in", "Zoom in", "View", true, &[], None, "", false),
    command!(
        "ui.zoom_out",
        "Zoom out",
        "View",
        true,
        &[],
        None,
        "",
        false
    ),
    command!(
        "ui.reading.normal",
        "Normal reading colors",
        "View",
        true,
        &[],
        None,
        "",
        false
    ),
    command!(
        "ui.reading.night",
        "Night reading colors",
        "View",
        true,
        &[],
        None,
        "",
        false
    ),
    command!(
        "ui.reading.sepia",
        "Sepia reading colors",
        "View",
        true,
        &[],
        None,
        "",
        false
    ),
    command!(
        "ui.organize",
        "Organize pages",
        "Pages",
        true,
        &[],
        None,
        "",
        false
    ),
    command!(
        "ui.signature.draw",
        "Draw a signature…",
        "Sign",
        false,
        &[],
        None,
        "",
        true
    ),
    command!(
        "ui.reload",
        "Reload from disk",
        "File",
        true,
        &[],
        None,
        "",
        true
    ),
];
static EDITOR_COMMANDS: &[NativeCommand] = &[
    command!(
        "text.commit",
        "Apply inline text",
        "Inline editor",
        true,
        &[Key::Enter],
        None,
        "Enter",
        true
    ),
    command!(
        "text.newline",
        "Insert inline line break",
        "Inline editor",
        true,
        &[Key::Enter],
        Shift,
        "Shift+Enter",
        true
    ),
    command!(
        "text.cancel",
        "Cancel inline edit",
        "Inline editor",
        true,
        &[Key::Escape],
        None,
        "Esc",
        true
    ),
    command!(
        "text.bold",
        "Bold selected inline text / typing style",
        "Inline editor",
        true,
        &[Key::B],
        Command,
        "Ctrl+B",
        true
    ),
    command!(
        "text.italic",
        "Italic selected inline text / typing style",
        "Inline editor",
        true,
        &[Key::I],
        Command,
        "Ctrl+I",
        true
    ),
];
fn modifiers(value: Mod) -> egui::Modifiers {
    match value {
        Mod::None => egui::Modifiers::NONE,
        Mod::Shift => egui::Modifiers::SHIFT,
        Mod::Command => egui::Modifiers::COMMAND,
        Mod::ShiftCommand => egui::Modifiers::COMMAND | egui::Modifiers::SHIFT,
    }
}
pub(super) fn editor_shortcut(id: &str) -> Option<egui::KeyboardShortcut> {
    EDITOR_COMMANDS.iter().find(|c| c.id == id).and_then(|c| {
        c.keys
            .first()
            .map(|key| egui::KeyboardShortcut::new(modifiers(c.modifiers), *key))
    })
}
pub(super) fn consume_editor(ctx: &egui::Context, id: &str) -> bool {
    EDITOR_COMMANDS
        .iter()
        .find(|c| c.id == id)
        .is_some_and(|command| {
            command
                .keys
                .iter()
                .any(|key| ctx.input_mut(|i| i.consume_key(modifiers(command.modifiers), *key)))
        })
}
pub(super) fn palette_step(index: usize, count: usize, up: bool, down: bool) -> usize {
    if count == 0 {
        return 0;
    }
    let mut next = index.min(count - 1);
    if up {
        next = if next == 0 { count - 1 } else { next - 1 };
    }
    if down {
        next = (next + 1) % count;
    }
    next
}
pub(super) struct CommandInfo<'a> {
    pub id: &'a str,
    pub label: &'a str,
    pub group: &'a str,
    pub needs_document: bool,
    pub shortcut: &'static str,
}
impl StudioApp {
    pub(super) fn command_entries(&self) -> impl Iterator<Item = CommandInfo<'_>> {
        COMMANDS
            .iter()
            .filter(|c| c.id.starts_with("ui."))
            .map(|c| CommandInfo {
                id: c.id,
                label: c.label,
                group: c.group,
                needs_document: c.needs_document,
                shortcut: c.shortcut,
            })
            .chain(self.catalog.iter().map(|c| {
                CommandInfo {
                    id: &c.id,
                    label: &c.label,
                    group: &c.group,
                    needs_document: c.needs_document,
                    shortcut: COMMANDS
                        .iter()
                        .find(|n| n.id == c.id)
                        .map_or("", |n| n.shortcut),
                }
            }))
    }
    pub(super) fn disabled_reason(&self, id: &str, needs_document: bool) -> Option<&'static str> {
        if !self.ready
            && (!id.starts_with("ui.")
                || matches!(id, "ui.open" | "ui.new" | "ui.reload" | "ui.signature.draw"))
        {
            return Some("PDF engine is not available");
        }
        if needs_document && self.current().is_none() {
            return Some("Open a PDF first");
        }
        match id {
            "undo" if self.current().is_some_and(|d| !d.info.can_undo) => Some("Nothing to undo"),
            "redo" if self.current().is_some_and(|d| !d.info.can_redo) => Some("Nothing to redo"),
            "plan_template_fill" if self.transfer.items.is_empty() => {
                Some("Scan a source page first")
            }
            "apply_placements" if self.transfer.placements.is_empty() => {
                Some("Preview a matched template first")
            }
            "ui.reload" if self.current().is_some_and(|d| d.info.path.is_none()) => {
                Some("Save this document before reloading")
            }
            "ui.reload" if self.current().is_some_and(|d| d.external_missing) => {
                Some("The original PDF is no longer available")
            }
            _ => None,
        }
    }
    pub(super) fn dispatch_shortcuts(&mut self, ctx: &egui::Context) {
        if self.dialog.is_some()
            || self.password.is_some()
            || self.confirmation.is_some()
            || self.preferences_open
            || self.palette_open
            || self.signature_pad.is_some()
            || self.shortcut_help_open
        {
            return;
        }
        let text = ctx.text_edit_focused() || self.edit_text.is_some();
        let mut chosen = None;
        for command in COMMANDS {
            if text && !command.text_safe {
                continue;
            }
            let modifiers = modifiers(command.modifiers);
            if command
                .keys
                .iter()
                .any(|key| ctx.input_mut(|i| i.consume_key(modifiers, *key)))
            {
                if self
                    .disabled_reason(command.id, command.needs_document)
                    .is_none()
                {
                    chosen = Some(command.id);
                }
                break;
            }
        }
        if let Some(id) = chosen {
            self.launch(id);
        }
        if !text && ctx.input(|i| i.events.iter().any(|e| matches!(e, egui::Event::Copy))) {
            self.copy_selection(ctx);
        }
        if !text && ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::Delete)) {
            if let Some(view) = self.current() {
                if let Some(annotation) = &view.annotation {
                    self.execute(
                        "delete_annotation",
                        json!({"page":view.page,"xref":annotation["xref"]}),
                        self.active,
                        false,
                    );
                }
            }
        }
        if !text && ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::Escape)) {
            self.tool = Tool::Select;
            self.gesture = None;
            if let Some(view) = self.current_mut() {
                view.annotation = None;
            }
        }
    }
    pub(super) fn native_command(&mut self, id: &str) -> bool {
        if !id.starts_with("ui.") {
            return false;
        }
        if let Some(command) = COMMANDS.iter().find(|c| c.id == id) {
            if let Some(reason) = self.disabled_reason(id, command.needs_document) {
                self.status = reason.into();
                return true;
            }
        }
        let ctx = self.ctx.clone();
        match id {
            "ui.open" => self.open_dialog(&ctx),
            "ui.new" => self.request("new", json!({}), Pending::New),
            "ui.edit_pdf" => self.activate_mode("Edit"),
            "ui.export_pdf" => self.activate_mode("Convert"),
            "ui.fill_sign" => {
                self.activate_mode("E-Sign");
                self.inspector = Some("Forms".into());
            }
            "ui.preferences" => self.preferences_open = true,
            "ui.palette" => {
                self.palette_open = true;
                self.palette_index = 0;
            }
            "ui.shortcuts" => self.shortcut_help_open = true,
            "ui.close_document" => {
                if let Some(doc) = self.active {
                    self.close_document(doc, false);
                }
            }
            "ui.copy" => self.copy_selection(&ctx),
            "ui.search" => {
                self.inspector = Some("Search".into());
                self.search_focus = true;
            }
            "ui.hand" => self.tool = Tool::Hand,
            "ui.select" => self.tool = Tool::Select,
            "ui.page_next" => {
                if let Some(d) = self.current() {
                    self.navigate(d.page + 1);
                }
            }
            "ui.page_previous" => {
                if let Some(d) = self.current() {
                    self.navigate(d.page.saturating_sub(1));
                }
            }
            "ui.page_first" => self.navigate(0),
            "ui.page_last" => {
                if let Some(d) = self.current() {
                    self.navigate(d.info.pages.len().saturating_sub(1));
                }
            }
            "ui.fit_width" => {
                if let Some(d) = self.current_mut() {
                    d.fit_width = true;
                }
            }
            "ui.zoom_actual" => {
                if let Some(d) = self.current_mut() {
                    d.fit_width = false;
                    d.zoom = 1.0;
                }
            }
            "ui.zoom_in" => {
                if let Some(d) = self.current_mut() {
                    d.fit_width = false;
                    d.zoom = (d.zoom * 1.2).min(6.0);
                }
            }
            "ui.zoom_out" => {
                if let Some(d) = self.current_mut() {
                    d.fit_width = false;
                    d.zoom = (d.zoom / 1.2).max(0.1);
                }
            }
            "ui.reading.normal" => {
                if let Some(d) = self.current_mut() {
                    d.reading_mode = ReadingMode::Normal;
                }
            }
            "ui.reading.night" => {
                if let Some(d) = self.current_mut() {
                    d.reading_mode = ReadingMode::Night;
                }
            }
            "ui.reading.sepia" => {
                if let Some(d) = self.current_mut() {
                    d.reading_mode = ReadingMode::Sepia;
                }
            }
            "ui.organize" => {
                if let Some(d) = self.current_mut() {
                    d.grid = !d.grid;
                }
            }
            "ui.signature.draw" => self.signature_pad = Some(signature::SignaturePad::default()),
            "ui.reload" => {
                if let Some(id) = self.active {
                    self.request_reload(id);
                }
            }
            _ => self.error = Some(format!("Unknown native command: {id}")),
        }
        true
    }
    pub(super) fn shortcut_help(&mut self, ctx: &egui::Context) {
        let mut open = true;
        if ctx.input_mut(|i| i.consume_key(egui::Modifiers::NONE, Key::Escape)) {
            self.shortcut_help_open = false;
            return;
        }
        egui::Window::new("Keyboard shortcuts")
            .open(&mut open)
            .default_width(520.0)
            .show(ctx, |ui| {
                egui::ScrollArea::vertical()
                    .max_height(560.0)
                    .show(ui, |ui| {
                        egui::Grid::new("shortcut-list")
                            .striped(true)
                            .show(ui, |ui| {
                                for command in COMMANDS
                                    .iter()
                                    .chain(EDITOR_COMMANDS.iter())
                                    .filter(|c| !c.shortcut.is_empty())
                                {
                                    ui.label(command.label);
                                    ui.strong(command.shortcut);
                                    ui.end_row();
                                }
                            });
                    });
            });
        self.shortcut_help_open = open;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn keyboard_palette_selection_wraps_and_handles_empty_results() {
        assert_eq!(palette_step(0, 0, true, false), 0);
        assert_eq!(palette_step(0, 3, true, false), 2);
        assert_eq!(palette_step(2, 3, false, true), 0);
        assert_eq!(palette_step(50, 2, false, false), 1);
    }
}

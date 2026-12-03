mod canvas;
mod chrome;
mod commands;
mod dialogs;
mod editor;
mod geometry;
mod links;
mod model;
mod panels;
mod preferences;
mod reading;
mod selection;
mod signature;
mod text;
mod theme;
mod transfer;
mod workspace;
use links::allowed_external_uri;
use text::restyle_text;
use transfer::TransferState;

use crate::bridge::Backend;
use eframe::egui;
use model::*;
use serde_json::{Value, json};
use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::mpsc::{self, Receiver, Sender};
use std::time::{Duration, Instant};

enum LocalEvent {
    OpenFiles(Vec<String>),
    Picked {
        operation: String,
        key: String,
        path: String,
    },
    Decoded(RenderKey, Result<egui::ColorImage, String>),
    Screenshot(Result<String, String>),
}

pub struct StudioApp {
    backend: Option<Backend>,
    pending: HashMap<u64, Pending>,
    catalog: Vec<OperationSpec>,
    docs: Vec<DocumentView>,
    active: Option<u64>,
    prefs: Preferences,
    ctx: egui::Context,
    initial_paths: VecDeque<String>,
    recovery_queue: VecDeque<String>,
    ready: bool,
    error: Option<String>,
    status: String,
    dialog: Option<OperationDialog>,
    password: Option<PasswordDialog>,
    confirmation: Option<Confirmation>,
    result: Option<(String, Value)>,
    preferences_open: bool,
    palette_open: bool,
    palette_query: String,
    palette_index: usize,
    shortcut_help_open: bool,
    mode: String,
    tools_query: String,
    inspector: Option<String>,
    tool: Tool,
    search_query: String,
    search_focus: bool,
    match_case: bool,
    whole_word: bool,
    transfer: TransferState,
    gesture: Option<Gesture>,
    edit_text: Option<editor::TextEditor>,
    rendered: HashMap<RenderKey, RenderedPage>,
    rendering: HashSet<RenderKey>,
    frame_number: u64,
    local_tx: Sender<LocalEvent>,
    local_rx: Receiver<LocalEvent>,
    decode_tx: Sender<(RenderKey, String)>,
    last_autosave: Instant,
    last_external_check: Instant,
    closing: bool,
    close_allowed: bool,
    smoke_path: Option<String>,
    smoke_requested: bool,
    smoke_drawn: bool,
    smoke_saved: bool,
    smoke_started: Instant,
    signatures: Vec<Value>,
    recovery: Vec<Value>,
    drag_page: Option<usize>,
    signature_pad: Option<signature::SignaturePad>,
    image_drops: Vec<String>,
    quick_anchor: Option<f32>,
}

impl StudioApp {
    pub fn new(cc: &eframe::CreationContext<'_>, initial_paths: Vec<String>) -> Self {
        let prefs: Preferences = cc
            .storage
            .and_then(|s| eframe::get_value(s, "studio.preferences"))
            .unwrap_or_default();
        theme::install(&cc.egui_ctx, &prefs);
        let (local_tx, local_rx) = mpsc::channel();
        let (decode_tx, decode_rx) = mpsc::channel::<(RenderKey, String)>();
        let events = local_tx.clone();
        let ctx = cc.egui_ctx.clone();
        std::thread::Builder::new()
            .name("PDF image decoding".into())
            .spawn(move || {
                while let Ok((key, path)) = decode_rx.recv() {
                    let image = image::open(path)
                        .map(|i| {
                            let mut rgba = i.into_rgba8();
                            reading::transform(&mut rgba, key.mode);
                            egui::ColorImage::from_rgba_unmultiplied(
                                [rgba.width() as usize, rgba.height() as usize],
                                rgba.as_raw(),
                            )
                        })
                        .map_err(|e| e.to_string());
                    if events.send(LocalEvent::Decoded(key, image)).is_err() {
                        break;
                    }
                    ctx.request_repaint();
                }
            })
            .expect("create image decoder");
        let (backend, error) = match Backend::spawn(cc.egui_ctx.clone()) {
            Ok(b) => (Some(b), None),
            Err(e) => (None, Some(e)),
        };
        let mut paths: VecDeque<String> = initial_paths.into();
        if paths.is_empty() && prefs.remember_session {
            paths.extend(prefs.session.iter().cloned());
        }
        let smoke_path = std::env::var("PDFSTUDIO_SMOKE").ok().map(|p| {
            if p.is_empty() || p == "1" {
                "pdfstudio-smoke.png".into()
            } else {
                p
            }
        });
        let mut app = Self {
            backend,
            pending: HashMap::new(),
            catalog: Vec::new(),
            docs: Vec::new(),
            active: None,
            ctx: cc.egui_ctx.clone(),
            initial_paths: paths,
            recovery_queue: VecDeque::new(),
            ready: false,
            error,
            status: "Starting PDF engine…".into(),
            dialog: None,
            password: None,
            confirmation: None,
            result: None,
            preferences_open: false,
            palette_open: false,
            palette_query: String::new(),
            palette_index: 0,
            shortcut_help_open: false,
            mode: "All tools".into(),
            tools_query: String::new(),
            inspector: None,
            tool: Tool::Select,
            search_query: String::new(),
            search_focus: false,
            match_case: false,
            whole_word: false,
            transfer: TransferState {
                auto_next: true,
                ..Default::default()
            },
            gesture: None,
            edit_text: None,
            rendered: HashMap::new(),
            rendering: HashSet::new(),
            frame_number: 0,
            local_tx,
            local_rx,
            decode_tx,
            last_autosave: Instant::now(),
            last_external_check: Instant::now(),
            closing: false,
            close_allowed: false,
            smoke_path,
            smoke_requested: false,
            smoke_drawn: false,
            smoke_saved: false,
            smoke_started: Instant::now(),
            signatures: Vec::new(),
            recovery: Vec::new(),
            drag_page: None,
            quick_anchor: None,
            signature_pad: None,
            image_drops: Vec::new(),
            prefs,
        };
        app.request("hello", json!({}), Pending::Hello);
        app
    }
    pub fn enqueue_files(&mut self, paths: Vec<String>) {
        self.initial_paths.extend(paths);
    }
    fn current(&self) -> Option<&DocumentView> {
        self.active
            .and_then(|id| self.docs.iter().find(|d| d.info.id == id))
    }
    fn current_mut(&mut self) -> Option<&mut DocumentView> {
        self.active
            .and_then(|id| self.docs.iter_mut().find(|d| d.info.id == id))
    }
    fn request(&mut self, method: &str, params: Value, purpose: Pending) {
        if let Some(backend) = &mut self.backend {
            let id = backend.request(method, params);
            self.pending.insert(id, purpose);
        }
    }
    fn queue_render(&mut self, key: RenderKey) {
        if self.ready && self.rendering.len() < 4 && self.rendering.insert(key) {
            self.request(
                "render",
                json!({"doc":key.doc,"page":key.page,"zoom":key.scale as f64/100.0,"dpr":1.0}),
                Pending::Render(key),
            );
        }
    }
    fn wants_render(&self, key: RenderKey, ctx: &egui::Context) -> bool {
        self.docs.iter().any(|d| {
            d.info.id == key.doc
                && d.info.revision == key.revision
                && d.reading_mode == key.mode
                && key.page < d.info.pages.len()
                && key.scale
                    == if d.grid {
                        25
                    } else {
                        (d.zoom * ctx.pixels_per_point() * 100.0).round().max(10.0) as u32
                    }
        })
    }
    fn open_dialog(&self, ctx: &egui::Context) {
        let tx = self.local_tx.clone();
        let ctx = ctx.clone();
        std::thread::spawn(move || {
            if let Some(files) = rfd::FileDialog::new()
                .add_filter("PDF documents", &["pdf"])
                .pick_files()
            {
                let _ = tx.send(LocalEvent::OpenFiles(
                    files
                        .iter()
                        .map(|p| p.to_string_lossy().into_owned())
                        .collect(),
                ));
                ctx.request_repaint();
            }
        });
    }
    fn update_document(&mut self, value: Value, activate: bool) {
        match serde_json::from_value::<DocumentInfo>(value) {
            Ok(info) => {
                let id = info.id;
                if let Some(editor) = self.edit_text.as_mut().filter(|e| e.doc == id) {
                    editor.revision_changed(info.revision);
                }
                if let Some(path) = &info.path {
                    self.prefs.recent.retain(|p| p != path);
                    self.prefs.recent.insert(0, path.clone());
                    self.prefs.recent.truncate(20);
                }
                if let Some(view) = self.docs.iter_mut().find(|d| d.info.id == id) {
                    if view.info.revision != info.revision {
                        self.rendered.retain(|k, _| k.doc != id);
                        view.inspect_page = None;
                        view.annotation = None;
                        view.selection = None;
                        view.search.clear();
                        view.comments.clear();
                        view.comments_revision = None;
                    }
                    view.page = view.page.min(info.pages.len().saturating_sub(1));
                    view.info = info;
                } else {
                    self.docs.push(DocumentView::new(info, &self.prefs));
                }
                if activate {
                    self.switch_document(Some(id));
                }
            }
            Err(e) => self.error = Some(format!("Invalid document response: {e}")),
        }
    }
    fn pump(&mut self, ctx: &egui::Context) {
        while let Some(response) = self.backend.as_ref().and_then(Backend::try_recv) {
            let pending = self.pending.remove(&response.id);
            match response.result {
                Err(error) => {
                    if let Some(Pending::Render(key)) = pending {
                        self.rendering.remove(&key);
                        if !self.wants_render(key, ctx) {
                            continue;
                        }
                    }
                    if let Some(
                        Pending::TextApply { doc, serial } | Pending::TextPreview { doc, serial },
                    ) = pending.as_ref()
                    {
                        if let Some(editor) = self
                            .edit_text
                            .as_mut()
                            .filter(|e| e.doc == *doc && e.serial == *serial)
                        {
                            editor.applying = false;
                            editor.preview_pending = false;
                            editor.error = Some(error.message.clone());
                            self.status = format!("Text draft retained: {}", error.message);
                        }
                        if error.code == "backend_exited" {
                            self.ready = false;
                            self.pending.clear();
                            self.rendering.clear();
                            self.backend = None;
                        }
                        continue;
                    }
                    let protected_path = match pending.as_ref() {
                        Some(Pending::Open(path)) => Some((path.clone(), false, None, false)),
                        Some(Pending::Recover(path)) => Some((path.clone(), true, None, false)),
                        Some(Pending::Reload { doc, discard }) => self
                            .docs
                            .iter()
                            .find(|d| d.info.id == *doc)
                            .and_then(|d| d.info.path.clone())
                            .map(|path| (path, false, Some(*doc), *discard)),
                        _ => None,
                    };
                    if let Some((path, recovery, reload_doc, discard)) = protected_path {
                        if error.code == "password_required" || error.code == "password_incorrect" {
                            self.password = Some(PasswordDialog {
                                path,
                                password: String::new(),
                                error: error.message,
                                recovery,
                                reload_doc,
                                discard,
                            });
                            continue;
                        }
                    }
                    if matches!(&pending,Some(Pending::Execute{operation,..})if operation=="save_signature")
                    {
                        if let Some(pad) = &mut self.signature_pad {
                            pad.saving = false;
                        }
                    }
                    self.error = Some(error.message);
                    self.status = format!("Operation failed ({})", error.code);
                    if error.code == "backend_exited" {
                        self.ready = false;
                        self.pending.clear();
                        self.rendering.clear();
                        self.backend = None;
                    }
                }
                Ok(value) => {
                    if let Some(purpose) = pending {
                        self.handle_response(ctx, purpose, value);
                    }
                }
            }
        }
        while let Ok(event) = self.local_rx.try_recv() {
            match event {
                LocalEvent::OpenFiles(paths) => self.enqueue_files(paths),
                LocalEvent::Picked {
                    operation,
                    key,
                    path,
                } => {
                    if let Some(dialog) = &mut self.dialog {
                        if dialog.spec.id == operation {
                            dialog.args[&key] = json!(path);
                        }
                    }
                }
                LocalEvent::Decoded(key, image) => {
                    self.rendering.remove(&key);
                    if self.wants_render(key, ctx) {
                        match image {
                            Ok(image) => {
                                let texture = ctx.load_texture(
                                    format!(
                                        "page-{}-{}-{}-{}-{:?}",
                                        key.doc, key.revision, key.page, key.scale, key.mode
                                    ),
                                    image,
                                    egui::TextureOptions::LINEAR,
                                );
                                self.rendered.insert(
                                    key,
                                    RenderedPage {
                                        texture,
                                        used: self.frame_number,
                                    },
                                );
                                while self.rendered.len() > 16
                                    || self
                                        .rendered
                                        .values()
                                        .map(|p| p.texture.size()[0] * p.texture.size()[1] * 4)
                                        .sum::<usize>()
                                        > 128 * 1024 * 1024
                                {
                                    if let Some(oldest) = self
                                        .rendered
                                        .iter()
                                        .min_by_key(|(_, v)| v.used)
                                        .map(|(k, _)| *k)
                                    {
                                        self.rendered.remove(&oldest);
                                    }
                                }
                            }
                            Err(e) => {
                                self.error = Some(format!("Cannot decode rendered page: {e}"))
                            }
                        }
                    }
                }
                LocalEvent::Screenshot(result) => match result {
                    Ok(path) => {
                        self.smoke_saved = true;
                        eprintln!(
                            "PDFSTUDIO_SMOKE_OK loaded={} rendered=true screenshot={path}",
                            self.docs.len()
                        );
                        self.close_allowed = true;
                        ctx.send_viewport_cmd(egui::ViewportCommand::Close);
                    }
                    Err(e) => {
                        self.error = Some(format!("Smoke screenshot failed: {e}"));
                        eprintln!("PDFSTUDIO_SMOKE_ERROR {e}");
                    }
                },
            }
        }
        if self.ready
            && self.password.is_none()
            && !matches!(self.confirmation, Some(Confirmation::Recovery(_)))
            && !self
                .pending
                .values()
                .any(|p| matches!(p, Pending::Open(_) | Pending::Recover(_)))
        {
            if let Some(snapshot) = self.recovery_queue.pop_front() {
                self.execute(
                    "recover",
                    json!({"snapshot":snapshot,"password":""}),
                    None,
                    false,
                );
            } else if let Some(path) = self.initial_paths.pop_front() {
                self.request("open", json!({"path":path}), Pending::Open(path));
            }
        }
        if self.ready
            && self.prefs.autosave_seconds > 0
            && self.last_autosave.elapsed().as_secs() >= self.prefs.autosave_seconds
        {
            if self.docs.iter().any(|d| d.info.dirty) {
                self.request("autosave", json!({}), Pending::Autosave);
            }
            self.last_autosave = Instant::now();
        }
        self.process_image_drops();
        if self.ready
            && self.last_external_check.elapsed() >= Duration::from_secs(2)
            && self.docs.iter().any(|d| d.info.path.is_some())
            && !self
                .pending
                .values()
                .any(|p| matches!(p, Pending::ExternalChanges))
        {
            self.request("external_changes", json!({}), Pending::ExternalChanges);
            self.last_external_check = Instant::now();
        }
        if self.inspector.as_deref() == Some("Comments") {
            if let Some(view) = self.current() {
                let (doc, revision, known) =
                    (view.info.id, view.info.revision, view.comments_revision);
                if known != Some(revision)
                    && !self
                        .pending
                        .values()
                        .any(|p| matches!(p,Pending::Comments(d,r)if *d==doc&&*r==revision))
                {
                    self.request(
                        "comments",
                        json!({"doc":doc}),
                        Pending::Comments(doc, revision),
                    );
                }
            }
        }
        if let Some(view) = self.current() {
            let (id, page, revision, inspect) = (
                view.info.id,
                view.page,
                view.info.revision,
                view.inspect_page,
            );
            if inspect != Some(page)
                && !self.pending.values().any(
                    |p| matches!(p, Pending::Inspect(d,p,r) if *d==id && *p==page && *r==revision),
                )
            {
                self.request(
                    "inspect",
                    json!({"doc":id,"page":page}),
                    Pending::Inspect(id, page, revision),
                );
            }
        }
        if self.closing
            && !self.docs.iter().any(|d| self.document_unsaved(d.info.id))
            && !self
                .pending
                .values()
                .any(|p| matches!(p, Pending::Execute { .. }))
        {
            self.finish_exit(ctx);
        }
        ctx.request_repaint_after(Duration::from_secs(1));
    }
    fn handle_response(&mut self, ctx: &egui::Context, pending: Pending, value: Value) {
        match pending {
            Pending::Hello => {
                let first_hello = !self.ready;
                match serde_json::from_value(value["catalog"].clone()) {
                    Ok(catalog) => {
                        self.catalog = catalog;
                        self.ready = true;
                        self.status = "Ready".into();
                    }
                    Err(e) => {
                        self.error = Some(format!("Invalid operation catalog: {e}"));
                        return;
                    }
                }
                self.signatures = value["signatures"].as_array().cloned().unwrap_or_default();
                self.recovery = value["recovery"].as_array().cloned().unwrap_or_default();
                if first_hello && !self.recovery.is_empty() && self.smoke_path.is_none() {
                    self.confirmation = Some(Confirmation::Recovery(self.recovery.clone()));
                }
            }
            Pending::Open(_) | Pending::New => {
                self.password = None;
                self.update_document(value, true);
                self.status = "Document opened".into();
            }
            Pending::CreatedPdf(path) => {
                self.initial_paths.push_front(path);
                self.status = "PDF created; opening the new document…".into();
            }
            Pending::Recover(_) => {
                self.password = None;
                self.update_document(value["document"].clone(), true);
                self.status = "Unsaved document recovered".into();
            }
            Pending::Render(key) => {
                if self.wants_render(key, ctx)
                    && value["revision"].as_u64() == Some(key.revision)
                    && value["doc"].as_u64() == Some(key.doc)
                {
                    if let Some(path) = value["path"].as_str() {
                        let _ = self.decode_tx.send((key, path.into()));
                    } else {
                        self.rendering.remove(&key);
                        self.error = Some("Render returned no image path".into());
                    }
                } else {
                    self.rendering.remove(&key);
                }
            }
            Pending::Inspect(id, page, revision) => {
                if let Some(view) = self
                    .docs
                    .iter_mut()
                    .find(|d| d.info.id == id && d.info.revision == revision && d.page == page)
                {
                    view.inspect = value;
                    view.inspect_page = Some(page);
                }
            }
            Pending::Search(id) => {
                let may_navigate = self.guard_text_editor();
                if let Some(view) = self.docs.iter_mut().find(|d| d.info.id == id) {
                    view.search = value.as_array().cloned().unwrap_or_default();
                    view.search_index = 0;
                    if may_navigate {
                        if let Some(first) = view.search.first() {
                            view.page = first["page"].as_u64().unwrap_or(0) as usize;
                            view.selection = None;
                            view.annotation = None;
                            view.jump = true;
                        }
                    }
                }
            }
            Pending::TextAt(id, page, revision) => {
                if !value.is_null()
                    && value["revision"].as_u64() == Some(revision)
                    && self.active == Some(id)
                    && self
                        .current()
                        .is_some_and(|d| d.page == page && d.info.revision == revision)
                    && matches!(self.tool, Tool::Select | Tool::EditText)
                    && !self.closing
                    && self.confirmation.is_none()
                    && !self.pending.values().any(|p| {
                        matches!(p, Pending::Close(doc) if *doc == id)
                            || matches!(p, Pending::Shutdown)
                    })
                {
                    if !self.guard_text_editor() {
                        return;
                    }
                    if let Some(view) = self.current_mut() {
                        view.selection = None;
                        view.annotation = None;
                    }
                    let zoom = self
                        .docs
                        .iter()
                        .find(|d| d.info.id == id)
                        .map_or(1.0, |d| d.zoom);
                    self.edit_text = Some(editor::TextEditor::new(
                        id,
                        page,
                        value,
                        zoom,
                        self.frame_number,
                        ctx.clone(),
                    ));
                } else {
                    self.status =
                        "No editable text at this point. Use Add text to insert text.".into();
                }
            }
            Pending::TextPreview { doc, serial } => {
                if let Some(editor) = self
                    .edit_text
                    .as_mut()
                    .filter(|e| e.doc == doc && e.serial == serial)
                {
                    editor.preview_pending = false;
                    if self
                        .docs
                        .iter()
                        .find(|d| d.info.id == doc)
                        .map(|d| d.info.revision)
                        != editor.info["revision"].as_u64()
                    {
                        return;
                    }
                    if let Some(path) = value["path"].as_str() {
                        editor.set_preview(path.into());
                        self.status =
                            "Isolated PDF preview ready. Review it, then Apply or Cancel.".into();
                    } else {
                        editor.error =
                            Some("PDF preview returned no image; the draft is retained.".into());
                    }
                }
            }
            Pending::TextApply { doc, serial } => {
                if self
                    .edit_text
                    .as_ref()
                    .is_some_and(|e| e.doc == doc && e.serial == serial)
                {
                    self.edit_text = None;
                }
                if value["document"].is_object() {
                    self.update_document(value["document"].clone(), false);
                }
                self.status = "Text applied. Undo restores the previous PDF text.".into();
            }
            Pending::Execute {
                operation,
                doc,
                close_after,
            } => {
                if value["document"].is_object() {
                    self.update_document(value["document"].clone(), doc.is_none());
                }
                let output = value.get("value").cloned().unwrap_or(Value::Null);
                let partial_failures = self.show_failures(&operation, &output);
                match operation.as_str() {
                    "scan_transfer" => self.accept_scan(output),
                    "plan_template_fill" => {
                        if let Some(doc) = doc {
                            self.accept_plan(output, doc);
                        }
                    }
                    "apply_placements" => self.accept_applied(output),
                    "save_signature" | "delete_signature" => {
                        self.signature_pad = None;
                        if let Some(signatures) = output["signatures"].as_array() {
                            self.signatures = signatures.clone();
                        } else {
                            self.request("hello", json!({}), Pending::Hello);
                        }
                    }
                    "save" | "save_as" => {}
                    _ => {
                        if !output.is_null()
                            && (output.is_array() || output.is_object() || output.is_string())
                        {
                            self.result = Some((operation.clone(), output));
                        }
                    }
                }
                if !partial_failures
                    && !matches!(
                        operation.as_str(),
                        "scan_transfer" | "plan_template_fill" | "apply_placements"
                    )
                {
                    self.status = format!(
                        "Completed: {}",
                        self.catalog
                            .iter()
                            .find(|s| s.id == operation)
                            .map_or(operation.as_str(), |s| s.label.as_str())
                    );
                }
                if close_after {
                    if let Some(id) = doc {
                        self.close_document(id, false);
                    }
                }
            }
            Pending::Close(id) => {
                self.docs.retain(|d| d.info.id != id);
                self.rendered.retain(|k, _| k.doc != id);
                if self.active == Some(id) {
                    self.active = self.docs.last().map(|d| d.info.id);
                }
            }
            Pending::Autosave => {
                if !self.show_failures("Recovery autosave", &value) {
                    self.status = format!(
                        "Recovery snapshots saved ({})",
                        value["saved"].as_array().map_or(0, Vec::len)
                    );
                }
            }
            Pending::ExternalChanges => self.external_changes(value),
            Pending::Comments(doc, revision) => {
                if let Some(view) = self
                    .docs
                    .iter_mut()
                    .find(|d| d.info.id == doc && d.info.revision == revision)
                {
                    view.comments = value.as_array().cloned().unwrap_or_default();
                    view.comments_revision = Some(revision);
                }
            }
            Pending::Reload { doc, .. } => {
                self.password = None;
                self.update_document(value["document"].clone(), false);
                if let Some(view) = self.docs.iter_mut().find(|d| d.info.id == doc) {
                    view.external_changed = false;
                    view.external_missing = false;
                    view.external_notice = false;
                }
                self.status = "Document reloaded from disk".into();
            }
            Pending::Shutdown => {
                self.close_allowed = true;
                ctx.send_viewport_cmd(egui::ViewportCommand::Close);
            }
        }
    }
    fn execute(&mut self, operation: &str, mut args: Value, doc: Option<u64>, close_after: bool) {
        if !self.guard_text_editor() {
            return;
        }
        if operation == "reload" {
            if let Some(doc) = doc {
                let discard = args["discard"].as_bool().unwrap_or(false);
                self.request(
                    "execute",
                    json!({"doc":doc,"operation":operation,"args":args}),
                    Pending::Reload { doc, discard },
                );
            }
            return;
        }
        if matches!(operation, "create_pdf_from_images" | "combine") {
            if let Some(path) = args["out_path"].as_str().map(str::to_owned) {
                self.request(
                    "execute",
                    json!({"doc":null,"operation":operation,"args":args}),
                    Pending::CreatedPdf(path),
                );
            }
            return;
        }
        if let Some(spec) = self.catalog.iter().find(|s| s.id == operation) {
            if spec.fields.iter().any(|f| f.key == "page") && args.get("page").is_none() {
                args["page"] = json!(
                    doc.and_then(|id| self.docs.iter().find(|d| d.info.id == id))
                        .map_or(0, |d| d.page)
                );
            }
        }
        if operation == "recover" {
            if let Some(snapshot) = args["snapshot"].as_str().map(str::to_owned) {
                self.request(
                    "execute",
                    json!({"doc":null,"operation":operation,"args":args}),
                    Pending::Recover(snapshot),
                );
            }
            return;
        }
        self.request(
            "execute",
            json!({"doc":doc,"operation":operation,"args":args}),
            Pending::Execute {
                operation: operation.into(),
                doc,
                close_after,
            },
        );
    }
    pub(super) fn execute_at_revision(
        &mut self,
        operation: &str,
        args: Value,
        doc: u64,
        revision: u64,
    ) {
        if !self.guard_text_editor() {
            return;
        }
        self.request(
            "execute",
            json!({"doc":doc,"operation":operation,"args":args,"expected_revision":revision}),
            Pending::Execute {
                operation: operation.into(),
                doc: Some(doc),
                close_after: false,
            },
        );
    }
    fn launch(&mut self, operation: &str) {
        if !self.guard_text_editor() {
            return;
        }
        if self.native_command(operation) {
            return;
        }
        if operation == "reload" {
            if let Some(doc) = self.active {
                self.request_reload(doc);
            }
            return;
        }
        let Some(spec) = self.catalog.iter().find(|s| s.id == operation).cloned() else {
            self.error = Some(format!(
                "The engine did not advertise operation {operation}"
            ));
            return;
        };
        if let Some(reason) = self.disabled_reason(operation, spec.needs_document) {
            self.status = reason.into();
            return;
        }
        if spec.needs_document && self.active.is_none() {
            return;
        }
        if spec.kind == "tool" || operation == "crop_pages" {
            self.tool = Tool::Operation(spec.id);
            self.status = "Drag on the page to set the target; click for a point tool".into();
            return;
        }
        if operation == "save" && self.current().is_some_and(|d| d.info.path.is_none()) {
            self.launch("save_as");
            return;
        }
        let mut args = json!({});
        for field in &spec.fields {
            if field.key != "page" {
                args[&field.key] = field.default.clone();
            }
        }
        if let Some(view) = self.current() {
            if spec.fields.iter().any(|f| f.key == "pages") && !view.selected_pages.is_empty() {
                args["pages"] = json!(view.selected_pages.iter().copied().collect::<Vec<_>>());
            }
            if operation == "set_metadata" {
                for field in &spec.fields {
                    if let Some(value) = view.info.metadata.get(&field.key) {
                        args[&field.key] = value.clone();
                    }
                }
            }
        }
        let dialog = OperationDialog {
            spec,
            doc: self.active,
            args,
            error: String::new(),
        };
        if dialog.spec.kind == "action" || dialog.spec.fields.iter().all(|f| f.key == "page") {
            self.submit_dialog(dialog);
        } else {
            self.dialog = Some(dialog);
        }
    }
    fn submit_dialog(&mut self, dialog: OperationDialog) {
        if matches!(
            dialog.spec.id.as_str(),
            "delete_page"
                | "redact"
                | "sanitize"
                | "flatten_annotations"
                | "strip_password"
                | "delete_signature"
        ) || (dialog.spec.id == "organize_pages" && dialog.args["action"] == "delete")
        {
            self.confirmation = Some(Confirmation::Execute(dialog));
        } else {
            self.execute(&dialog.spec.id, dialog.args, dialog.doc, false);
        }
    }
    fn save_document(&mut self, id: u64, close_after: bool) {
        if !self.guard_text_editor() {
            return;
        }
        let Some(doc) = self.docs.iter().find(|d| d.info.id == id) else {
            return;
        };
        if doc.info.path.is_some() {
            self.execute("save", json!({}), Some(id), close_after);
        } else if let Some(spec) = self.catalog.iter().find(|s| s.id == "save_as").cloned() {
            let path = rfd::FileDialog::new()
                .add_filter("PDF", &["pdf"])
                .set_file_name(&doc.info.title)
                .save_file();
            if let Some(path) = path {
                let mut args = json!({});
                for f in &spec.fields {
                    args[&f.key] = f.default.clone();
                }
                if let Some(f) = spec.fields.iter().find(|f| f.kind == "save_file") {
                    args[&f.key] = json!(path.to_string_lossy());
                }
                self.execute("save_as", args, Some(id), close_after);
            } else {
                self.closing = false;
            }
        }
    }
    fn close_document(&mut self, id: u64, discard: bool) {
        if !self.guard_text_editor() {
            return;
        }
        if !discard && self.document_unsaved(id) {
            self.confirmation = Some(Confirmation::Close(id));
        } else {
            self.request(
                "close",
                json!({"doc":id,"discard":discard}),
                Pending::Close(id),
            );
        }
    }
    fn ask_exit(&mut self, ctx: &egui::Context) {
        if !self.guard_text_editor() {
            self.closing = false;
            return;
        }
        if self.docs.iter().any(|d| self.document_unsaved(d.info.id)) {
            self.confirmation = Some(Confirmation::Exit);
        } else {
            self.finish_exit(ctx);
        }
    }
    fn finish_exit(&mut self, _ctx: &egui::Context) {
        if !self.guard_text_editor() {
            self.closing = false;
            return;
        }
        if !self
            .pending
            .values()
            .any(|p| matches!(p, Pending::Shutdown))
        {
            self.request("shutdown", json!({}), Pending::Shutdown);
        }
        if self.backend.is_none() {
            self.close_allowed = true;
            _ctx.send_viewport_cmd(egui::ViewportCommand::Close);
        }
    }
    fn navigate(&mut self, page: usize) {
        if !self.guard_text_editor() {
            return;
        }
        if let Some(view) = self.current_mut() {
            view.page = page.min(view.info.pages.len().saturating_sub(1));
            view.jump = true;
            view.annotation = None;
            view.selection = None;
        }
    }
    fn search(&mut self) {
        if let Some(doc) = self.active {
            self.request("search", json!({"doc":doc,"query":self.search_query,"match_case":self.match_case,"whole_word":self.whole_word}), Pending::Search(doc));
        }
    }
    fn remember(&mut self) {
        self.prefs.session = if self.prefs.remember_session {
            self.docs
                .iter()
                .filter_map(|d| d.info.path.clone())
                .collect()
        } else {
            Vec::new()
        };
        if self.prefs.remember_views {
            for d in &self.docs {
                if let Some(path) = &d.info.path {
                    self.prefs.views.insert(
                        path.clone(),
                        SavedView {
                            page: d.page,
                            zoom: d.zoom,
                            layout: d.layout,
                            fit_width: d.fit_width,
                            reading_mode: d.reading_mode,
                        },
                    );
                }
            }
        } else {
            self.prefs.views.clear();
        }
    }
}

impl eframe::App for StudioApp {
    fn logic(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        self.pump(ctx);
    }
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let ctx = ui.ctx().clone();
        self.frame_number += 1;
        if ctx.input(|i| i.viewport().close_requested()) && !self.close_allowed {
            ctx.send_viewport_cmd(egui::ViewportCommand::CancelClose);
            self.ask_exit(&ctx);
        }
        self.dispatch_shortcuts(&ctx);
        let dropped = ctx.input(|i| {
            i.raw
                .dropped_files
                .iter()
                .map(|file| file.path().to_string_lossy().into_owned())
                .collect::<Vec<_>>()
        });
        self.handle_dropped_files(dropped);
        self.chrome(ui);
        self.side_panels(ui);
        self.finish_editor_on_workspace_change();
        self.canvas(ui);
        self.finish_editor_on_workspace_change();
        self.floating_tools(&ctx);
        self.dialogs(&ctx);
        chrome::resize_edges(&ctx);
        if self.smoke_path.is_some()
            && self.smoke_drawn
            && !self.smoke_requested
            && !ctx.will_discard()
        {
            self.smoke_requested = true;
            let path = self.smoke_path.clone().unwrap();
            let tx = self.local_tx.clone();
            let repaint = ctx.clone();
            ctx.send_viewport_cmd(egui::ViewportCommand::Screenshot(
                egui::ScreenshotCallback::new(move |image| {
                    std::thread::spawn(move || {
                        let bytes: Vec<u8> =
                            image.pixels.iter().flat_map(|p| p.to_array()).collect();
                        let result = image::save_buffer_with_format(
                            &path,
                            &bytes,
                            image.size[0] as u32,
                            image.size[1] as u32,
                            image::ColorType::Rgba8,
                            image::ImageFormat::Png,
                        )
                        .map(|_| path)
                        .map_err(|e| e.to_string());
                        let _ = tx.send(LocalEvent::Screenshot(result));
                        repaint.request_repaint();
                    });
                }),
            ));
        }
        if self.smoke_path.is_some()
            && !self.smoke_saved
            && self.smoke_started.elapsed().as_secs() > 60
            && !self.smoke_requested
        {
            self.error.get_or_insert_with(|| {
                "Smoke could not load and render a document within 60 seconds".into()
            });
        }
    }
    fn save(&mut self, storage: &mut dyn eframe::Storage) {
        self.remember();
        eframe::set_value(storage, "studio.preferences", &self.prefs);
    }
    fn auto_save_interval(&self) -> Duration {
        Duration::from_secs(20)
    }
}

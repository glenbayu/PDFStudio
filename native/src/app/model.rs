use eframe::egui;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::collections::{BTreeSet, HashMap};

#[derive(Clone, Debug, Deserialize)]
pub struct PageInfo {
    pub width: f64,
    pub height: f64,
    #[serde(default)]
    pub label: String,
}
#[derive(Clone, Debug, Deserialize)]
pub struct DocumentInfo {
    pub id: u64,
    pub path: Option<String>,
    pub title: String,
    pub revision: u64,
    pub dirty: bool,
    pub can_undo: bool,
    pub can_redo: bool,
    pub pages: Vec<PageInfo>,
    #[serde(default)]
    pub metadata: Value,
    #[serde(default)]
    pub encrypted: bool,
    #[serde(default)]
    pub has_signatures: bool,
}
#[derive(Clone, Debug, Deserialize)]
pub struct OperationSpec {
    pub id: String,
    pub label: String,
    pub group: String,
    #[serde(default)]
    pub icon: String,
    pub kind: String,
    pub needs_document: bool,
    pub mutates: bool,
    pub fields: Vec<FieldSpec>,
}
#[derive(Clone, Debug, Deserialize)]
pub struct FieldSpec {
    pub key: String,
    pub label: String,
    pub kind: String,
    #[serde(default)]
    pub default: Value,
    #[serde(default)]
    pub required: bool,
    #[serde(default)]
    pub choices: Vec<String>,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize, Default)]
pub enum PageLayout {
    #[default]
    Continuous,
    Single,
    TwoPage,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize, Default)]
pub enum ReadingMode {
    #[default]
    Normal,
    Night,
    Sepia,
}
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(default)]
pub struct Preferences {
    pub theme: String,
    pub scale: f32,
    pub layout: PageLayout,
    pub zoom: f32,
    pub fit_width: bool,
    pub tools_open: bool,
    pub tools_right: bool,
    pub panel_width: f32,
    pub inspector_width: f32,
    pub quick_tools: bool,
    pub remember_views: bool,
    pub remember_session: bool,
    pub autosave_seconds: u64,
    pub font: String,
    pub font_size: f64,
    pub annotation_color: [f32; 3],
    pub recent: Vec<String>,
    pub session: Vec<String>,
    pub views: HashMap<String, SavedView>,
    pub custom_tools: Vec<String>,
    pub quick_position: Option<[f32; 2]>,
    pub reading_mode: ReadingMode,
}
impl Default for Preferences {
    fn default() -> Self {
        Self {
            theme: "light".into(),
            reading_mode: ReadingMode::Normal,
            scale: 1.0,
            layout: PageLayout::Continuous,
            zoom: 1.0,
            fit_width: true,
            tools_open: true,
            tools_right: false,
            panel_width: 240.0,
            inspector_width: 288.0,
            quick_tools: true,
            remember_views: true,
            remember_session: true,
            autosave_seconds: 60,
            font: "Helvetica".into(),
            font_size: 12.0,
            annotation_color: [1.0, 0.82, 0.05],
            recent: Vec::new(),
            session: Vec::new(),
            views: HashMap::new(),
            custom_tools: Vec::new(),
            quick_position: None,
        }
    }
}
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct SavedView {
    pub page: usize,
    pub zoom: f32,
    pub layout: PageLayout,
    #[serde(default)]
    pub fit_width: bool,
    #[serde(default)]
    pub reading_mode: ReadingMode,
}
pub struct DocumentView {
    pub info: DocumentInfo,
    pub page: usize,
    pub zoom: f32,
    pub fit_width: bool,
    pub layout: PageLayout,
    pub scroll: egui::Vec2,
    pub jump: bool,
    pub grid: bool,
    pub selected_pages: BTreeSet<usize>,
    pub inspect: Value,
    pub inspect_page: Option<usize>,
    pub search: Vec<Value>,
    pub search_index: usize,
    pub selection: Option<[f64; 4]>,
    pub annotation: Option<Value>,
    pub annotation_original: Option<[f64; 4]>,
    pub reading_mode: ReadingMode,
    pub selection_anchor: Option<usize>,
    pub comments: Vec<Value>,
    pub comments_revision: Option<u64>,
    pub external_changed: bool,
    pub external_missing: bool,
    pub external_notice: bool,
}
impl DocumentView {
    pub fn new(info: DocumentInfo, prefs: &Preferences) -> Self {
        let saved = info
            .path
            .as_ref()
            .and_then(|p| prefs.views.get(p))
            .filter(|_| prefs.remember_views);
        Self {
            page: saved
                .map_or(0, |v| v.page)
                .min(info.pages.len().saturating_sub(1)),
            zoom: saved.map_or(prefs.zoom, |v| v.zoom),
            layout: saved.map_or(prefs.layout, |v| v.layout),
            reading_mode: saved.map_or(prefs.reading_mode, |v| v.reading_mode),
            info,
            fit_width: saved.map_or(prefs.fit_width, |v| v.fit_width),
            scroll: egui::Vec2::ZERO,
            jump: true,
            grid: false,
            selected_pages: BTreeSet::new(),
            inspect: json!({}),
            inspect_page: None,
            search: Vec::new(),
            search_index: 0,
            selection: None,
            annotation: None,
            annotation_original: None,
            selection_anchor: None,
            comments: Vec::new(),
            comments_revision: None,
            external_changed: false,
            external_missing: false,
            external_notice: false,
        }
    }
}
#[derive(Clone, Debug)]
pub enum Pending {
    Hello,
    Open(String),
    CreatedPdf(String),
    Recover(String),
    New,
    Render(RenderKey),
    Inspect(u64, usize, u64),
    Search(u64),
    Execute {
        operation: String,
        doc: Option<u64>,
        close_after: bool,
        paste_index: Option<usize>,
    },
    TextAt(u64, usize),
    Close(u64),
    Autosave,
    ExternalChanges,
    Comments(u64, u64),
    Reload {
        doc: u64,
        discard: bool,
    },
    Shutdown,
}
#[derive(Clone, Copy, Debug, Hash, Eq, PartialEq)]
pub struct RenderKey {
    pub doc: u64,
    pub revision: u64,
    pub page: usize,
    pub scale: u32,
    pub mode: ReadingMode,
}
pub struct RenderedPage {
    pub texture: egui::TextureHandle,
    pub used: u64,
}
#[derive(Clone)]
pub struct OperationDialog {
    pub spec: OperationSpec,
    pub doc: Option<u64>,
    pub args: Value,
    pub error: String,
}
#[derive(Clone)]
pub struct PasswordDialog {
    pub path: String,
    pub password: String,
    pub error: String,
    pub recovery: bool,
    pub reload_doc: Option<u64>,
    pub discard: bool,
}
#[derive(Clone)]
pub enum Confirmation {
    Close(u64),
    Exit,
    Reload(u64),
    Execute(OperationDialog),
    Link(String),
    Recovery(Vec<Value>),
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Tool {
    Select,
    Hand,
    EditText,
    Paste,
    Placement(usize),
    Signature(String),
    Operation(String),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ResizeHandle {
    NorthWest,
    North,
    NorthEast,
    East,
    SouthEast,
    South,
    SouthWest,
    West,
}
#[derive(Clone)]
pub struct Gesture {
    pub doc: u64,
    pub page: usize,
    pub start: [f64; 2],
    pub end: [f64; 2],
    pub points: Vec<[f64; 2]>,
    pub resize: Option<ResizeHandle>,
}
#[derive(Default)]
pub struct TransferState {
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
}

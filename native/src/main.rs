#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]

mod app;
mod bridge;

use eframe::egui;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::fs::{File, OpenOptions, TryLockError};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{Shutdown, SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::{
    Arc, Mutex,
    atomic::{AtomicBool, Ordering},
    mpsc,
};
use std::time::{Duration, Instant};

#[derive(Serialize, Deserialize)]
struct Endpoint {
    port: u16,
    token: String,
}

#[derive(Serialize, Deserialize)]
struct OpenFiles {
    token: String,
    paths: Vec<String>,
}

struct Instance {
    _lock: File,
    endpoint: PathBuf,
    stop: Arc<AtomicBool>,
    files: mpsc::Receiver<Vec<String>>,
    wake: Arc<Mutex<Option<egui::Context>>>,
}

enum Startup {
    Primary(Instance),
    Forwarded,
}

impl Instance {
    fn acquire(paths: &[String]) -> Result<Startup, String> {
        let folder = std::env::var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .unwrap_or_else(std::env::temp_dir)
            .join("PDFStudio");
        std::fs::create_dir_all(&folder).map_err(|e| e.to_string())?;
        let session: String = std::env::var("SESSIONNAME")
            .unwrap_or_default()
            .chars()
            .filter(char::is_ascii_alphanumeric)
            .collect();
        let endpoint_path = folder.join(format!("native-{session}.json"));
        let lock = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .truncate(false)
            .open(folder.join(format!("native-{session}.lock")))
            .map_err(|e| e.to_string())?;
        match lock.try_lock() {
            Ok(()) => {}
            Err(TryLockError::WouldBlock) => {
                let deadline = Instant::now() + Duration::from_secs(3);
                loop {
                    if let Ok(bytes) = std::fs::read(&endpoint_path)
                        && let Ok(endpoint) = serde_json::from_slice::<Endpoint>(&bytes)
                    {
                        let address = SocketAddr::from(([127, 0, 0, 1], endpoint.port));
                        if let Ok(mut stream) =
                            TcpStream::connect_timeout(&address, Duration::from_millis(250))
                        {
                            stream
                                .set_read_timeout(Some(Duration::from_secs(1)))
                                .map_err(|e| e.to_string())?;
                            stream
                                .set_write_timeout(Some(Duration::from_secs(1)))
                                .map_err(|e| e.to_string())?;
                            let request = OpenFiles {
                                token: endpoint.token,
                                paths: paths.iter().take(20).cloned().collect(),
                            };
                            serde_json::to_writer(&mut stream, &request)
                                .map_err(|e| e.to_string())?;
                            stream.write_all(b"\n").map_err(|e| e.to_string())?;
                            let _ = stream.shutdown(Shutdown::Write);
                            let mut response = [0; 3];
                            if stream.read_exact(&mut response).is_ok() && &response == b"OK\n" {
                                return Ok(Startup::Forwarded);
                            }
                        }
                    }
                    if Instant::now() >= deadline {
                        return Err("PDF Studio is already running but could not receive the files. Its window may still be starting.".into());
                    }
                    std::thread::sleep(Duration::from_millis(50));
                }
            }
            Err(error) => {
                return Err(format!(
                    "Cannot establish the single-instance lock: {error}"
                ));
            }
        }
        let listener = TcpListener::bind(("127.0.0.1", 0)).map_err(|e| e.to_string())?;
        listener.set_nonblocking(true).map_err(|e| e.to_string())?;
        let mut entropy = [0u8; 32];
        getrandom::fill(&mut entropy).map_err(|e| e.to_string())?;
        let token = entropy
            .iter()
            .fold(String::with_capacity(64), |mut text, byte| {
                use std::fmt::Write;
                let _ = write!(text, "{byte:02x}");
                text
            });
        let endpoint = Endpoint {
            port: listener.local_addr().map_err(|e| e.to_string())?.port(),
            token: token.clone(),
        };
        // LOCALAPPDATA inherits this user's Windows ACL; the endpoint contains no document data.
        let bytes = serde_json::to_vec(&endpoint).map_err(|e| e.to_string())?;
        std::fs::write(&endpoint_path, bytes).map_err(|e| e.to_string())?;
        let (send, files) = mpsc::sync_channel(32);
        let stop = Arc::new(AtomicBool::new(false));
        let stop_worker = Arc::clone(&stop);
        let wake: Arc<Mutex<Option<egui::Context>>> = Arc::new(Mutex::new(None));
        let wake_worker = Arc::clone(&wake);
        std::thread::spawn(move || {
            while !stop_worker.load(Ordering::Relaxed) {
                match listener.accept() {
                    Ok((mut stream, peer)) => {
                        if !peer.ip().is_loopback() {
                            continue;
                        }
                        let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
                        let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));
                        let mut line = String::new();
                        let read = BufReader::new((&mut stream).take(65_537)).read_line(&mut line);
                        if read.is_err() || line.len() > 65_536 {
                            continue;
                        }
                        let Ok(request) = serde_json::from_str::<OpenFiles>(&line) else {
                            continue;
                        };
                        if request.token != token || request.paths.len() > 20 {
                            continue;
                        }
                        let paths = request
                            .paths
                            .into_iter()
                            .filter(|path| {
                                let path = std::path::Path::new(path);
                                path.is_file()
                                    && path
                                        .extension()
                                        .is_some_and(|ext| ext.eq_ignore_ascii_case("pdf"))
                            })
                            .collect();
                        if send.try_send(paths).is_ok() {
                            let _ = stream.write_all(b"OK\n");
                            if let Ok(guard) = wake_worker.lock()
                                && let Some(ctx) = &*guard
                            {
                                ctx.request_repaint();
                            }
                        }
                    }
                    Err(error) if error.kind() == std::io::ErrorKind::WouldBlock => {
                        std::thread::sleep(Duration::from_millis(50))
                    }
                    Err(_) => break,
                }
            }
        });
        Ok(Startup::Primary(Self {
            _lock: lock,
            endpoint: endpoint_path,
            stop,
            files,
            wake,
        }))
    }
}

impl Drop for Instance {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Relaxed);
        let _ = std::fs::remove_file(&self.endpoint);
    }
}

struct Desktop {
    studio: app::StudioApp,
    instance: Option<Instance>,
}

impl eframe::App for Desktop {
    fn logic(&mut self, ctx: &egui::Context, frame: &mut eframe::Frame) {
        if let Some(instance) = &self.instance {
            while let Ok(paths) = instance.files.try_recv() {
                self.studio.enqueue_files(paths);
                ctx.send_viewport_cmd(egui::ViewportCommand::Minimized(false));
                ctx.send_viewport_cmd(egui::ViewportCommand::Focus);
            }
        }
        self.studio.logic(ctx, frame);
    }

    fn ui(&mut self, ui: &mut egui::Ui, frame: &mut eframe::Frame) {
        self.studio.ui(ui, frame);
    }

    fn save(&mut self, storage: &mut dyn eframe::Storage) {
        self.studio.save(storage);
    }
    fn on_exit(&mut self, gl: Option<&eframe::glow::Context>) {
        self.studio.on_exit(gl);
    }
    fn auto_save_interval(&self) -> Duration {
        self.studio.auto_save_interval()
    }
    fn clear_color(&self, visuals: &egui::Visuals) -> [f32; 4] {
        self.studio.clear_color(visuals)
    }
    fn persist_egui_memory(&self) -> bool {
        self.studio.persist_egui_memory()
    }
    fn raw_input_hook(&mut self, ctx: &egui::Context, input: &mut egui::RawInput) {
        self.studio.raw_input_hook(ctx, input);
    }
}

fn request(backend: &mut bridge::Backend, method: &str, params: Value) -> Result<Value, String> {
    let id = backend.request(method, params);
    let deadline = Instant::now() + Duration::from_secs(20);
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        let response = backend
            .recv_timeout(remaining)
            .ok_or_else(|| format!("Backend timed out for {method}"))?;
        if response.id == id || response.id == 0 {
            return response
                .result
                .map_err(|e| format!("{}: {}", e.code, e.message));
        }
    }
}

fn selftest() -> Result<(), String> {
    let mut backend = bridge::Backend::spawn(egui::Context::default())?;
    let hello = request(&mut backend, "hello", json!({}))?;
    if hello["protocol"] != 1 || !hello["catalog"].is_array() {
        return Err("Backend handshake is incompatible".into());
    }
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let bundled_sample = exe
        .parent()
        .ok_or("No executable folder")?
        .join("sample/demo.pdf");
    let sample = if bundled_sample.is_file() {
        bundled_sample
    } else {
        bridge::project_root().join("sample/demo.pdf")
    };
    let nonce = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_nanos();
    let folder = std::env::temp_dir().join(format!(
        "pdfstudio-native-selftest-{}-{nonce}",
        std::process::id()
    ));
    std::fs::create_dir(&folder).map_err(|e| e.to_string())?;
    let result = (|| {
        let input = folder.join("sample.pdf");
        std::fs::copy(sample, &input).map_err(|e| e.to_string())?;
        let document = request(&mut backend, "open", json!({"path": input}))?;
        let doc = document["id"]
            .as_u64()
            .ok_or("Open did not return a document ID")?;
        if document["pages"].as_array().is_none_or(Vec::is_empty) {
            return Err("Demo has no pages".into());
        }
        let raster = request(
            &mut backend,
            "render",
            json!({"doc":doc,"page":0,"zoom":1.0}),
        )?;
        if raster["width"].as_u64().unwrap_or(0) < 100 {
            return Err("Page rendering failed".into());
        }
        let raster_path = raster["path"].as_str().ok_or("Render returned no file")?;
        image::open(raster_path).map_err(|e| format!("Cannot decode rendered page: {e}"))?;
        let edited = request(
            &mut backend,
            "execute",
            json!({"doc":doc,"operation":"add_note","args":{"page":0,"point":[430.0,200.0],"text":"Native Rust/Python selftest"}}),
        )?;
        if edited["document"]["dirty"] != true {
            return Err("Edit did not mark document modified".into());
        }
        let output = folder.join("saved.pdf");
        request(
            &mut backend,
            "execute",
            json!({"doc":doc,"operation":"save_as","args":{"out_path":output}}),
        )?;
        if !output.is_file() {
            return Err("Save did not create output PDF".into());
        }
        let undone = request(
            &mut backend,
            "execute",
            json!({"doc":doc,"operation":"undo","args":{}}),
        )?;
        if undone["document"]["can_redo"] != true {
            return Err("Undo did not preserve document history".into());
        }
        request(&mut backend, "close", json!({"doc":doc,"discard":true}))?;
        request(&mut backend, "shutdown", json!({}))?;
        Ok(())
    })();
    drop(backend);
    let _ = std::fs::remove_dir_all(folder);
    result
}

fn run() -> Result<(), String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if args.iter().any(|arg| arg == "--selftest") {
        let result = selftest();
        let message = match &result {
            Ok(()) => {
                "SELFTEST LULUS: Rust frontend bridge, Python engine, render, edit, save, undo"
                    .into()
            }
            Err(error) => format!("SELFTEST GAGAL: {error}"),
        };
        let _ = std::fs::write(std::env::temp_dir().join("pdfstudio_selftest.txt"), message);
        return result;
    }
    if args.iter().any(|arg| arg == "--version") {
        println!("PDF Studio 2.0.1 (Rust + Python)");
        return Ok(());
    }
    let smoke =
        args.iter().any(|arg| arg == "--smoke") || std::env::var_os("PDFSTUDIO_SMOKE").is_some();
    let paths: Vec<String> = args
        .iter()
        .filter(|arg| !arg.starts_with('-'))
        .filter_map(|arg| {
            std::fs::canonicalize(arg)
                .ok()
                .map(|path| path.to_string_lossy().into_owned())
        })
        .collect();
    let instance = if smoke || std::env::var_os("PDFSTUDIO_MULTI_INSTANCE").is_some() {
        None
    } else {
        match Instance::acquire(&paths)? {
            Startup::Primary(instance) => Some(instance),
            Startup::Forwarded => return Ok(()),
        }
    };
    let image = image::load_from_memory(include_bytes!("../assets/app.png"))
        .map_err(|e| e.to_string())?
        .into_rgba8();
    let (width, height) = image.dimensions();
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_title("PDF Studio")
            .with_app_id("PDFStudio.Native")
            .with_inner_size([1280.0, 760.0])
            .with_min_inner_size([800.0, 600.0])
            .with_decorations(false)
            .with_icon(egui::IconData {
                rgba: image.into_raw(),
                width,
                height,
            }),
        renderer: eframe::Renderer::Glow,
        centered: true,
        persist_window: !smoke,
        persistence_path: std::env::var_os("PDFSTUDIO_DATA_DIR").map(PathBuf::from),
        ..Default::default()
    };
    eframe::run_native(
        "PDF Studio",
        options,
        Box::new(move |cc| {
            if let Some(instance) = &instance
                && let Ok(mut wake) = instance.wake.lock()
            {
                *wake = Some(cc.egui_ctx.clone());
            }
            let studio = app::StudioApp::new(cc, paths);
            Ok(Box::new(Desktop { studio, instance }))
        }),
    )
    .map_err(|e| e.to_string())
}

fn main() {
    if let Err(error) = run() {
        let path = std::env::temp_dir().join("pdfstudio-native-error.txt");
        let _ = std::fs::write(&path, &error);
        eprintln!("PDF Studio: {error}");
        if std::env::var_os("PDFSTUDIO_SMOKE").is_none()
            && !std::env::args().any(|arg| arg == "--selftest" || arg == "--smoke")
        {
            let _ = rfd::MessageDialog::new()
                .set_title("PDF Studio")
                .set_description(format!("{error}\n\nDiagnostic: {}", path.display()))
                .set_level(rfd::MessageLevel::Error)
                .show();
        }
        std::process::exit(1);
    }
}

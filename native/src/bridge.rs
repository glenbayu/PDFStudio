use eframe::egui;
use serde::Deserialize;
use serde_json::{Value, json};
use std::io::{BufRead, BufReader, Write};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::mpsc;
use std::time::{Duration, Instant};

#[derive(Debug, Deserialize)]
pub struct RpcError {
    pub code: String,
    pub message: String,
}

#[derive(Debug)]
pub struct Response {
    pub id: u64,
    pub result: Result<Value, RpcError>,
}

#[derive(Deserialize)]
struct WireResponse {
    id: u64,
    result: Option<Value>,
    error: Option<RpcError>,
}

pub struct Backend {
    requests: Option<mpsc::Sender<Value>>,
    replies: mpsc::Receiver<Response>,
    next_id: u64,
    process: Option<Child>,
}

pub fn project_root() -> PathBuf {
    std::env::var_os("PDFSTUDIO_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join(".."))
}

impl Backend {
    pub fn spawn(ctx: egui::Context) -> Result<Self, String> {
        let exe_dir = std::env::current_exe()
            .map_err(|e| e.to_string())?
            .parent()
            .ok_or("Application has no containing directory")?
            .to_path_buf();
        let sidecar = exe_dir.join("backend").join("PDFStudioBackend.exe");
        let root = project_root();
        let mut command = if sidecar.is_file() {
            Command::new(sidecar)
        } else {
            let python = std::env::var_os("PDFSTUDIO_PYTHON")
                .map(PathBuf::from)
                .unwrap_or_else(|| root.join(".venv").join("Scripts").join("python.exe"));
            if !python.is_file() {
                return Err(format!(
                    "Python backend not found at {}. Build the application or create its .venv first.",
                    python.display()
                ));
            }
            let backend = root.join("backend.py");
            if !backend.is_file() {
                return Err(format!("Python backend not found at {}", backend.display()));
            }
            let mut cmd = Command::new(python);
            cmd.arg("-u").arg(backend).current_dir(&root);
            cmd
        };
        command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        command.env("PYTHONIOENCODING", "utf-8");
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(0x0800_0000);
        }
        let mut child = command
            .spawn()
            .map_err(|e| format!("Cannot start Python backend: {e}"))?;
        let stdin = child.stdin.take().ok_or("Backend stdin unavailable")?;
        let stdout = child.stdout.take().ok_or("Backend stdout unavailable")?;
        let stderr = child.stderr.take().ok_or("Backend stderr unavailable")?;
        let process = Some(child);
        let (send_request, requests) = mpsc::channel::<Value>();
        let (send_reply, replies) = mpsc::channel::<Response>();
        let write_reply = send_reply.clone();
        let write_ctx = ctx.clone();
        std::thread::spawn(move || {
            let mut stdin = stdin;
            for request in requests {
                let result = serde_json::to_writer(&mut stdin, &request)
                    .map_err(std::io::Error::other)
                    .and_then(|()| stdin.write_all(b"\n"))
                    .and_then(|()| stdin.flush());
                if let Err(error) = result {
                    let _ = write_reply.send(Response {
                        id: 0,
                        result: Err(RpcError {
                            code: "backend_exited".into(),
                            message: format!("Backend connection closed: {error}"),
                        }),
                    });
                    write_ctx.request_repaint();
                    break;
                }
                if request["method"] == "shutdown" {
                    break;
                }
            }
        });
        std::thread::spawn(move || {
            let mut reader = BufReader::new(stdout);
            loop {
                let mut line = String::new();
                let response = match reader.read_line(&mut line) {
                    Ok(0) => Response {
                        id: 0,
                        result: Err(RpcError {
                            code: "backend_exited".into(),
                            message:
                                "Python backend exited. Unsaved recovery snapshots are retained."
                                    .into(),
                        }),
                    },
                    Ok(_) => match serde_json::from_str::<WireResponse>(&line) {
                        Ok(reply) => Response {
                            id: reply.id,
                            result: match reply.error {
                                Some(error) => Err(error),
                                None => Ok(reply.result.unwrap_or(Value::Null)),
                            },
                        },
                        Err(_) => Response {
                            id: 0,
                            result: Err(RpcError {
                                code: "protocol_error".into(),
                                message: "Python backend returned an invalid protocol response."
                                    .into(),
                            }),
                        },
                    },
                    Err(error) => Response {
                        id: 0,
                        result: Err(RpcError {
                            code: "backend_exited".into(),
                            message: error.to_string(),
                        }),
                    },
                };
                let terminal = response.id == 0;
                if send_reply.send(response).is_err() {
                    break;
                }
                ctx.request_repaint();
                if terminal {
                    break;
                }
            }
        });
        std::thread::spawn(move || {
            use std::fs::OpenOptions;
            let folder = std::env::var_os("LOCALAPPDATA")
                .map(PathBuf::from)
                .unwrap_or_else(std::env::temp_dir)
                .join("PDFStudio");
            let _ = std::fs::create_dir_all(&folder);
            let mut log = OpenOptions::new()
                .create(true)
                .append(true)
                .open(folder.join("backend.log"))
                .ok();
            for line in BufReader::new(stderr).lines().map_while(Result::ok) {
                if let Some(log) = &mut log {
                    let _ = writeln!(log, "{line}");
                }
            }
        });
        Ok(Self {
            requests: Some(send_request),
            replies,
            next_id: 1,
            process,
        })
    }

    pub fn request(&mut self, method: &str, params: Value) -> u64 {
        let id = self.next_id;
        self.next_id += 1;
        if let Some(sender) = &self.requests {
            let _ = sender.send(json!({"id": id, "method": method, "params": params}));
        }
        id
    }

    pub fn try_recv(&self) -> Option<Response> {
        self.replies.try_recv().ok()
    }

    pub fn recv_timeout(&self, timeout: Duration) -> Option<Response> {
        self.replies.recv_timeout(timeout).ok()
    }
}

impl Drop for Backend {
    fn drop(&mut self) {
        if let Some(sender) = self.requests.take() {
            let _ = sender.send(json!({"id": 0, "method": "shutdown", "params": {}}));
        }
        if let Some(mut child) = self.process.take() {
            std::thread::spawn(move || {
                let deadline = Instant::now() + Duration::from_secs(2);
                loop {
                    match child.try_wait() {
                        Ok(Some(_)) => break,
                        _ if Instant::now() >= deadline => {
                            let _ = child.kill();
                            let _ = child.wait();
                            break;
                        }
                        _ => std::thread::sleep(Duration::from_millis(20)),
                    }
                }
            });
        }
    }
}

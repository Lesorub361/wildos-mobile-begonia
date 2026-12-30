use std::collections::VecDeque;
use std::fs::{self, OpenOptions};
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

const RUN_DIR: &str = "/run/begonia-logd";
const SOCK_PATH: &str = "/run/begonia-logd/log.sock";
const STATUS_OUT: &str = "/run/begonia-logd/status.json";
const CRIT_LOG: &str = "/var/log/begonia-crit.log";
const CHG_ONLINE: &str = "/sys/class/power_supply/mt6360-chg.2.auto/online";
const MAX_BYTES: usize = 8 * 1024 * 1024; // 8 MB ring buffer

struct Ring {
    entries: VecDeque<String>,
    pending_crit: Vec<String>,
    bytes: usize,
    total_logged: u64,
    total_flushed: u64,
}

impl Ring {
    fn new() -> Self {
        Self {
            entries: VecDeque::new(),
            pending_crit: Vec::new(),
            bytes: 0,
            total_logged: 0,
            total_flushed: 0,
        }
    }

    fn push(&mut self, level: &str, msg: &str) {
        let ts = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let line = format!("{} [{}] {}", ts, level, msg);
        let len = line.len();
        while self.bytes + len > MAX_BYTES {
            if let Some(old) = self.entries.pop_front() {
                self.bytes = self.bytes.saturating_sub(old.len());
            } else {
                break;
            }
        }
        self.bytes += len;
        if matches!(level, "CRIT" | "ERR" | "PANIC") {
            self.pending_crit.push(line.clone());
        }
        self.entries.push_back(line);
        self.total_logged += 1;
    }

    fn flush_if_charging(&mut self) {
        if self.pending_crit.is_empty() {
            return;
        }
        let charging = fs::read_to_string(CHG_ONLINE)
            .map(|s| s.trim() == "1")
            .unwrap_or(false);
        if !charging {
            return;
        }
        if let Ok(mut f) = OpenOptions::new().create(true).append(true).open(CRIT_LOG) {
            for line in self.pending_crit.drain(..) {
                let _ = writeln!(f, "{}", line);
                self.total_flushed += 1;
            }
        }
    }

    fn status_json(&self) -> String {
        format!(
            r#"{{"entries":{},"bytes":{},"max_bytes":{},"pending_crit":{},"total_logged":{},"total_flushed":{}}}"#,
            self.entries.len(),
            self.bytes,
            MAX_BYTES,
            self.pending_crit.len(),
            self.total_logged,
            self.total_flushed
        )
    }
}

fn handle_client(stream: UnixStream, ring: Arc<Mutex<Ring>>) {
    let Ok(read_stream) = stream.try_clone() else {
        return;
    };
    let mut reader = BufReader::new(read_stream);
    let mut writer = stream;
    let mut line = String::new();
    if reader.read_line(&mut line).is_ok() {
        let trimmed = line.trim();
        let resp = if trimmed == "STATS" {
            ring.lock().unwrap().status_json()
        } else if let Some(rest) = trimmed.strip_prefix("LOG ") {
            let (lvl, msg) = rest.split_once(' ').unwrap_or(("INFO", rest));
            ring.lock().unwrap().push(lvl, msg);
            "OK".to_string()
        } else if let Some(n_str) = trimmed.strip_prefix("DUMP") {
            let n: usize = n_str.trim().parse().unwrap_or(20).min(200);
            let r = ring.lock().unwrap();
            let start = r.entries.len().saturating_sub(n);
            r.entries.iter().skip(start).cloned().collect::<Vec<_>>().join("\n")
        } else if trimmed == "FLUSH" {
            let mut r = ring.lock().unwrap();
            r.flush_if_charging();
            "OK".to_string()
        } else {
            "ERR commands: LOG <LVL> <MSG> | DUMP [N] | STATS | FLUSH".to_string()
        };
        let _ = writer.write_all(resp.as_bytes());
        let _ = writer.write_all(b"\n");
    }
}

fn main() {
    let _ = fs::create_dir_all(RUN_DIR);
    if Path::new(SOCK_PATH).exists() {
        let _ = fs::remove_file(SOCK_PATH);
    }

    let ring = Arc::new(Mutex::new(Ring::new()));
    ring.lock().unwrap().push("INFO", "begonia-logd started (8MB RAM ring)");

    let flush_ring = Arc::clone(&ring);
    thread::spawn(move || loop {
        {
            let mut r = flush_ring.lock().unwrap();
            r.flush_if_charging();
            let _ = fs::write(STATUS_OUT, r.status_json());
        }
        thread::sleep(Duration::from_secs(5));
    });

    let listener = UnixListener::bind(SOCK_PATH).expect("bind /run/begonia-logd/log.sock");
    for conn in listener.incoming().flatten() {
        let r = Arc::clone(&ring);
        thread::spawn(move || handle_client(conn, r));
    }
}

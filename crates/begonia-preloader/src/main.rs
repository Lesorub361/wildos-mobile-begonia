use std::fs::{self, File};
use std::os::unix::io::AsRawFd;
use std::time::Instant;

const RUN_DIR: &str = "/run/begonia-preloader";
const INDEX_OUT: &str = "/run/begonia-preloader/apps.idx";
const STATUS_OUT: &str = "/run/begonia-preloader/status.json";

const POSIX_FADV_WILLNEED: i32 = 3;

const HOT_PATHS: &[&str] = &[
    "/usr/libexec/wild-shell",
    "/usr/bin/wild-compositor",
    "/usr/libexec/wild-keyboard",
    "/usr/bin/wild-settings",
    "/usr/bin/wild-phone",
    "/usr/bin/wild-messages",
    "/usr/local/bin/begonia-sysmon",
    "/usr/local/bin/begonia-boost",
    "/usr/local/bin/begonia-psi-oom",
    "/usr/local/bin/begonia-daemon",
];

extern "C" {
    fn posix_fadvise(fd: i32, offset: i64, len: i64, advice: i32) -> i32;
}

fn warm_file(path: &str) -> u64 {
    let Ok(f) = File::open(path) else {
        return 0;
    };
    let len = f.metadata().map(|m| m.len()).unwrap_or(0);
    if len == 0 {
        return 0;
    }
    unsafe {
        let _ = posix_fadvise(f.as_raw_fd(), 0, len as i64, POSIX_FADV_WILLNEED);
    }
    len
}

fn build_desktop_index() -> (usize, usize) {
    let dirs = [
        "/usr/share/applications",
        "/usr/local/share/applications",
    ];
    let mut lines = Vec::new();
    let mut count = 0usize;

    for d in dirs {
        let Ok(entries) = fs::read_dir(d) else {
            continue;
        };
        for e in entries.flatten() {
            let p = e.path();
            if p.extension().and_then(|s| s.to_str()) != Some("desktop") {
                continue;
            }
            let Ok(text) = fs::read_to_string(&p) else {
                continue;
            };
            let mut name = String::new();
            let mut exec = String::new();
            let mut icon = String::new();
            let mut in_main = false;
            for l in text.lines() {
                if l.starts_with('[') {
                    in_main = l.trim() == "[Desktop Entry]";
                    continue;
                }
                if !in_main {
                    continue;
                }
                if name.is_empty() {
                    if let Some(v) = l.strip_prefix("Name=") {
                        name = v.trim().to_string();
                    }
                }
                if exec.is_empty() {
                    if let Some(v) = l.strip_prefix("Exec=") {
                        exec = v.trim().to_string();
                    }
                }
                if icon.is_empty() {
                    if let Some(v) = l.strip_prefix("Icon=") {
                        icon = v.trim().to_string();
                    }
                }
            }
            if !name.is_empty() && !exec.is_empty() {
                let id = p.file_stem().and_then(|s| s.to_str()).unwrap_or("");
                lines.push(format!("{}\t{}\t{}\t{}", id, name, exec, icon));
                count += 1;
            }
        }
    }
    lines.sort();
    let payload = lines.join("\n");
    let bytes = payload.len();
    let _ = fs::write(INDEX_OUT, payload);
    (count, bytes)
}

fn main() {
    let t0 = Instant::now();
    let _ = fs::create_dir_all(RUN_DIR);

    let (apps_indexed, index_bytes) = build_desktop_index();
    let mut warmed_files = 0usize;
    let mut warmed_bytes = 0u64;
    for path in HOT_PATHS {
        let n = warm_file(path);
        if n > 0 {
            warmed_files += 1;
            warmed_bytes += n;
        }
    }

    let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
    let status = format!(
        r#"{{"apps_indexed":{},"index_bytes":{},"warmed_files":{},"warmed_mb":{:.1},"elapsed_ms":{:.2}}}"#,
        apps_indexed,
        index_bytes,
        warmed_files,
        warmed_bytes as f64 / (1024.0 * 1024.0),
        elapsed_ms
    );
    let _ = fs::write(STATUS_OUT, &status);
    println!("{}", status);
}

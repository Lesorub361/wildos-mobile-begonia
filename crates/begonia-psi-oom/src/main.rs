use std::fs;
use std::path::Path;
use std::thread;
use std::time::{Duration, Instant};

const STATUS_DIR: &str = "/run/begonia-psi-oom";
const STATUS_TMP: &str = "/run/begonia-psi-oom/status.json.tmp";
const STATUS_OUT: &str = "/run/begonia-psi-oom/status.json";
const APP_SLICE: &str = "/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice";
const POLL_INTERVAL: Duration = Duration::from_millis(100);
const KILL_COOLDOWN: Duration = Duration::from_secs(5);

const SIGTERM: i32 = 15;
const SIGKILL: i32 = 9;

const PROTECTED_PATTERNS: &[&str] = &[
    "wild-shell",
    "wild-compositor",
    "wild-keyboard",
    "greetd",
    "sshd",
    "begonia-",
];

extern "C" {
    fn kill(pid: i32, sig: i32) -> i32;
}

fn parse_avg10(line: &str) -> f32 {
    for tok in line.split_whitespace() {
        if let Some(v) = tok.strip_prefix("avg10=") {
            return v.parse::<f32>().unwrap_or(0.0);
        }
    }
    0.0
}

fn read_psi_memory() -> (f32, f32) {
    let mut some10 = 0.0f32;
    let mut full10 = 0.0f32;
    if let Ok(content) = fs::read_to_string("/proc/pressure/memory") {
        for line in content.lines() {
            if line.starts_with("some ") {
                some10 = parse_avg10(line);
            } else if line.starts_with("full ") {
                full10 = parse_avg10(line);
            }
        }
    }
    (some10, full10)
}

fn read_mem_avail_mb() -> u64 {
    if let Ok(content) = fs::read_to_string("/proc/meminfo") {
        for line in content.lines() {
            if let Some(rest) = line.strip_prefix("MemAvailable:") {
                let kb = rest
                    .split_whitespace()
                    .next()
                    .and_then(|v| v.parse::<u64>().ok())
                    .unwrap_or(0);
                return kb / 1024;
            }
        }
    }
    0
}

fn is_protected(name: &str) -> bool {
    PROTECTED_PATTERNS.iter().any(|p| name.contains(p))
}

fn find_largest_app_scope() -> Option<(String, u64, Vec<i32>)> {
    let entries = fs::read_dir(APP_SLICE).ok()?;
    let mut best: Option<(String, u64, Vec<i32>)> = None;

    for e in entries.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !name.starts_with("app-wild-") || !name.ends_with(".scope") || is_protected(&name) {
            continue;
        }
        let mem_bytes = fs::read_to_string(e.path().join("memory.current"))
            .ok()
            .and_then(|s| s.trim().parse::<u64>().ok())
            .unwrap_or(0);
        let mem_mb = mem_bytes / (1024 * 1024);
        let pids: Vec<i32> = fs::read_to_string(e.path().join("cgroup.procs"))
            .unwrap_or_default()
            .lines()
            .filter_map(|l| l.trim().parse::<i32>().ok())
            .collect();
        if pids.is_empty() {
            continue;
        }
        if best.as_ref().map(|b| mem_mb > b.1).unwrap_or(true) {
            best = Some((name, mem_mb, pids));
        }
    }
    best
}

fn reclaim_one(hard: bool) -> Option<(String, u64)> {
    let (name, mem_mb, pids) = find_largest_app_scope()?;
    let sig = if hard { SIGKILL } else { SIGTERM };
    for pid in pids {
        unsafe {
            let _ = kill(pid, sig);
        }
    }
    Some((name, mem_mb))
}

fn write_status(some10: f32, full10: f32, avail_mb: u64, kills: u64, last_victim: &str) {
    if !Path::new(STATUS_DIR).exists() {
        return;
    }
    let json = format!(
        r#"{{"some_avg10":{:.2},"full_avg10":{:.2},"mem_avail_mb":{},"kills":{},"last_victim":"{}"}}"#,
        some10,
        full10,
        avail_mb,
        kills,
        last_victim.replace('"', "")
    );
    if fs::write(STATUS_TMP, json).is_ok() {
        let _ = fs::rename(STATUS_TMP, STATUS_OUT);
    }
}

fn main() {
    let _ = fs::create_dir_all(STATUS_DIR);
    let mut last_kill: Option<Instant> = None;
    let mut kills = 0u64;
    let mut last_victim = String::new();
    let mut tick = 0u64;

    loop {
        let (some10, full10) = read_psi_memory();
        let avail_mb = read_mem_avail_mb();

        let critical = full10 >= 10.0 || some10 >= 35.0 || avail_mb < 350;
        let emergency = full10 >= 25.0 || avail_mb < 200;

        if critical && avail_mb > 0 {
            let cooled = last_kill
                .map(|t| t.elapsed() >= KILL_COOLDOWN)
                .unwrap_or(true);
            if cooled || emergency {
                if let Some((name, mb)) = reclaim_one(emergency) {
                    kills += 1;
                    last_victim = format!("{} ({} MB)", name, mb);
                    last_kill = Some(Instant::now());
                    write_status(some10, full10, avail_mb, kills, &last_victim);
                }
            }
        }

        if tick % 10 == 0 {
            write_status(some10, full10, avail_mb, kills, &last_victim);
        }
        tick = tick.wrapping_add(1);
        thread::sleep(POLL_INTERVAL);
    }
}

use std::fs::{self, File};
use std::io::Read;
use std::path::Path;
use std::sync::{Arc, Condvar, Mutex};
use std::thread;
use std::time::{Duration, Instant};

const BIG_MASK: u64 = (1u64 << 6) | (1u64 << 7); // Cortex-A76: cpu6, cpu7
const ALL_MASK: u64 = 0xFF; // cpu0..cpu7 (A55 + A76)
const BOOST_HOLD: Duration = Duration::from_millis(1500);
const STATE_PATH: &str = "/run/begonia-boost/state";
const TARGET_COMMS: &[&str] = &["wild-compositor", "wild-shell", "wild-keyboard"];

#[repr(C)]
struct CpuSet {
    bits: [u64; 16],
}

extern "C" {
    fn sched_setaffinity(pid: i32, cpusetsize: usize, mask: *const CpuSet) -> i32;
}

fn set_affinity(pid: i32, mask_bits: u64) {
    let mut set = CpuSet { bits: [0; 16] };
    set.bits[0] = mask_bits;
    unsafe {
        let _ = sched_setaffinity(pid, std::mem::size_of::<CpuSet>(), &set);
    }
}

fn apply_boost(active: bool) {
    let mask = if active { BIG_MASK } else { ALL_MASK };
    if let Ok(entries) = fs::read_dir("/proc") {
        for e in entries.flatten() {
            let name = e.file_name();
            let s = name.to_string_lossy();
            if !s.bytes().all(|b| b.is_ascii_digit()) {
                continue;
            }
            let Ok(pid) = s.parse::<i32>() else {
                continue;
            };
            let comm_path = e.path().join("comm");
            let Ok(comm) = fs::read_to_string(&comm_path) else {
                continue;
            };
            if TARGET_COMMS.contains(&comm.trim()) {
                // Apply to all threads of the process
                let task_dir = e.path().join("task");
                if let Ok(tasks) = fs::read_dir(task_dir) {
                    for t in tasks.flatten() {
                        if let Ok(tid) = t.file_name().to_string_lossy().parse::<i32>() {
                            set_affinity(tid, mask);
                        }
                    }
                } else {
                    set_affinity(pid, mask);
                }
            }
        }
    }
    let _ = fs::write(STATE_PATH, if active { "boost\n" } else { "idle\n" });
}

fn find_touch_device() -> String {
    if let Ok(content) = fs::read_to_string("/proc/bus/input/devices") {
        let mut matched = false;
        for line in content.lines() {
            if line.starts_with("N: Name=") {
                matched = line.contains("begonia-touch-fixed")
                    || line.to_ascii_lowercase().contains("touch");
            } else if matched && line.starts_with("H: Handlers=") {
                for tok in line.split_whitespace() {
                    if tok.starts_with("event") {
                        return format!("/dev/input/{}", tok);
                    }
                }
            } else if line.trim().is_empty() {
                matched = false;
            }
        }
    }
    "/dev/input/event5".to_string()
}

fn main() {
    let _ = fs::create_dir_all("/run/begonia-boost");
    let _ = fs::write(STATE_PATH, "idle\n");

    let shared = Arc::new((Mutex::new(None::<Instant>), Condvar::new()));
    let worker_shared = Arc::clone(&shared);

    thread::spawn(move || {
        let (lock, cvar) = &*worker_shared;
        let mut boosted = false;
        loop {
            let mut guard = lock.lock().unwrap();
            match *guard {
                None => {
                    if boosted {
                        drop(guard);
                        apply_boost(false);
                        boosted = false;
                        continue;
                    }
                    guard = cvar.wait(guard).unwrap();
                    let _ = guard;
                }
                Some(deadline) => {
                    let now = Instant::now();
                    if now >= deadline {
                        *guard = None;
                        drop(guard);
                        if boosted {
                            apply_boost(false);
                            boosted = false;
                        }
                    } else {
                        if !boosted {
                            drop(guard);
                            apply_boost(true);
                            boosted = true;
                            continue;
                        }
                        let wait = deadline.saturating_duration_since(now);
                        let (g, _) = cvar.wait_timeout(guard, wait).unwrap();
                        drop(g);
                    }
                }
            }
        }
    });

    let mut buf = [0u8; 24 * 16];
    loop {
        let dev = find_touch_device();
        if !Path::new(&dev).exists() {
            thread::sleep(Duration::from_secs(2));
            continue;
        }
        let Ok(mut f) = File::open(&dev) else {
            thread::sleep(Duration::from_secs(2));
            continue;
        };
        let (lock, cvar) = &*shared;
        while let Ok(n) = f.read(&mut buf) {
            if n == 0 {
                break;
            }
            let mut guard = lock.lock().unwrap();
            *guard = Some(Instant::now() + BOOST_HOLD);
            cvar.notify_one();
        }
        thread::sleep(Duration::from_secs(1));
    }
}

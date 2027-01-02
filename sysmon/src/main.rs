use std::collections::VecDeque;
use std::fs;
use std::path::Path;
use std::thread;
use std::time::{Duration, Instant};

const STATUS_DIR: &str = "/run/begonia-sysmon";
const STATUS_TMP: &str = "/run/begonia-sysmon/status.json.tmp";
const STATUS_OUT: &str = "/run/begonia-sysmon/status.json";
const HISTORY_LEN: usize = 40;

fn read_trim(path: &str) -> Option<String> {
    fs::read_to_string(path).ok().map(|s| s.trim().to_string())
}

fn read_u64(path: &str) -> Option<u64> {
    read_trim(path)?.parse::<u64>().ok()
}

fn read_cpu_times() -> Option<(u64, u64)> {
    let content = fs::read_to_string("/proc/stat").ok()?;
    let line = content.lines().next()?;
    let vals: Vec<u64> = line
        .split_whitespace()
        .skip(1)
        .filter_map(|v| v.parse().ok())
        .collect();
    if vals.len() < 4 {
        return None;
    }
    let idle = vals[3] + vals.get(4).copied().unwrap_or(0);
    let total: u64 = vals.iter().sum();
    Some((idle, total))
}

fn read_mem_mb() -> (u64, u64, u64) {
    let mut total_kb = 0u64;
    let mut avail_kb = 0u64;
    if let Ok(content) = fs::read_to_string("/proc/meminfo") {
        for line in content.lines() {
            if let Some(rest) = line.strip_prefix("MemTotal:") {
                total_kb = rest.split_whitespace().next().and_then(|v| v.parse().ok()).unwrap_or(0);
            } else if let Some(rest) = line.strip_prefix("MemAvailable:") {
                avail_kb = rest.split_whitespace().next().and_then(|v| v.parse().ok()).unwrap_or(0);
            }
        }
    }
    let used_kb = total_kb.saturating_sub(avail_kb);
    let pct = if total_kb > 0 { used_kb * 100 / total_kb } else { 0 };
    (used_kb / 1024, total_kb / 1024, pct)
}

fn read_gpu() -> (u64, u64, u64) {
    let max = read_u64("/sys/class/devfreq/13040000.gpu/max_freq").unwrap_or(900_000_000);
    let status = read_trim("/sys/devices/platform/soc/13040000.gpu/power/runtime_status")
        .unwrap_or_default();
    if status == "suspended" {
        return (0, max / 1_000_000, 0);
    }
    let cur = read_u64("/sys/class/devfreq/13040000.gpu/cur_freq").unwrap_or(0);
    let pct = if max > 0 { (cur * 100) / max } else { 0 };
    (cur / 1_000_000, max / 1_000_000, pct.min(100))
}

fn read_temps() -> (f32, f32, f32) {
    let mut cpu = 0.0f32;
    let mut gpu = 0.0f32;
    let mut bat = 0.0f32;
    if let Ok(entries) = fs::read_dir("/sys/class/thermal") {
        for e in entries.flatten() {
            let p = e.path();
            let name = p.file_name().and_then(|s| s.to_str()).unwrap_or("");
            if !name.starts_with("thermal_zone") {
                continue;
            }
            let tp = p.join("type");
            let vp = p.join("temp");
            let t = fs::read_to_string(tp).unwrap_or_default().trim().to_string();
            let v = fs::read_to_string(vp)
                .unwrap_or_default()
                .trim()
                .parse::<f32>()
                .unwrap_or(0.0)
                / 1000.0;
            if t.starts_with("cpu-") && v > cpu {
                cpu = v;
            } else if t.starts_with("gpu") && v > gpu {
                gpu = v;
            } else if t == "battery-thermal" {
                bat = v;
            }
        }
    }
    (cpu, gpu, bat)
}

fn read_net_bytes() -> (u64, u64) {
    let mut rx = 0u64;
    let mut tx = 0u64;
    if let Ok(content) = fs::read_to_string("/proc/net/dev") {
        for line in content.lines().skip(2) {
            let Some((iface, rest)) = line.split_once(':') else {
                continue;
            };
            let name = iface.trim();
            if name == "lo" || name == "p2p0" || name.starts_with("dummy") {
                continue;
            }
            let cols: Vec<&str> = rest.split_whitespace().collect();
            if cols.len() >= 9 {
                rx = rx.saturating_add(cols[0].parse::<u64>().unwrap_or(0));
                tx = tx.saturating_add(cols[8].parse::<u64>().unwrap_or(0));
            }
        }
    }
    (rx, tx)
}

fn read_app_scopes() -> Vec<(String, u64)> {
    let mut apps = Vec::new();
    let base = "/sys/fs/cgroup/user.slice/user-1000.slice/user@1000.service/app.slice";
    let Ok(entries) = fs::read_dir(base) else {
        return apps;
    };
    for e in entries.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        if !name.starts_with("app-wild-") || !name.ends_with(".scope") {
            continue;
        }
        let inner = name
            .trim_start_matches("app-wild-")
            .trim_end_matches(".scope");
        let app_id = match inner.rsplit_once('-') {
            Some((id, _pid)) => id.to_string(),
            None => inner.to_string(),
        };
        let mem_path = e.path().join("memory.current");
        let mem_mb = read_u64(mem_path.to_str().unwrap_or("")).unwrap_or(0) / (1024 * 1024);
        apps.push((app_id, mem_mb));
    }
    apps.sort_by(|a, b| b.1.cmp(&a.1));
    apps
}

fn escape_json(s: &str) -> String {
    s.replace('\\', "\\\\").replace('"', "\\\"")
}

fn fmt_hist(h: &VecDeque<u64>) -> String {
    let items: Vec<String> = h.iter().map(|v| v.to_string()).collect();
    format!("[{}]", items.join(","))
}

fn main() {
    let _ = fs::create_dir_all(STATUS_DIR);
    let mut prev_cpu = read_cpu_times();
    let mut prev_net = read_net_bytes();
    let mut prev_ts = Instant::now();
    let mut cpu_hist = VecDeque::with_capacity(HISTORY_LEN);
    let mut gpu_hist = VecDeque::with_capacity(HISTORY_LEN);
    let mut ram_hist = VecDeque::with_capacity(HISTORY_LEN);

    loop {
        thread::sleep(Duration::from_secs(1));
        let now = Instant::now();
        let dt = now.duration_since(prev_ts).as_secs_f64().max(0.2);
        prev_ts = now;

        let cur_net = read_net_bytes();
        let net_rx_bps = ((cur_net.0.saturating_sub(prev_net.0)) as f64 / dt).round() as u64;
        let net_tx_bps = ((cur_net.1.saturating_sub(prev_net.1)) as f64 / dt).round() as u64;
        let net_bps = net_rx_bps.saturating_add(net_tx_bps);
        prev_net = cur_net;

        let mut cpu_pct = 0u64;
        if let Some((idle, total)) = read_cpu_times() {
            if let Some((p_idle, p_total)) = prev_cpu {
                let d_total = total.saturating_sub(p_total);
                let d_idle = idle.saturating_sub(p_idle);
                if d_total > 0 {
                    cpu_pct = (d_total.saturating_sub(d_idle) * 100) / d_total;
                }
            }
            prev_cpu = Some((idle, total));
        }

        let (ram_used, ram_total, ram_pct) = read_mem_mb();
        let (gpu_mhz, gpu_max_mhz, gpu_pct) = read_gpu();
        let (cpu_temp, gpu_temp, bat_temp) = read_temps();
        let bat_pct = read_u64("/sys/class/power_supply/fuel-gauge/capacity").unwrap_or(0);
        let bat_status = read_trim("/sys/class/power_supply/fuel-gauge/status").unwrap_or_default();
        let apps = read_app_scopes();

        for (h, val) in [
            (&mut cpu_hist, cpu_pct),
            (&mut gpu_hist, gpu_pct),
            (&mut ram_hist, ram_pct),
        ] {
            if h.len() >= HISTORY_LEN {
                h.pop_front();
            }
            h.push_back(val);
        }

        let apps_json: Vec<String> = apps
            .iter()
            .map(|(id, mb)| format!(r#"{{"id":"{}","ram_mb":{}}}"#, escape_json(id), mb))
            .collect();

        let json = format!(
            concat!(
                "{{",
                r#""cpu_pct":{},"cpu_temp":{:.1},"cpu_hist":{},"#,
                r#""gpu_pct":{},"gpu_mhz":{},"gpu_max_mhz":{},"gpu_temp":{:.1},"gpu_hist":{},"#,
                r#""ram_used_mb":{},"ram_total_mb":{},"ram_pct":{},"ram_hist":{},"#,
                r#""bat_pct":{},"bat_temp":{:.1},"bat_status":"{}","#,
                r#""net_rx_bps":{},"net_tx_bps":{},"net_bps":{},"#,
                r#""apps":[{}]"#,
                "}}"
            ),
            cpu_pct,
            cpu_temp,
            fmt_hist(&cpu_hist),
            gpu_pct,
            gpu_mhz,
            gpu_max_mhz,
            gpu_temp,
            fmt_hist(&gpu_hist),
            ram_used,
            ram_total,
            ram_pct,
            fmt_hist(&ram_hist),
            bat_pct,
            bat_temp,
            escape_json(&bat_status),
            net_rx_bps,
            net_tx_bps,
            net_bps,
            apps_json.join(",")
        );

        if Path::new(STATUS_DIR).exists() && fs::write(STATUS_TMP, json).is_ok() {
            let _ = fs::rename(STATUS_TMP, STATUS_OUT);
        }
    }
}

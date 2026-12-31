use std::fs;
use std::io::{BufRead, BufReader, Write};
use std::os::unix::net::{UnixListener, UnixStream};
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::Duration;

const RUN_DIR: &str = "/run/begonia-daemon";
const SOCK_PATH: &str = "/run/begonia-daemon/control.sock";
const STATUS_TMP: &str = "/run/begonia-daemon/status.json.tmp";
const STATUS_OUT: &str = "/run/begonia-daemon/status.json";

const BL_CUR: &str = "/sys/class/backlight/lm36274-backlight/brightness";
const BL_MAX: &str = "/sys/class/backlight/lm36274-backlight/max_brightness";
const LED_CUR: &str = "/sys/class/leds/white:indicator/brightness";
const LED_MAX: &str = "/sys/class/leds/white:indicator/max_brightness";
const FG_DIR: &str = "/sys/class/power_supply/fuel-gauge";
const CHG_DIR: &str = "/sys/class/power_supply/mt6360-chg.2.auto";

fn read_trim(path: &str) -> Option<String> {
    fs::read_to_string(path).ok().map(|s| s.trim().to_string())
}

fn read_i64(path: &str) -> i64 {
    read_trim(path).and_then(|s| s.parse().ok()).unwrap_or(0)
}

fn read_cpu_max_temp() -> f32 {
    let mut max_c = 0.0f32;
    if let Ok(entries) = fs::read_dir("/sys/class/thermal") {
        for e in entries.flatten() {
            let p = e.path();
            let t = fs::read_to_string(p.join("type")).unwrap_or_default();
            if !t.trim().starts_with("cpu-") {
                continue;
            }
            let v = fs::read_to_string(p.join("temp"))
                .unwrap_or_default()
                .trim()
                .parse::<f32>()
                .unwrap_or(0.0)
                / 1000.0;
            if v > max_c {
                max_c = v;
            }
        }
    }
    max_c
}

fn build_status_json(profile: &str) -> String {
    let bl_cur = read_i64(BL_CUR);
    let bl_max = read_i64(BL_MAX).max(1);
    let bl_pct = (bl_cur * 100) / bl_max;
    let led = read_i64(LED_CUR);

    let bat_pct = read_i64(&format!("{}/capacity", FG_DIR));
    let bat_mv = read_i64(&format!("{}/voltage_now", FG_DIR)) / 1000;
    let bat_ma = read_i64(&format!("{}/current_now", FG_DIR)) / 1000;
    let bat_temp = read_i64(&format!("{}/temp", FG_DIR)) as f32 / 10.0;
    let bat_status = read_trim(&format!("{}/status", FG_DIR)).unwrap_or_default();
    let chg_online = read_i64(&format!("{}/online", CHG_DIR)) == 1;
    let cpu_temp = read_cpu_max_temp();
    let thermal_state = if cpu_temp >= 75.0 {
        "hot"
    } else if cpu_temp >= 58.0 {
        "warm"
    } else {
        "normal"
    };

    format!(
        concat!(
            "{{",
            r#""profile":"{}","#,
            r#""brightness_pct":{},"brightness_raw":{},"brightness_max":{},"#,
            r#""led":{},"#,
            r#""bat_pct":{},"bat_mv":{},"bat_ma":{},"bat_temp":{:.1},"bat_status":"{}","charger_online":{},"#,
            r#""cpu_temp":{:.1},"thermal_state":"{}""#,
            "}}"
        ),
        profile,
        bl_pct,
        bl_cur,
        bl_max,
        led,
        bat_pct,
        bat_mv,
        bat_ma,
        bat_temp,
        bat_status.replace('"', ""),
        if chg_online { "true" } else { "false" },
        cpu_temp,
        thermal_state,
    )
}

fn set_brightness_pct(pct: i64) -> Result<(), &'static str> {
    let clamped = pct.clamp(0, 100);
    let max = read_i64(BL_MAX).max(1);
    let raw = (max * clamped) / 100;
    fs::write(BL_CUR, raw.to_string()).map_err(|_| "write backlight failed")
}

fn set_led(val: i64) -> Result<(), &'static str> {
    let max = read_i64(LED_MAX).max(12);
    let clamped = val.clamp(0, max);
    fs::write(LED_CUR, clamped.to_string()).map_err(|_| "write led failed")
}

fn set_profile(name: &str) -> Result<String, &'static str> {
    let gov = match name {
        "powersave" => "powersave",
        "balanced" => "schedutil",
        "performance" => "performance",
        _ => return Err("unknown profile (use powersave|balanced|performance)"),
    };
    let mut applied = 0usize;
    if let Ok(entries) = fs::read_dir("/sys/devices/system/cpu/cpufreq") {
        for e in entries.flatten() {
            let n = e.file_name().to_string_lossy().to_string();
            if !n.starts_with("policy") {
                continue;
            }
            let p = e.path().join("scaling_governor");
            if fs::write(&p, gov).is_ok() {
                applied += 1;
            }
        }
    }
    if applied == 0 {
        // Fall back to reporting profile even if kernel lacks governor
        return Ok(name.to_string());
    }
    Ok(name.to_string())
}

fn handle_client(
    stream: UnixStream,
    profile: Arc<Mutex<String>>,
    cached_json: Arc<Mutex<String>>,
) {
    let Ok(read_stream) = stream.try_clone() else {
        return;
    };
    let mut reader = BufReader::new(read_stream);
    let mut writer = stream;
    let mut line = String::new();
    if reader.read_line(&mut line).is_ok() {
        let parts: Vec<&str> = line.trim().split_whitespace().collect();
        let resp = match parts.as_slice() {
            ["GET"] => cached_json.lock().unwrap().clone(),
            ["GET_FRESH"] => {
                let p = profile.lock().unwrap().clone();
                let j = build_status_json(&p);
                *cached_json.lock().unwrap() = j.clone();
                j
            }
            ["BRIGHTNESS", v] => match v.parse::<i64>() {
                Ok(n) => match set_brightness_pct(n) {
                    Ok(()) => "OK".to_string(),
                    Err(e) => format!("ERR {}", e),
                },
                Err(_) => "ERR invalid number".to_string(),
            },
            ["LED", v] => match v.parse::<i64>() {
                Ok(n) => match set_led(n) {
                    Ok(()) => "OK".to_string(),
                    Err(e) => format!("ERR {}", e),
                },
                Err(_) => "ERR invalid number".to_string(),
            },
            ["PROFILE", name] => match set_profile(name) {
                Ok(applied) => {
                    *profile.lock().unwrap() = applied.clone();
                    let j = build_status_json(&applied);
                    *cached_json.lock().unwrap() = j;
                    "OK".to_string()
                }
                Err(e) => format!("ERR {}", e),
            },
            _ => "ERR commands: GET | GET_FRESH | BRIGHTNESS <0-100> | LED <0-12> | PROFILE <powersave|balanced|performance>".to_string(),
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

    let profile = Arc::new(Mutex::new("balanced".to_string()));
    let cached_json = Arc::new(Mutex::new(build_status_json("balanced")));
    let status_profile = Arc::clone(&profile);
    let status_cache = Arc::clone(&cached_json);

    thread::spawn(move || loop {
        let p = status_profile.lock().unwrap().clone();
        let json = build_status_json(&p);
        *status_cache.lock().unwrap() = json.clone();
        if fs::write(STATUS_TMP, json).is_ok() {
            let _ = fs::rename(STATUS_TMP, STATUS_OUT);
        }
        thread::sleep(Duration::from_secs(2));
    });

    let listener = UnixListener::bind(SOCK_PATH).expect("bind /run/begonia-daemon/control.sock");
    for conn in listener.incoming().flatten() {
        let p = Arc::clone(&profile);
        let c = Arc::clone(&cached_json);
        thread::spawn(move || handle_client(conn, p, c));
    }
}

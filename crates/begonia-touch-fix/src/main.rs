use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::io::AsRawFd;
use std::thread;
use std::time::{Duration, Instant};

const X_MAX: i32 = 1079;
const Y_MAX: i32 = 2339;
const X_SPLIT: i32 = 550;
const BAND_LO: i32 = 490;
const BAND_HI: i32 = 605;

const SEAM_L_LO: i32 = 420;
const SEAM_L_HI: i32 = 525;
const SEAM_R_LO: i32 = 555;
const SEAM_R_HI: i32 = 660;
const SEAM_MAX_DY: i32 = 260;

// Measured on 11,196-sample diagnostic:
// - Seam dropout cluster is 56-57ms -> HOLD_SEAM_DUR = 70ms eliminates all seam breaks
// - Single dropped frame anywhere (edges/bottom) is 8-9ms -> HOLD_FRAME_DUR = 18ms
const HOLD_SEAM_DUR: Duration = Duration::from_millis(70);
const HOLD_FRAME_DUR: Duration = Duration::from_millis(18);
const HOLD_X_LO: i32 = 410;
const HOLD_X_HI: i32 = 680;
const HOLD_MAX_DY: i32 = 220;

const BOUNCE_X_LO: i32 = 420;
const BOUNCE_X_HI: i32 = 660;
const BOUNCE_DUR: Duration = Duration::from_millis(80);
const BOUNCE_DX: i32 = 140;
const BOUNCE_DY: i32 = 180;

const EV_SYN: u16 = 0x00;
const EV_KEY: u16 = 0x01;
const EV_ABS: u16 = 0x03;
const SYN_REPORT: u16 = 0x00;
const BTN_TOUCH: u16 = 0x14a;

const ABS_X: u16 = 0x00;
const ABS_Y: u16 = 0x01;
const ABS_MT_SLOT: u16 = 0x2f;
const ABS_MT_POSITION_X: u16 = 0x35;
const ABS_MT_POSITION_Y: u16 = 0x36;
const ABS_MT_TRACKING_ID: u16 = 0x39;
const INPUT_PROP_DIRECT: usize = 0x01;

const EVIOCGRAB: u64 = 0x40044590;
const UI_SET_EVBIT: u64 = 0x40045564;
const UI_SET_KEYBIT: u64 = 0x40045565;
const UI_SET_ABSBIT: u64 = 0x40045567;
const UI_SET_PROPBIT: u64 = 0x4004556e;
const UI_DEV_CREATE: u64 = 0x5501;
const UI_DEV_DESTROY: u64 = 0x5502;
const UI_ABS_SETUP: u64 = 0x401c5504;
const UI_DEV_SETUP: u64 = 0x405c5503;

const POLLIN: i16 = 0x0001;
const MAX_SLOTS: usize = 10;

#[repr(C)]
#[derive(Copy, Clone)]
struct InputEvent {
    tv_sec: i64,
    tv_usec: i64,
    type_: u16,
    code: u16,
    value: i32,
}

#[repr(C)]
struct InputAbsInfo {
    value: i32,
    minimum: i32,
    maximum: i32,
    fuzz: i32,
    flat: i32,
    resolution: i32,
}

#[repr(C)]
struct UinputAbsSetup {
    code: u16,
    absinfo: InputAbsInfo,
}

#[repr(C)]
struct InputId {
    bustype: u16,
    vendor: u16,
    product: u16,
    version: u16,
}

#[repr(C)]
struct UinputSetup {
    id: InputId,
    name: [u8; 80],
    ff_effects_max: u32,
}

#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

extern "C" {
    fn ioctl(fd: i32, request: u64, ...) -> i32;
    fn poll(fds: *mut PollFd, nfds: usize, timeout_ms: i32) -> i32;
}

#[derive(Copy, Clone)]
struct RawSlot {
    tid: i32,
    x: i32,
    y: i32,
    prev_y: Option<i32>,
    active: bool,
}

impl Default for RawSlot {
    fn default() -> Self {
        Self {
            tid: -1,
            x: 0,
            y: 0,
            prev_y: None,
            active: false,
        }
    }
}

#[derive(Copy, Clone, Eq, PartialEq)]
struct OutSlot {
    tid: i32,
    x: i32,
    y: i32,
}

fn find_touch_dev(target: &str) -> Option<String> {
    let entries = fs::read_dir("/sys/class/input").ok()?;
    let mut names: Vec<String> = entries
        .flatten()
        .map(|e| e.file_name().to_string_lossy().to_string())
        .filter(|n| n.starts_with("event"))
        .collect();
    names.sort();
    for ev in names {
        let p = format!("/sys/class/input/{}/device/name", ev);
        if let Ok(s) = fs::read_to_string(&p) {
            if s.trim() == target {
                return Some(format!("/dev/input/{}", ev));
            }
        }
    }
    None
}

fn fix_y(x: i32, raw_y: i32, prev_y: Option<i32>) -> i32 {
    let inv_y = Y_MAX - raw_y;
    if (BAND_LO..=BAND_HI).contains(&x) {
        if let Some(py) = prev_y {
            return if (inv_y - py).abs() < (raw_y - py).abs() {
                inv_y
            } else {
                raw_y
            };
        }
    }
    if x >= X_SPLIT { inv_y } else { raw_y }
}

fn setup_uinput() -> std::io::Result<File> {
    let f = OpenOptions::new().write(true).open("/dev/uinput")?;
    let fd = f.as_raw_fd();
    unsafe {
        ioctl(fd, UI_SET_EVBIT, EV_SYN as usize);
        ioctl(fd, UI_SET_EVBIT, EV_KEY as usize);
        ioctl(fd, UI_SET_EVBIT, EV_ABS as usize);
        ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH as usize);
        ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT);

        let specs = [
            (ABS_X, 0, X_MAX),
            (ABS_Y, 0, Y_MAX),
            (ABS_MT_SLOT, 0, (MAX_SLOTS - 1) as i32),
            (ABS_MT_POSITION_X, 0, X_MAX),
            (ABS_MT_POSITION_Y, 0, Y_MAX),
            (ABS_MT_TRACKING_ID, 0, 65535),
        ];
        for (code, minimum, maximum) in specs {
            ioctl(fd, UI_SET_ABSBIT, code as usize);
            let setup = UinputAbsSetup {
                code,
                absinfo: InputAbsInfo {
                    value: 0,
                    minimum,
                    maximum,
                    fuzz: 0,
                    flat: 0,
                    resolution: 0,
                },
            };
            ioctl(fd, UI_ABS_SETUP, &setup as *const _);
        }

        let mut name = [0u8; 80];
        let label = b"begonia-touch-fixed";
        name[..label.len()].copy_from_slice(label);
        let dev = UinputSetup {
            id: InputId {
                bustype: 0x1c,
                vendor: 1,
                product: 1,
                version: 1,
            },
            name,
            ff_effects_max: 0,
        };
        ioctl(fd, UI_DEV_SETUP, &dev as *const _);
        ioctl(fd, UI_DEV_CREATE);
    }
    Ok(f)
}

fn emit(u: &mut File, type_: u16, code: u16, value: i32) {
    let ev = InputEvent {
        tv_sec: 0,
        tv_usec: 0,
        type_,
        code,
        value,
    };
    let bytes = unsafe {
        std::slice::from_raw_parts(
            &ev as *const InputEvent as *const u8,
            std::mem::size_of::<InputEvent>(),
        )
    };
    let _ = u.write_all(bytes);
}

struct State {
    cur_slot: usize,
    raw: [RawSlot; MAX_SLOTS],
    out: [Option<OutSlot>; MAX_SLOTS],
    out_slot: i32,
    btn_down: bool,
    next_tid: i32,
    primary_tid: Option<i32>,
    primary_pos: Option<(i32, i32)>,
    hold_until: Option<Instant>,
    last_seam_up: Option<(Instant, i32, i32)>,
}

impl State {
    fn new() -> Self {
        Self {
            cur_slot: 0,
            raw: [RawSlot::default(); MAX_SLOTS],
            out: [None; MAX_SLOTS],
            out_slot: -1,
            btn_down: false,
            next_tid: 1,
            primary_tid: None,
            primary_pos: None,
            hold_until: None,
            last_seam_up: None,
        }
    }

    fn alloc_tid(&mut self) -> i32 {
        let t = self.next_tid;
        self.next_tid = (self.next_tid % 60000) + 1;
        t
    }

    fn build_output(&mut self, now: Instant) -> [Option<OutSlot>; MAX_SLOTS] {
        let mut active: Vec<(i32, i32, i32)> = Vec::with_capacity(MAX_SLOTS);
        for st in self.raw.iter_mut() {
            if !st.active {
                continue;
            }
            let x = st.x;
            let y = fix_y(x, st.y, st.prev_y);
            st.prev_y = Some(y);
            active.push((st.tid, x, y));
        }

        let mut desired = [None; MAX_SLOTS];

        if active.is_empty() {
            if let (Some(tid), Some((px, py))) = (self.primary_tid, self.primary_pos) {
                let dur = if (HOLD_X_LO..=HOLD_X_HI).contains(&px) {
                    HOLD_SEAM_DUR
                } else {
                    HOLD_FRAME_DUR
                };
                let deadline = *self.hold_until.get_or_insert(now + dur);
                if now < deadline {
                    desired[0] = Some(OutSlot { tid, x: px, y: py });
                    return desired;
                }
                if (BOUNCE_X_LO..=BOUNCE_X_HI).contains(&px) {
                    self.last_seam_up = Some((now, px, py));
                }
            }
            self.hold_until = None;
            self.primary_tid = None;
            self.primary_pos = None;
            return desired;
        }

        let mut merged: Vec<(i32, i32, i32)> = Vec::with_capacity(active.len());
        let mut used = [false; MAX_SLOTS];
        for i in 0..active.len() {
            if used[i] {
                continue;
            }
            let (t1, x1, y1) = active[i];
            let mut matched = false;
            if (SEAM_L_LO..=SEAM_L_HI).contains(&x1) || (SEAM_R_LO..=SEAM_R_HI).contains(&x1) {
                for j in (i + 1)..active.len() {
                    if used[j] {
                        continue;
                    }
                    let (_t2, x2, y2) = active[j];
                    let opp = ((SEAM_L_LO..=SEAM_L_HI).contains(&x1)
                        && (SEAM_R_LO..=SEAM_R_HI).contains(&x2))
                        || ((SEAM_R_LO..=SEAM_R_HI).contains(&x1)
                            && (SEAM_L_LO..=SEAM_L_HI).contains(&x2));
                    if opp && (y1 - y2).abs() <= SEAM_MAX_DY {
                        merged.push((t1, (x1 + x2) / 2, (y1 + y2) / 2));
                        used[i] = true;
                        used[j] = true;
                        matched = true;
                        break;
                    }
                }
            }
            if !matched {
                merged.push((t1, x1, y1));
                used[i] = true;
            }
        }

        if let Some((px0, py0)) = self.primary_pos {
            if merged.len() > 1 {
                merged.sort_by_key(|m| {
                    let dx = (m.1 - px0) as i64;
                    let dy = (m.2 - py0) as i64;
                    dx * dx + dy * dy
                });
            }
        }

        let (_, px, py) = merged[0];

        if self.hold_until.is_some() {
            if let Some((_, py0)) = self.primary_pos {
                if (py - py0).abs() > HOLD_MAX_DY {
                    self.primary_tid = None;
                }
            }
            self.hold_until = None;
        }

        if self.primary_tid.is_none() {
            if let Some((up_at, ux, uy)) = self.last_seam_up {
                if (BOUNCE_X_LO..=BOUNCE_X_HI).contains(&px)
                    && now.saturating_duration_since(up_at) <= BOUNCE_DUR
                    && (px - ux).abs() <= BOUNCE_DX
                    && (py - uy).abs() <= BOUNCE_DY
                {
                    return desired;
                }
            }
            self.primary_tid = Some(self.alloc_tid());
        }

        let ptid = self.primary_tid.unwrap();
        self.primary_pos = Some((px, py));
        desired[0] = Some(OutSlot {
            tid: ptid,
            x: px,
            y: py,
        });
        for (idx, (tid, x, y)) in merged.iter().skip(1).enumerate() {
            if idx + 1 < MAX_SLOTS {
                desired[idx + 1] = Some(OutSlot {
                    tid: *tid,
                    x: *x,
                    y: *y,
                });
            }
        }
        desired
    }

    fn flush(&mut self, u: &mut File, desired: [Option<OutSlot>; MAX_SLOTS]) {
        let mut changed = false;

        for s in 0..MAX_SLOTS {
            if self.out[s].is_some() && desired[s].is_none() {
                if self.out_slot != s as i32 {
                    emit(u, EV_ABS, ABS_MT_SLOT, s as i32);
                    self.out_slot = s as i32;
                }
                emit(u, EV_ABS, ABS_MT_TRACKING_ID, -1);
                self.out[s] = None;
                changed = true;
            }
        }

        for s in 0..MAX_SLOTS {
            if let Some(d) = desired[s] {
                if self.out[s] != Some(d) {
                    if self.out_slot != s as i32 {
                        emit(u, EV_ABS, ABS_MT_SLOT, s as i32);
                        self.out_slot = s as i32;
                    }
                    let prev = self.out[s];
                    if prev.map(|p| p.tid) != Some(d.tid) {
                        emit(u, EV_ABS, ABS_MT_TRACKING_ID, d.tid);
                    }
                    emit(u, EV_ABS, ABS_MT_POSITION_X, d.x);
                    emit(u, EV_ABS, ABS_MT_POSITION_Y, d.y);
                    self.out[s] = Some(d);
                    changed = true;
                }
            }
        }

        let any_down = desired[0].is_some() || desired.iter().any(|x| x.is_some());
        if let Some(p) = desired[0] {
            emit(u, EV_ABS, ABS_X, p.x);
            emit(u, EV_ABS, ABS_Y, p.y);
            changed = true;
        }
        if any_down != self.btn_down {
            emit(u, EV_KEY, BTN_TOUCH, if any_down { 1 } else { 0 });
            self.btn_down = any_down;
            changed = true;
        }
        if changed {
            emit(u, EV_SYN, SYN_REPORT, 0);
        }
    }
}

fn detect_panel_mismatch() -> Option<String> {
    // Hardware panel detected by MediaTek LK bootloader is exported in DT chosen/atag,videolfb
    // (e.g. "tianma_fhd_nt36672a_dsi_vdo_lcm_drv" or "csot_fhd_nt36672a_dsi_vdo_lcm_drv").
    let lcm_raw = fs::read("/proc/device-tree/chosen/atag,videolfb").ok()?;
    let lcm = String::from_utf8_lossy(&lcm_raw).to_lowercase();
    let hw = if lcm.contains("tianma") {
        "tianma"
    } else if lcm.contains("csot") {
        "csot"
    } else {
        return None;
    };

    let fw_raw = fs::read("/proc/device-tree/soc/spi@11019000/touchscreen@0/firmware-name").ok()?;
    let fw_name = String::from_utf8_lossy(&fw_raw)
        .trim_end_matches('\0')
        .trim()
        .to_string();
    let dt_panel = if fw_name.contains("tianma") {
        "tianma"
    } else if fw_name.contains("csot") {
        "csot"
    } else {
        return None;
    };

    if hw == dt_panel {
        return Some(format!(
            "native panel/firmware match ({hw} hardware + {fw_name}) — split-Y workaround not needed"
        ));
    }

    // Also detect userspace firmware override (e.g., Tianma FW copied onto CSOT FW path).
    let cur_fw = format!("/lib/firmware/{fw_name}.zst");
    let hw_fw = format!("/lib/firmware/novatek/nt36672a_begonia_{hw}.bin.zst");
    if let (Ok(a), Ok(b)) = (fs::read(&cur_fw), fs::read(&hw_fw)) {
        if a == b {
            return Some(format!(
                "firmware file {cur_fw} already matches native {hw} panel — split-Y workaround not needed"
            ));
        }
    }

    None
}

fn main() {
    if let Some(reason) = detect_panel_mismatch() {
        eprintln!("begonia-touch-fix (Rust): {reason}; exiting cleanly");
        std::process::exit(0);
    }

    let mut dev_path = None;
    for _ in 0..30 {
        dev_path = find_touch_dev("spi1.0");
        if dev_path.is_some() {
            break;
        }
        thread::sleep(Duration::from_millis(500));
    }
    let Some(dev_path) = dev_path else {
        eprintln!("begonia-touch-fix: spi1.0 touchscreen not found");
        std::process::exit(1);
    };

    let mut input = File::open(&dev_path).expect("open touchscreen evdev");
    unsafe {
        let _ = ioctl(input.as_raw_fd(), EVIOCGRAB, 1usize);
    }
    let mut uinput = setup_uinput().expect("setup /dev/uinput");
    eprintln!(
        "begonia-touch-fix (Rust): grabbed {} -> begonia-touch-fixed (45ms hold / 80ms bounce)",
        dev_path
    );

    let mut state = State::new();
    let ev_sz = std::mem::size_of::<InputEvent>();
    let mut buf = vec![0u8; ev_sz * 32];
    let mut pfd = PollFd {
        fd: input.as_raw_fd(),
        events: POLLIN,
        revents: 0,
    };

    loop {
        let timeout_ms = if state.hold_until.is_some() { 5 } else { 500 };
        let rc = unsafe { poll(&mut pfd, 1, timeout_ms) };
        if rc == 0 {
            if let Some(deadline) = state.hold_until {
                let now = Instant::now();
                if now >= deadline {
                    let desired = state.build_output(now);
                    state.flush(&mut uinput, desired);
                }
            }
            continue;
        }
        if rc < 0 {
            thread::sleep(Duration::from_millis(10));
            continue;
        }

        let Ok(n) = input.read(&mut buf) else {
            break;
        };
        if n == 0 {
            break;
        }
        let count = n / ev_sz;
        for i in 0..count {
            let ev: InputEvent = unsafe {
                std::ptr::read_unaligned(buf.as_ptr().add(i * ev_sz) as *const InputEvent)
            };
            match ev.type_ {
                EV_ABS => {
                    let s = state.cur_slot.min(MAX_SLOTS - 1);
                    match ev.code {
                        ABS_MT_SLOT => state.cur_slot = ev.value.max(0) as usize,
                        ABS_MT_TRACKING_ID => {
                            state.raw[s].tid = ev.value;
                            state.raw[s].active = ev.value != -1;
                            if !state.raw[s].active {
                                state.raw[s].prev_y = None;
                            }
                        }
                        ABS_MT_POSITION_X => state.raw[s].x = ev.value,
                        ABS_MT_POSITION_Y => state.raw[s].y = ev.value,
                        _ => {}
                    }
                }
                EV_SYN if ev.code == SYN_REPORT => {
                    let desired = state.build_output(Instant::now());
                    state.flush(&mut uinput, desired);
                }
                _ => {}
            }
        }
    }

    unsafe {
        let _ = ioctl(uinput.as_raw_fd(), UI_DEV_DESTROY);
        let _ = ioctl(input.as_raw_fd(), EVIOCGRAB, 0usize);
    }
}

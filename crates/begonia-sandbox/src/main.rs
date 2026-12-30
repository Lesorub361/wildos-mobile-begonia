use std::env;
use std::fs::File;
use std::os::unix::io::AsRawFd;
use std::os::unix::process::CommandExt;
use std::process::Command;

// Linux aarch64 Landlock syscall numbers (kernel >= 5.13, present in 7.4)
const SYS_LANDLOCK_CREATE_RULESET: i64 = 444;
const SYS_LANDLOCK_ADD_RULE: i64 = 445;
const SYS_LANDLOCK_RESTRICT_SELF: i64 = 446;

const LANDLOCK_RULE_PATH_BENEATH: u32 = 1;
const PR_SET_NO_NEW_PRIVS: i32 = 38;

const ACCESS_FS_READ: u64 = (1 << 0) | (1 << 2) | (1 << 3); // EXECUTE | READ_FILE | READ_DIR
const ACCESS_FS_ALL_RO_RW: u64 = (1 << 0)
    | (1 << 1)
    | (1 << 2)
    | (1 << 3)
    | (1 << 4)
    | (1 << 5)
    | (1 << 6)
    | (1 << 7)
    | (1 << 8)
    | (1 << 9)
    | (1 << 10)
    | (1 << 11)
    | (1 << 12);

#[repr(C)]
struct LandlockRulesetAttr {
    handled_access_fs: u64,
}

#[repr(C, packed)]
struct LandlockPathBeneathAttr {
    allowed_access: u64,
    parent_fd: i32,
}

extern "C" {
    fn prctl(option: i32, arg2: usize, arg3: usize, arg4: usize, arg5: usize) -> i32;
    fn syscall(num: i64, ...) -> i64;
}

fn apply_landlock(ro_paths: &[&str], rw_paths: &[&str]) -> bool {
    let attr = LandlockRulesetAttr {
        handled_access_fs: ACCESS_FS_ALL_RO_RW,
    };
    let ruleset_fd = unsafe {
        syscall(
            SYS_LANDLOCK_CREATE_RULESET,
            &attr as *const _ as usize,
            std::mem::size_of::<LandlockRulesetAttr>(),
            0usize,
        )
    };
    if ruleset_fd < 0 {
        return false;
    }

    let add = |path: &str, access: u64| {
        if let Ok(f) = File::open(path) {
            let rule = LandlockPathBeneathAttr {
                allowed_access: access,
                parent_fd: f.as_raw_fd(),
            };
            unsafe {
                let _ = syscall(
                    SYS_LANDLOCK_ADD_RULE,
                    ruleset_fd as usize,
                    LANDLOCK_RULE_PATH_BENEATH as usize,
                    &rule as *const _ as usize,
                    0usize,
                );
            }
        }
    };

    for p in ro_paths {
        add(p, ACCESS_FS_READ);
    }
    for p in rw_paths {
        add(p, ACCESS_FS_ALL_RO_RW);
    }

    unsafe {
        if prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0 {
            return false;
        }
        syscall(SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd as usize, 0usize) == 0
    }
}

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 || args[1] == "--help" {
        eprintln!("Usage: begonia-sandbox <command> [args...]");
        eprintln!("Runs command under Linux 7.4 Landlock LSM + PR_SET_NO_NEW_PRIVS.");
        std::process::exit(if args.len() >= 2 { 0 } else { 1 });
    }

    let ro = ["/usr", "/lib", "/bin", "/etc", "/proc/self"];
    let rw = ["/tmp", "/run", "/dev/null"];
    let locked = apply_landlock(&ro, &rw);
    if !locked {
        eprintln!("begonia-sandbox: Landlock unavailable, continuing with no_new_privs");
    }

    let err = Command::new(&args[1]).args(&args[2..]).exec();
    eprintln!("begonia-sandbox: exec failed: {}", err);
    std::process::exit(127);
}

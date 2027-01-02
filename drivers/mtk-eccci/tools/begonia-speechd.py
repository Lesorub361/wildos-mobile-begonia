#!/usr/bin/env python3
"""
MediaTek MT6785 (begonia) MD1 Speech DSP & PCM 2 Full-Duplex Voice Bridge Daemon.

Responsibilities:
  1. Initializes /dev/ccci_raw_audio (52 KiB SHM) and handles /dev/ccci_aud (Q0 ch 4/5):
     - Answers MD_ALIVE (0xafa0 -> 0x2fa0), EPOF (0xaf78 -> 0x2f78),
       NET_CODEC_INFO (0xaf90 -> 0x2f90), and logs RAT_INFO (0xaf75).
  2. Monitors ModemManager1.Modem.Voice & Call state on the system D-Bus.
  3. When a voice call enters DIALING (1), RINGING_OUT (2), or ACTIVE (4):
     - Enables MT6785 AFE PCM 2 crossbar controls (MD1_TO_AFE -> UL2 / DL2 -> AFE_TO_MD1).
     - Sends MediaTek Gen95 SpeechDriverNormal SpeechOn sequence (0x2f20..0x2f23).
     - Bridges full-duplex 16 kHz PCM between MT6785 PCM 2 (hw:0,5 DL / hw:0,2 UL)
       and PipeWire (media.role=Communication -> Earpiece/Speaker/Headset/BT via callaudiod).
  4. When all calls terminate:
     - Cleanly stops audio bridges, sends SPH_OFF (0x2f21), and turns off PCM 2 AFE mixers.
  5. Exposes root-only Unix control socket /run/begonia-speech.sock (status / sph_on / sph_off).
"""

import glob
import json
import mmap
import os
import select
import signal
import socket
import struct
import subprocess
import sys
import time

from gi.repository import Gio, GLib

AUD_DEV = "/dev/ccci_aud"
RAW_DEV = "/dev/ccci_raw_audio"
CTL_SOCK = "/run/begonia-speech.sock"

SPH_RAW_SHM_SIZE = 0xD000
SPH_SHM_GUARD_LEN = 32
SPH_SHM_AP_FLAG_OFF = 0x0020
SPH_SHM_MD_FLAG_OFF = 0x0024
SPH_SHM_PARAM_DESC_OFF = 0x0028
SPH_SHM_AP_DESC_OFF = 0x0038
SPH_SHM_MD_DESC_OFF = 0x0048
SPH_SHM_MD_VER_OFF = 0x0078
SPH_SHM_CHK_OFF = 0x007C
SPH_SHM_CHK_VALUE = 0x007C

SPH_CCCI_CH_TX = 5
SPH_SYNC_TX = 0xA2A2
SPH_DTYPE_SPH_INFO = 0x19

# AP -> MD speech messages (0x2fxx)
MSG_A2M_SET_DL_GAIN = 0x2F00
MSG_A2M_SET_UL_GAIN = 0x2F01
MSG_A2M_SET_UL_MUTE = 0x2F02
MSG_A2M_SET_DL_MUTE = 0x2F03
MSG_A2M_SET_ENH1_DL_GAIN = 0x2F05
MSG_A2M_SPH_ON = 0x2F20
MSG_A2M_SPH_OFF = 0x2F21
MSG_A2M_SET_ENH = 0x2F23
MSG_A2M_SET_SPEECH_MODE = 0x2F2B
MSG_A2M_EPOF_ACK = 0x2F78
MSG_A2M_NET_CODEC_ACK = 0x2F90
MSG_A2M_MD_ALIVE_ACK_BACK = 0x2FA0

# MD -> AP speech messages (0xafxx)
MSG_M2A_SET_UL_MUTE_ACK = 0xAF02
MSG_M2A_SET_DL_MUTE_ACK = 0xAF03
MSG_M2A_SPH_ON_ACK = 0xAF20
MSG_M2A_SPH_OFF_ACK = 0xAF21
MSG_M2A_SET_ENH_ACK = 0xAF23
MSG_M2A_SET_SPEECH_MODE_ACK = 0xAF2B
MSG_M2A_NOOP_INIT = 0xAF70
MSG_M2A_RAT_INFO = 0xAF75
MSG_M2A_EPOF = 0xAF78
MSG_M2A_NET_CODEC_INFO = 0xAF90
MSG_M2A_MD_ALIVE = 0xAFA0

# ModemManager1 MMCallState values that require an active speech audio path
MM_BUS = "org.freedesktop.ModemManager1"
MM_PATH = "/org/freedesktop/ModemManager1"
IFACE_OM = "org.freedesktop.DBus.ObjectManager"
IFACE_CALL = "org.freedesktop.ModemManager1.Call"
IFACE_VOICE = "org.freedesktop.ModemManager1.Modem.Voice"
IFACE_PROPS = "org.freedesktop.DBus.Properties"
ACTIVE_CALL_STATES = {1, 2, 4}  # DIALING, RINGING_OUT, ACTIVE


CALLAUDIO_BUS = "org.mobian_project.CallAudio"
CALLAUDIO_PATH = "/org/mobian_project/CallAudio"
CALLAUDIO_IFACE = "org.mobian_project.CallAudio"
ALSA_CARD_NAME = "alsa_card.platform-sound"


def log(msg: str):
    print(f"[begonia-speechd] {msg}", flush=True)


def run_callaudio_sync():
    """
    User-session helper (runs with PipeWire user's UID/GID).
    Bridges callaudiod 0.1.10 SpeakerState -> PipeWire 1.4.2 split Voice Call
    profiles ('Voice Call (Earpiece, Mic1)' <-> 'Voice Call (Mic1, Speaker)').
    """
    import re

    loop = GLib.MainLoop()
    bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
    state = {"mode": 0, "speaker": 0}

    def get_card_info():
        try:
            out = subprocess.check_output(
                ["pactl", "list", "cards"], text=True, stderr=subprocess.DEVNULL, timeout=3
            )
        except Exception:
            return None, {}
        in_card = False
        in_profiles = False
        active = None
        avail = {}
        for raw in out.splitlines():
            line = raw.rstrip()
            if line.startswith("Card #"):
                in_card = False
                in_profiles = False
            elif f"Name: {ALSA_CARD_NAME}" in line:
                in_card = True
            elif in_card:
                if line.strip() == "Profiles:":
                    in_profiles = True
                elif line.strip().startswith("Active Profile:"):
                    in_profiles = False
                    active = line.split("Active Profile:", 1)[1].strip()
                elif line.strip().startswith("Ports:"):
                    in_profiles = False
                elif in_profiles:
                    m = re.match(r"^\s+([^:]+):\s+.*available:\s+(yes|no)", line)
                    if m:
                        avail[m.group(1).strip()] = m.group(2) == "yes"
        return active, avail

    def sync_profile():
        if state["mode"] != 1:
            return
        active, avail = get_card_info()
        if not avail:
            return
        if state["speaker"] == 1:
            prefs = [
                "Voice Call (Headset, Speaker)",
                "Voice Call (Mic1, Speaker)",
            ]
        else:
            prefs = [
                "Voice Call (Headphones, Headset)",
                "Voice Call (Headphones, Mic1)",
                "Voice Call (Earpiece, Headset)",
                "Voice Call (Earpiece, Mic1)",
            ]
        target = next((p for p in prefs if avail.get(p)), None)
        if target and target != active:
            log(f"callaudio-sync: mode=1 speaker={state['speaker']} -> profile '{target}'")
            try:
                subprocess.run(
                    ["pactl", "set-card-profile", ALSA_CARD_NAME, target],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                )
            except Exception as e:
                log(f"callaudio-sync: set-card-profile failed: {e}")

    def read_initial():
        try:
            res = bus.call_sync(
                CALLAUDIO_BUS, CALLAUDIO_PATH, IFACE_PROPS, "GetAll",
                GLib.Variant("(s)", (CALLAUDIO_IFACE,)),
                None, Gio.DBusCallFlags.NONE, 2000, None,
            )
            props = res.unpack()[0]
            if "AudioMode" in props:
                state["mode"] = int(props["AudioMode"])
            if "SpeakerState" in props:
                state["speaker"] = int(props["SpeakerState"])
            sync_profile()
        except Exception:
            pass

    def on_props(_conn, _sender, _path, _iface, _sig, params, _ud):
        try:
            iface_name, changed, _inv = params.unpack()
            if iface_name != CALLAUDIO_IFACE:
                return
            dirty = False
            if "AudioMode" in changed:
                state["mode"] = int(changed["AudioMode"])
                dirty = True
            if "SpeakerState" in changed:
                state["speaker"] = int(changed["SpeakerState"])
                dirty = True
            if dirty:
                # Tiny delay so callaudiod finishes its own initial SelectMode switch first
                GLib.timeout_add(80, lambda: (sync_profile(), False)[1])
        except Exception as e:
            log(f"callaudio-sync signal error: {e}")

    bus.signal_subscribe(
        CALLAUDIO_BUS, IFACE_PROPS, "PropertiesChanged", CALLAUDIO_PATH, None,
        Gio.DBusSignalFlags.NONE, on_props, None,
    )
    read_initial()
    signal.signal(signal.SIGTERM, lambda *_: loop.quit())
    signal.signal(signal.SIGINT, lambda *_: loop.quit())
    log("callaudio-sync helper active on session D-Bus")
    loop.run()


def run_amixer(ctl: str, val: str):
    try:
        subprocess.run(
            ["amixer", "-c", "0", "-q", "sset", ctl, val],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except Exception:
        pass


def find_pipewire_user():
    """Find UID/GID and XDG_RUNTIME_DIR of the active desktop PipeWire session."""
    for sock in sorted(glob.glob("/run/user/*/pipewire-0")):
        try:
            st = os.stat(sock)
            return st.st_uid, st.st_gid, os.path.dirname(sock)
        except OSError:
            continue
    return None


class BegoniaSpeechDaemon:
    def __init__(self):
        self.raw_fd = -1
        self.shm = None
        self.aud_fd = -1
        self.aud_watch_id = 0
        self.ctl_srv = None
        self.ctl_watch_id = 0

        self.md_alive_seen = False
        self.md_alive_acked = False
        self.speech_active = False
        self.manual_hold = False
        self.rate = 16000
        self.rx_count = 0
        self.tx_count = 0
        self.last_rx_id = 0
        self.last_codec_p16 = 0
        self.last_rat_p16 = 0
        self.active_calls = {}  # call_path -> state

        # Full-duplex PCM 2 <-> PipeWire subprocess handles
        self.dl_rec = None
        self.dl_play = None
        self.ul_rec = None
        self.ul_play = None
        self.callaudio_proc = None

        self.bus = None
        self.loop = GLib.MainLoop()

    def ensure_callaudio_helper(self):
        if self.callaudio_proc is not None and self.callaudio_proc.poll() is None:
            return
        pw = find_pipewire_user()
        if not pw:
            return
        uid, gid, rtdir = pw
        dbus_sock = os.path.join(rtdir, "bus")
        if not os.path.exists(dbus_sock):
            return
        env = os.environ.copy()
        env["XDG_RUNTIME_DIR"] = rtdir
        env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={dbus_sock}"

        def drop_privs():
            os.setgid(gid)
            os.setuid(uid)

        try:
            self.callaudio_proc = subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), "--callaudio-sync"],
                env=env,
                preexec_fn=drop_privs,
            )
            log(f"started callaudio-sync helper (pid={self.callaudio_proc.pid}, uid={uid})")
        except Exception as e:
            log(f"failed to start callaudio-sync helper: {e}")

    def stop_callaudio_helper(self):
        if self.callaudio_proc is not None:
            try:
                self.callaudio_proc.terminate()
                self.callaudio_proc.wait(timeout=1.5)
            except Exception:
                try:
                    self.callaudio_proc.kill()
                except Exception:
                    pass
            self.callaudio_proc = None

    def close_md_fds(self):
        self.stop_audio_bridge()
        self.speech_active = False
        if self.aud_watch_id:
            GLib.source_remove(self.aud_watch_id)
            self.aud_watch_id = 0
        if self.aud_fd >= 0:
            try:
                os.close(self.aud_fd)
            except OSError:
                pass
            self.aud_fd = -1
        if self.shm is not None:
            try:
                self.shm.close()
            except Exception:
                pass
            self.shm = None
        if self.raw_fd >= 0:
            try:
                os.close(self.raw_fd)
            except OSError:
                pass
            self.raw_fd = -1

    def format_shm_if_needed(self):
        chk = struct.unpack_from("<I", self.shm, SPH_SHM_CHK_OFF)[0]
        if chk == SPH_SHM_CHK_VALUE:
            ap_flag = struct.unpack_from("<I", self.shm, SPH_SHM_AP_FLAG_OFF)[0]
            if not (ap_flag & 1):
                struct.pack_into("<I", self.shm, SPH_SHM_AP_FLAG_OFF, ap_flag | 1)
            return False

        md_flag = struct.unpack_from("<I", self.shm, SPH_SHM_MD_FLAG_OFF)[0]
        md_ver = struct.unpack_from("<H", self.shm, SPH_SHM_MD_VER_OFF)[0]

        self.shm[0:SPH_RAW_SHM_SIZE] = b"\x00" * SPH_RAW_SHM_SIZE
        self.shm[0:SPH_SHM_GUARD_LEN] = b"\x0a" * SPH_SHM_GUARD_LEN
        self.shm[SPH_RAW_SHM_SIZE - SPH_SHM_GUARD_LEN : SPH_RAW_SHM_SIZE] = (
            b"\x0a" * SPH_SHM_GUARD_LEN
        )
        struct.pack_into("<I", self.shm, SPH_SHM_AP_FLAG_OFF, 1)
        struct.pack_into("<I", self.shm, SPH_SHM_MD_FLAG_OFF, md_flag)
        struct.pack_into("<IIII", self.shm, SPH_SHM_PARAM_DESC_OFF, 0x0080, 0x3000, 0, 0)
        struct.pack_into("<IIII", self.shm, SPH_SHM_AP_DESC_OFF, 0x3080, 0x2000, 0, 0)
        struct.pack_into("<IIII", self.shm, SPH_SHM_MD_DESC_OFF, 0x5080, 0x7F60, 0, 0)
        struct.pack_into("<H", self.shm, SPH_SHM_MD_VER_OFF, md_ver)
        struct.pack_into("<I", self.shm, SPH_SHM_CHK_OFF, SPH_SHM_CHK_VALUE)
        return True

    def try_open_md(self) -> bool:
        if self.aud_fd >= 0:
            return True
        if not (os.path.exists(AUD_DEV) and os.path.exists(RAW_DEV)):
            return False
        try:
            self.raw_fd = os.open(RAW_DEV, os.O_RDWR)
            self.shm = mmap.mmap(
                self.raw_fd, SPH_RAW_SHM_SIZE, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE
            )
            formatted = self.format_shm_if_needed()
            ap_f = struct.unpack_from("<I", self.shm, SPH_SHM_AP_FLAG_OFF)[0]
            md_f = struct.unpack_from("<I", self.shm, SPH_SHM_MD_FLAG_OFF)[0]
            md_v = struct.unpack_from("<H", self.shm, SPH_SHM_MD_VER_OFF)[0]
            log(
                f"opened {RAW_DEV} ({'formatted' if formatted else 'reused'}, "
                f"ap=0x{ap_f:x} md=0x{md_f:x} ver=0x{md_v:04x})"
            )
            self.aud_fd = os.open(AUD_DEV, os.O_RDWR | os.O_NONBLOCK)
            self.aud_watch_id = GLib.io_add_watch(
                self.aud_fd, GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                self._on_aud_io,
            )
            log(f"opened {AUD_DEV} (fd={self.aud_fd})")
            # Drain any already-queued MD_ALIVE packets immediately
            self._drain_aud_nonblock()
            if not self.md_alive_acked and (md_f & 1):
                # Re-attach after MD_ALIVE was previously drained
                self.md_alive_seen = True
                self.md_alive_acked = True
            return True
        except OSError as e:
            log(f"waiting for modem audio devices ({e})")
            self.close_md_fds()
            return False

    def tx_mbx(self, msg_id: int, p16: int = 0, p32: int = 0) -> bool:
        if self.aud_fd < 0:
            return False
        pkt = struct.pack("<IIII", 0xFFFFFFFF, (msg_id << 16) | (p16 & 0xFFFF), SPH_CCCI_CH_TX, p32)
        try:
            os.write(self.aud_fd, pkt)
            self.tx_count += 1
            return True
        except OSError as e:
            log(f"TX mbx 0x{msg_id:04x} failed: {e}")
            return False

    def tx_pay(self, msg_id: int, dtype: int, payload: bytes) -> bool:
        if self.aud_fd < 0:
            return False
        wlen = len(payload) + 6
        hdr = struct.pack(
            "<IIIIHHH",
            0,
            wlen,
            SPH_CCCI_CH_TX,
            (msg_id << 16) | (wlen & 0xFFFF),
            SPH_SYNC_TX,
            dtype,
            len(payload),
        )
        try:
            os.write(self.aud_fd, hdr + payload)
            self.tx_count += 1
            return True
        except OSError as e:
            log(f"TX pay 0x{msg_id:04x} failed: {e}")
            return False

    def handle_rx_pkt(self, raw: bytes) -> int:
        if len(raw) < 16:
            return 0
        w0, w1, _w2, w3 = struct.unpack_from("<IIII", raw, 0)
        if w0 == 0xFFFFFFFF:
            mid = (w1 >> 16) & 0xFFFF
            p16 = w1 & 0xFFFF
        else:
            mid = (w3 >> 16) & 0xFFFF
            p16 = w3 & 0xFFFF

        self.rx_count += 1
        self.last_rx_id = mid

        if mid == MSG_M2A_MD_ALIVE:
            self.md_alive_seen = True
            log(f"RX MD_ALIVE (0xafa0, len={len(raw)}) -> TX 0x2fa0")
            if self.tx_mbx(MSG_A2M_MD_ALIVE_ACK_BACK, 0, 0):
                self.md_alive_acked = True
        elif mid == MSG_M2A_NOOP_INIT:
            log("RX NOOP_INIT (0xaf70)")
        elif mid == MSG_M2A_EPOF:
            log("RX EPOF (0xaf78) -> stopping bridge & TX 0x2f78")
            self.stop_audio_bridge()
            self.speech_active = False
            self.tx_mbx(MSG_A2M_EPOF_ACK, 0, 0)
        elif mid == MSG_M2A_NET_CODEC_INFO:
            self.last_codec_p16 = p16
            log(f"RX NET_CODEC_INFO (0xaf90 p16=0x{p16:04x}) -> TX 0x2f90")
            self.tx_mbx(MSG_A2M_NET_CODEC_ACK, 0, 0)
        elif mid == MSG_M2A_RAT_INFO:
            self.last_rat_p16 = p16
            log(f"RX RAT_INFO (0xaf75 p16=0x{p16:04x})")
        else:
            log(f"RX msg=0x{mid:04x} p16=0x{p16:04x} len={len(raw)}")
        return mid

    def _drain_aud_nonblock(self):
        while self.aud_fd >= 0:
            try:
                raw = os.read(self.aud_fd, 4096)
            except BlockingIOError:
                break
            except OSError:
                self.close_md_fds()
                break
            if not raw:
                self.close_md_fds()
                break
            self.handle_rx_pkt(raw)

    def _on_aud_io(self, _fd, cond):
        if cond & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            log("ccci_aud HUP/ERR, closing descriptors")
            self.close_md_fds()
            return False
        self._drain_aud_nonblock()
        return True

    def wait_ack(self, expect_id: int, timeout_s: float = 1.5) -> bool:
        end = time.monotonic() + timeout_s
        while time.monotonic() < end and self.aud_fd >= 0:
            r, _, _ = select.select([self.aud_fd], [], [], min(0.05, max(0.005, end - time.monotonic())))
            if not r:
                continue
            try:
                raw = os.read(self.aud_fd, 4096)
            except BlockingIOError:
                continue
            except OSError:
                return False
            if not raw:
                return False
            if self.handle_rx_pkt(raw) == expect_id:
                return True
        return False

    def build_sph_info(self, rate_hz: int = 16000) -> bytes:
        rate_map = {8000: 0, 16000: 1, 32000: 2, 48000: 3}
        info = bytearray(0x80)
        info[0] = 0  # SPH_APP_NORMAL
        info[2] = rate_map.get(rate_hz, 1)
        common_para = (0x0006, 0xDABD, 0x7918, 0x2A00, 0x8001)
        for i, val in enumerate(common_para):
            struct.pack_into("<H", info, 0x1C + i * 2, val)
        struct.pack_into("<H", info, 0x34, 0x0003)
        return bytes(info)

    def start_audio_bridge(self, rate: int = 16000):
        self.stop_audio_bridge()
        # Enable MT6785 AFE PCM 2 crossbar routes
        run_amixer("UL2_CH1 PCM_2_CAP_CH1", "on")
        run_amixer("UL2_CH2 PCM_2_CAP_CH1", "on")
        run_amixer("PCM_2_PB_CH1 DL2_CH1", "on")
        run_amixer("PCM_2_PB_CH2 DL2_CH2", "on")

        pw = find_pipewire_user()
        if not pw:
            log("WARNING: PipeWire user socket not found; PCM 2 mixers armed without bridge")
            return
        uid, gid, rtdir = pw
        pw_env = os.environ.copy()
        pw_env["XDG_RUNTIME_DIR"] = rtdir

        def drop_privs():
            os.setgid(gid)
            os.setuid(uid)

        # Downlink: MD1_TO_AFE -> PCM 2 Capture -> Capture_2 (hw:0,5) -> PipeWire Phone Sink
        try:
            self.dl_rec = subprocess.Popen(
                [
                    "arecord", "-q", "-D", "hw:0,5", "-f", "S16_LE",
                    "-c", "2", "-r", str(rate), "-t", "raw",
                    "--period-time=20000", "--buffer-time=60000",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            self.dl_play = subprocess.Popen(
                [
                    "pw-cat", "-p", "--raw", "--media-role=Communication",
                    "--latency=20ms", f"--rate={rate}", "--channels=2", "--format=s16", "-",
                ],
                stdin=self.dl_rec.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=pw_env,
                preexec_fn=drop_privs,
            )
            self.dl_rec.stdout.close()
        except Exception as e:
            log(f"failed to start DL audio bridge: {e}")

        # Uplink: PipeWire Phone Source (Mic) -> Playback_2 (hw:0,2) -> PCM 2 Playback -> AFE_TO_MD1
        try:
            self.ul_rec = subprocess.Popen(
                [
                    "pw-cat", "-r", "--raw", "--media-role=Communication",
                    "--latency=20ms", f"--rate={rate}", "--channels=2", "--format=s16", "-",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env=pw_env,
                preexec_fn=drop_privs,
            )
            self.ul_play = subprocess.Popen(
                [
                    "aplay", "-q", "-D", "hw:0,2", "-f", "S16_LE",
                    "-c", "2", "-r", str(rate), "-t", "raw",
                    "--period-time=20000", "--buffer-time=60000",
                ],
                stdin=self.ul_rec.stdout,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.ul_rec.stdout.close()
        except Exception as e:
            log(f"failed to start UL audio bridge: {e}")

        log(f"full-duplex PCM 2 <-> PipeWire voice bridge started ({rate} Hz, uid={uid})")

    def stop_audio_bridge(self):
        procs = [self.dl_play, self.dl_rec, self.ul_play, self.ul_rec]
        self.dl_play = self.dl_rec = self.ul_play = self.ul_rec = None
        for p in procs:
            if p is not None:
                try:
                    p.terminate()
                except Exception:
                    pass
        for p in procs:
            if p is not None:
                try:
                    p.wait(timeout=1.5)
                except Exception:
                    try:
                        p.kill()
                    except Exception:
                        pass
        run_amixer("UL2_CH1 PCM_2_CAP_CH1", "off")
        run_amixer("UL2_CH2 PCM_2_CAP_CH1", "off")
        run_amixer("PCM_2_PB_CH1 DL2_CH1", "off")
        run_amixer("PCM_2_PB_CH2 DL2_CH2", "off")

    def speech_on(self, rate: int = 16000) -> bool:
        if not self.try_open_md():
            return False
        if self.speech_active:
            return True
        self.rate = rate
        log(f"enabling MD1 speech + PCM 2 audio bridge ({rate} Hz)...")
        self.start_audio_bridge(rate)
        info = self.build_sph_info(rate)
        if not self.tx_pay(MSG_A2M_SPH_ON, SPH_DTYPE_SPH_INFO, info):
            self.stop_audio_bridge()
            return False
        if not self.wait_ack(MSG_M2A_SPH_ON_ACK, 2.0):
            log("WARNING: SPH_ON_ACK (0xaf20) timed out")
            self.stop_audio_bridge()
            return False

        self.tx_pay(MSG_A2M_SET_SPEECH_MODE, SPH_DTYPE_SPH_INFO, info)
        self.wait_ack(MSG_M2A_SET_SPEECH_MODE_ACK, 0.5)

        self.tx_mbx(MSG_A2M_SET_UL_MUTE, 0, 0)
        self.wait_ack(MSG_M2A_SET_UL_MUTE_ACK, 0.5)
        self.tx_mbx(MSG_A2M_SET_DL_MUTE, 0, 0)
        self.wait_ack(MSG_M2A_SET_DL_MUTE_ACK, 0.5)

        # Gains (DL/Enh1 <= 0 required by MD1 sp_gain.c; UL shifted << 2)
        self.tx_mbx(MSG_A2M_SET_DL_GAIN, 0, 0)
        self.tx_mbx(MSG_A2M_SET_ENH1_DL_GAIN, 0, 0)
        self.tx_mbx(MSG_A2M_SET_UL_GAIN, (23 << 2) & 0xFFFF, 0)

        self.tx_mbx(MSG_A2M_SET_ENH, 1, 0)
        self.wait_ack(MSG_M2A_SET_ENH_ACK, 0.5)

        self.speech_active = True
        log("MD1 speech ACTIVE (SPH_ON ACKed, PCM 2 full-duplex running)")
        return True

    def speech_off(self):
        if not self.speech_active and self.dl_rec is None and self.ul_rec is None:
            return
        log("disabling MD1 speech & PCM 2 audio bridge...")
        if self.aud_fd >= 0 and self.speech_active:
            if self.tx_mbx(MSG_A2M_SPH_OFF, 0, 0):
                self.wait_ack(MSG_M2A_SPH_OFF_ACK, 1.5)
        self.speech_active = False
        self.stop_audio_bridge()
        log("MD1 speech OFF")

    def sync_call_state(self):
        want_speech = self.manual_hold or any(
            st in ACTIVE_CALL_STATES for st in self.active_calls.values()
        )
        if want_speech and not self.speech_active:
            self.speech_on(self.rate)
        elif not want_speech and self.speech_active:
            self.speech_off()

    def poll_mm_calls(self):
        if self.bus is None:
            return
        try:
            res = self.bus.call_sync(
                MM_BUS, MM_PATH, IFACE_OM, "GetManagedObjects",
                None, None, Gio.DBusCallFlags.NONE, 2000, None,
            )
            objs = res.unpack()[0]
        except Exception:
            return
        new_calls = {}
        for mpath, ifaces in objs.items():
            if IFACE_VOICE not in ifaces:
                continue
            try:
                cres = self.bus.call_sync(
                    MM_BUS, mpath, IFACE_VOICE, "ListCalls",
                    None, None, Gio.DBusCallFlags.NONE, 2000, None,
                )
                call_paths = cres.unpack()[0]
            except Exception:
                continue
            for cpath in call_paths:
                try:
                    sres = self.bus.call_sync(
                        MM_BUS, cpath, IFACE_PROPS, "Get",
                        GLib.Variant("(ss)", (IFACE_CALL, "State")),
                        None, Gio.DBusCallFlags.NONE, 2000, None,
                    )
                    new_calls[cpath] = int(sres.unpack()[0])
                except Exception:
                    continue
        if new_calls != self.active_calls:
            log(f"voice call states updated: {new_calls}")
            self.active_calls = new_calls
            self.sync_call_state()

    def setup_dbus(self):
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            self.bus.signal_subscribe(
                MM_BUS, IFACE_VOICE, None, None, None,
                Gio.DBusSignalFlags.NONE, self._on_mm_signal, None,
            )
            self.bus.signal_subscribe(
                MM_BUS, IFACE_CALL, "StateChanged", None, None,
                Gio.DBusSignalFlags.NONE, self._on_mm_signal, None,
            )
            log("subscribed to ModemManager1 Voice & Call D-Bus signals")
        except Exception as e:
            log(f"WARNING: D-Bus subscribe failed: {e}")

    def _on_mm_signal(self, *_args):
        self.poll_mm_calls()

    def setup_ctl_sock(self):
        try:
            if os.path.exists(CTL_SOCK):
                os.unlink(CTL_SOCK)
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(CTL_SOCK)
            os.chmod(CTL_SOCK, 0o600)
            srv.listen(4)
            srv.setblocking(False)
            self.ctl_srv = srv
            self.ctl_watch_id = GLib.io_add_watch(
                srv.fileno(), GLib.IOCondition.IN, self._on_ctl_accept
            )
        except OSError as e:
            log(f"WARNING: control socket {CTL_SOCK} failed: {e}")

    def _on_ctl_accept(self, _fd, _cond):
        try:
            conn, _ = self.ctl_srv.accept()
            conn.settimeout(2.0)
            cmd = conn.recv(1024).decode("utf-8", "replace").strip().lower()
            if cmd == "sph_on":
                self.manual_hold = True
                ok = self.speech_on(self.rate)
                resp = {"ok": ok, "speech_active": self.speech_active}
            elif cmd == "sph_off":
                self.manual_hold = False
                self.speech_off()
                resp = {"ok": True, "speech_active": self.speech_active}
            else:
                resp = {
                    "ok": True,
                    "aud_open": self.aud_fd >= 0,
                    "md_alive_seen": self.md_alive_seen,
                    "md_alive_acked": self.md_alive_acked,
                    "speech_active": self.speech_active,
                    "manual_hold": self.manual_hold,
                    "rate": self.rate,
                    "rx_count": self.rx_count,
                    "tx_count": self.tx_count,
                    "last_rx_id": hex(self.last_rx_id),
                    "last_codec_p16": hex(self.last_codec_p16),
                    "last_rat_p16": hex(self.last_rat_p16),
                    "calls": self.active_calls,
                    "dl_running": self.dl_rec is not None and self.dl_rec.poll() is None,
                    "ul_running": self.ul_play is not None and self.ul_play.poll() is None,
                }
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
            conn.close()
        except Exception:
            pass
        return True

    def _on_tick(self):
        if self.aud_fd < 0:
            self.try_open_md()
        self.ensure_callaudio_helper()
        self.poll_mm_calls()
        return True

    def run(self):
        self.setup_ctl_sock()
        self.setup_dbus()
        self.try_open_md()
        self.ensure_callaudio_helper()
        self.poll_mm_calls()
        GLib.timeout_add(1000, self._on_tick)

        def handle_stop(*_args):
            self.speech_off()
            self.stop_callaudio_helper()
            self.close_md_fds()
            if self.ctl_srv:
                try:
                    self.ctl_srv.close()
                except Exception:
                    pass
                try:
                    os.unlink(CTL_SOCK)
                except OSError:
                    pass
            self.loop.quit()

        signal.signal(signal.SIGTERM, handle_stop)
        signal.signal(signal.SIGINT, handle_stop)
        self.loop.run()


if __name__ == "__main__":
    if "--callaudio-sync" in sys.argv:
        run_callaudio_sync()
    else:
        BegoniaSpeechDaemon().run()

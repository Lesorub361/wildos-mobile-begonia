#!/usr/bin/env python3
"""
Userspace CCCI_FS daemon for MediaTek MT6785 (begonia) on mainline Linux 7.4.

Bridges /dev/ccci_fs0 (CCISM Q4, ch 14/15) to safe RAM-overlay mounts of
nvdata / protect1 / protect2 / nvcfg at /mnt/vendor/{nvdata,protect_f,protect_s,nvcfg}.
Physical flash partitions stay mounted read-only (ro,noload); all modem writes
land exclusively in tmpfs overlay upperdirs.
"""

import errno
import fnmatch
import os
import select
import shutil
import stat
import struct
import sys
import time

DEV_PATH = "/dev/ccci_fs0"

CCCI_CH_FS_RX = 14
CCCI_CH_FS_TX = 15
FS_API_RESP_ID = 0xFFFF0000
FS_REQ_SEND_AGAIN = 0x80000000
FS_MAX_PKT_SIZE = 3584 - 128  # 3456 bytes payload after 20B header

# FS opcodes
OP_OPEN = 0x1001
OP_SEEK = 0x1002
OP_READ = 0x1003
OP_WRITE = 0x1004
OP_CLOSE = 0x1005
OP_CLOSEALL = 0x1006
OP_CREATEDIR = 0x1007
OP_REMOVEDIR = 0x1008
OP_GETFILESIZE = 0x1009
OP_GETFOLDERSIZE = 0x100A
OP_RENAME = 0x100B
OP_MOVE = 0x100C
OP_COUNT = 0x100D
OP_GETDISKINFO = 0x100E
OP_DELETE = 0x100F
OP_GETATTRIBUTES = 0x1010
OP_OPENHINT = 0x1011
OP_FINDFIRST = 0x1012
OP_FINDNEXT = 0x1013
OP_FINDCLOSE = 0x1014
OP_LOCKFAT = 0x1015
OP_UNLOCKALL = 0x1016
OP_SHUTDOWN = 0x1017
OP_XDELETE = 0x1018
OP_CLEARDISKFLAG = 0x1019
OP_GETDRIVE = 0x101A
OP_GETCLUSTERSIZE = 0x101B
OP_SETDISKFLAG = 0x101C
OP_OTP_WRITE = 0x101D
OP_OTP_READ = 0x101E
OP_OTP_QUERYLEN = 0x101F
OP_OTP_LOCK = 0x1020
OP_RESTORE = 0x1021
OP_CMPT_READ = 0x1022
OP_BIN_REGION_ACCESS = 0x1023
OP_CMPT_WRITE = 0x1024
OP_GETFILEDETAIL = 0x1025

# FS flags
FS_READ_ONLY = 0x00000100
FS_OPEN_NO_DIR = 0x00000400
FS_OPEN_DIR = 0x00000800
FS_CREATE = 0x00010000
FS_CREATE_ALWAYS = 0x00020000

# FS error codes
FS_NO_ERROR = 0
FS_PARAM_ERROR = -2
FS_INVALID_FILENAME = -3
FS_DRIVE_NOT_FOUND = -4
FS_TOO_MANY_FILES = -5
FS_NO_MORE_FILES = -6
FS_FILE_NOT_FOUND = -9
FS_INVALID_FILE_HANDLE = -10
FS_UNSUPPORTED_FUNC = -12
FS_INVALID_FILE_POS = -15
FS_ACCESS_DENIED = -16
FS_GENERAL_FAILURE = -18
FS_PATH_NOT_FOUND = -19
FS_DISK_FULL = -22
FS_FILE_EXISTS = -36
FS_READ_ONLY_ERROR = -45

# CMPT opid_map bits
CMPT_OPEN = 1 << 0
CMPT_GETFILESIZE = 1 << 1
CMPT_SEEK = 1 << 2
CMPT_READ = 1 << 3
CMPT_CLOSE = 1 << 4
CMPT_WRITE = 1 << 5

DRIVE_ROOTS = {
    "Z": "/mnt/vendor/nvdata/md",
    "V": "/mnt/vendor/nvdata/md_cmn",
    "X": "/mnt/vendor/protect_f/md",
    "Y": "/mnt/vendor/protect_s/md",
    "S": "/mnt/vendor/nvcfg",
    "Q": "/tmp/nv_scratch/q",
    "U": "/tmp/nv_scratch/u",
    "R": "/vendor/etc/md",
    "T": "/vendor/etc/mdota",
    "W": "/vendor/firmware",
}


def errno_to_fs(e: int) -> int:
    if e == errno.ENOENT:
        return FS_FILE_NOT_FOUND
    if e == errno.ENOTDIR:
        return FS_PATH_NOT_FOUND
    if e == errno.EEXIST:
        return FS_FILE_EXISTS
    if e in (errno.EACCES, errno.EPERM):
        return FS_ACCESS_DENIED
    if e == errno.EROFS:
        return FS_READ_ONLY_ERROR
    if e == errno.ENOSPC:
        return FS_DISK_FULL
    return FS_GENERAL_FAILURE


def decode_wstr(raw: bytes) -> str:
    if len(raw) >= 2 and (len(raw) % 2) == 0 and (raw[1] == 0 or raw.endswith(b"\x00\x00")):
        s = raw.decode("utf-16-le", errors="ignore")
    else:
        s = raw.decode("ascii", errors="ignore")
    return s.split("\x00", 1)[0]


def resolve_path(raw: bytes):
    s = decode_wstr(raw).replace("\\", "/")
    if len(s) < 2 or s[1] != ":":
        return None, None, FS_INVALID_FILENAME
    drv = s[0].upper()
    root = DRIVE_ROOTS.get(drv)
    if not root:
        return None, None, FS_DRIVE_NOT_FOUND
    sub = s[2:].lstrip("/")
    parts = [p for p in sub.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        return None, None, FS_ACCESS_DENIED
    # Resolve case-insensitively along existing components
    cur = root
    for idx, part in enumerate(parts):
        cand = os.path.join(cur, part)
        if os.path.exists(cand):
            cur = cand
            continue
        matched = None
        if os.path.isdir(cur):
            low = part.lower()
            try:
                for entry in os.listdir(cur):
                    if entry.lower() == low:
                        matched = os.path.join(cur, entry)
                        break
            except OSError:
                pass
        cur = matched if matched else cand
    return drv, cur, FS_NO_ERROR


def attr_from_mode(mode: int) -> int:
    attr = 0
    if stat.S_ISDIR(mode):
        attr |= 0x10
    if (mode & 0o444) and not (mode & 0o222) and not (mode & 0o111):
        attr |= 0x01
    return attr


def encode_dos_entry(mode: int, size: int, lfn_match: int) -> bytes:
    buf = bytearray(52)
    buf[0x0B] = attr_from_mode(mode)
    buf[0x0C] = lfn_match
    fsz = 0 if stat.S_ISDIR(mode) else min(size, 0xFFFFFFFF)
    struct.pack_into("<I", buf, 0x1C, fsz)
    return bytes(buf)


def encode_wname(name: str, max_chars: int):
    if max_chars <= 0:
        return b"", 0
    if len(name) < max_chars:
        s = name
        lfn = 1
    else:
        s = name[: max_chars - 1]
        lfn = 0
    return (s + "\x00").encode("utf-16-le"), lfn


def parse_args(buf: bytes):
    if len(buf) < 24:
        return None
    d0, d1, w2, res, op_id, argc = struct.unpack_from("<IIIIII", buf, 0)
    if argc > 8:
        return None
    off = 24
    args = []
    end = min(len(buf), d1) if d1 >= 24 else len(buf)
    for _ in range(argc):
        if end - off < 4:
            return None
        alen = struct.unpack_from("<I", buf, off)[0]
        off += 4
        aligned = (alen + 3) & ~3
        if off + aligned > end:
            return None
        args.append(buf[off : off + alen])
        off += aligned
    return d0, d1, w2, res, op_id, args


def build_reply(d0: int, res: int, op_id: int, out_args) -> bytes:
    body = bytearray()
    body += struct.pack("<I", len(out_args))
    for arg in out_args:
        body += struct.pack("<I", len(arg))
        body += arg
        pad = ((len(arg) + 3) & ~3) - len(arg)
        if pad:
            body += b"\x00" * pad
    full_len = 20 + len(body)
    hdr = struct.pack(
        "<IIIII",
        d0 & ~FS_REQ_SEND_AGAIN,
        full_len,
        CCCI_CH_FS_TX,
        res,
        (op_id & 0xFFFF) | FS_API_RESP_ID,
    )
    return bytes(hdr + body)


def send_reply_frags(fd: int, full: bytes):
    payload = full[20:]
    if len(payload) <= FS_MAX_PKT_SIZE:
        os.write(fd, full)
        return
    d0, _d1, w2, res, op_id = struct.unpack_from("<IIIII", full, 0)
    off = 0
    while off < len(payload):
        chunk = payload[off : off + FS_MAX_PKT_SIZE]
        off += len(chunk)
        again = off < len(payload)
        fd0 = (d0 & ~FS_REQ_SEND_AGAIN) | (FS_REQ_SEND_AGAIN if again else 0)
        pkt = struct.pack("<IIIII", fd0, 20 + len(chunk), w2, res, op_id) + chunk
        os.write(fd, pkt)


class CcciFsd:
    def __init__(self, verbose=True):
        self.verbose = verbose
        self.handles = {}  # handle -> file obj or dict
        self.next_h = 1
        self.rx_slots = {i: {"wait": False, "buf": bytearray()} for i in range(5)}
        self.op_count = 0
        for d in DRIVE_ROOTS.values():
            if d.startswith("/tmp/"):
                os.makedirs(d, exist_ok=True)

    def _alloc_handle(self, obj) -> int:
        for _ in range(1024):
            h = self.next_h
            self.next_h = (self.next_h % 250) + 1
            if h not in self.handles:
                self.handles[h] = obj
                return h
        return FS_TOO_MANY_FILES

    def _open_path(self, path: str, flags: int) -> int:
        want_dir = bool(flags & FS_OPEN_DIR)
        if want_dir:
            if not os.path.isdir(path):
                return FS_FILE_NOT_FOUND
            return self._alloc_handle({"dir": path})
        ro = bool(flags & FS_READ_ONLY) and not (flags & (FS_CREATE | FS_CREATE_ALWAYS))
        os_flags = os.O_RDONLY if ro else os.O_RDWR
        if not ro:
            if flags & FS_CREATE_ALWAYS:
                os_flags |= os.O_CREAT | os.O_TRUNC
            elif flags & FS_CREATE:
                os_flags |= os.O_CREAT
            parent = os.path.dirname(path)
            if parent and not os.path.isdir(parent):
                try:
                    os.makedirs(parent, exist_ok=True)
                except OSError:
                    pass
        try:
            ffd = os.open(path, os_flags, 0o660)
        except OSError as exc:
            return errno_to_fs(exc.errno)
        return self._alloc_handle({"fd": ffd, "path": path, "ro": ro})

    def _close_handle(self, h: int) -> int:
        obj = self.handles.pop(h, None)
        if not obj:
            return FS_INVALID_FILE_HANDLE
        if "fd" in obj:
            try:
                os.close(obj["fd"])
            except OSError:
                pass
        return FS_NO_ERROR

    def _get_size(self, h: int):
        obj = self.handles.get(h)
        if not obj or "fd" not in obj:
            return FS_INVALID_FILE_HANDLE, 0
        try:
            st = os.fstat(obj["fd"])
            return FS_NO_ERROR, st.st_size
        except OSError as exc:
            return errno_to_fs(exc.errno), 0

    def _seek(self, h: int, offset: int, whence: int) -> int:
        obj = self.handles.get(h)
        if not obj or "fd" not in obj:
            return FS_INVALID_FILE_HANDLE
        if whence not in (0, 1, 2):
            return FS_PARAM_ERROR
        try:
            return os.lseek(obj["fd"], offset, whence)
        except OSError:
            return FS_INVALID_FILE_POS

    def _read(self, h: int, nbytes: int):
        obj = self.handles.get(h)
        if not obj or "fd" not in obj:
            return FS_INVALID_FILE_HANDLE, b""
        try:
            data = os.read(obj["fd"], nbytes)
            return FS_NO_ERROR, data
        except OSError as exc:
            return errno_to_fs(exc.errno), b""

    def _write(self, h: int, data: bytes):
        obj = self.handles.get(h)
        if not obj or "fd" not in obj:
            return FS_INVALID_FILE_HANDLE, 0
        if obj.get("ro"):
            return FS_READ_ONLY_ERROR, 0
        try:
            n = os.write(obj["fd"], data)
            return FS_NO_ERROR, n
        except OSError as exc:
            return errno_to_fs(exc.errno), 0

    def _find_scan(self, obj, max_chars: int):
        entries = obj["entries"]
        pat = obj["pat"].lower()
        while obj["idx"] < len(entries):
            name = entries[obj["idx"]]
            obj["idx"] += 1
            if not fnmatch.fnmatch(name.lower(), pat):
                continue
            full = os.path.join(obj["dir"], name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            wname, lfn = encode_wname(name, max_chars)
            dos = encode_dos_entry(st.st_mode, st.st_size, lfn)
            return FS_NO_ERROR, dos, wname
        return FS_NO_MORE_FILES, bytes(52), b""

    def handle_full_req(self, full: bytes) -> bytes:
        parsed = parse_args(full)
        if not parsed:
            return b""
        d0, _d1, _w2, res, op, args = parsed
        self.op_count += 1
        out = []
        log_detail = ""

        if op in (OP_OPEN, OP_OPENHINT):
            if len(args) < 2 or len(args[1]) < 4:
                ret = FS_PARAM_ERROR
            else:
                _drv, path, perr = resolve_path(args[0])
                flags = struct.unpack_from("<I", args[1], 0)[0]
                if perr != FS_NO_ERROR:
                    ret = perr
                else:
                    ret = self._open_path(path, flags)
                log_detail = f"{path} flags=0x{flags:x} -> {ret}"
            out.append(struct.pack("<i", ret))
            if op == OP_OPENHINT:
                out.append(args[2][:8] if len(args) >= 3 and len(args[2]) >= 8 else bytes(8))

        elif op == OP_CLOSE:
            h = struct.unpack_from("<I", args[0], 0)[0] if args and len(args[0]) >= 4 else 0
            ret = self._close_handle(h)
            out.append(struct.pack("<i", ret))
            log_detail = f"h={h} -> {ret}"

        elif op == OP_CLOSEALL:
            for h in list(self.handles.keys()):
                self._close_handle(h)
            out.append(struct.pack("<i", FS_NO_ERROR))

        elif op == OP_GETFILESIZE:
            h = struct.unpack_from("<I", args[0], 0)[0] if args and len(args[0]) >= 4 else 0
            ret, sz = self._get_size(h)
            out.append(struct.pack("<i", ret))
            out.append(struct.pack("<I", sz))
            log_detail = f"h={h} -> {ret} sz={sz}"

        elif op == OP_SEEK:
            if len(args) < 3:
                ret = FS_PARAM_ERROR
            else:
                h, off_i, wh = (
                    struct.unpack_from("<I", args[0], 0)[0],
                    struct.unpack_from("<i", args[1], 0)[0],
                    struct.unpack_from("<I", args[2], 0)[0],
                )
                ret = self._seek(h, off_i, wh)
                log_detail = f"h={h} off={off_i} w={wh} -> {ret}"
            out.append(struct.pack("<i", ret))

        elif op == OP_READ:
            if len(args) < 2:
                ret, data = FS_PARAM_ERROR, b""
            else:
                h = struct.unpack_from("<I", args[0], 0)[0]
                n = min(struct.unpack_from("<I", args[1], 0)[0], 16384)
                ret, data = self._read(h, n)
                log_detail = f"h={h} req={n} -> {ret} got={len(data)}"
            out.append(struct.pack("<i", ret))
            out.append(struct.pack("<I", len(data)))
            out.append(data)

        elif op == OP_WRITE:
            if len(args) < 3:
                ret, n = FS_PARAM_ERROR, 0
            else:
                h = struct.unpack_from("<I", args[0], 0)[0]
                req_n = struct.unpack_from("<I", args[2], 0)[0]
                ret, n = self._write(h, args[1][:req_n])
                log_detail = f"h={h} req={req_n} -> {ret} wr={n}"
            out.append(struct.pack("<i", ret))
            out.append(struct.pack("<I", n))

        elif op == OP_CREATEDIR:
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            if perr != FS_NO_ERROR:
                ret = perr
            else:
                try:
                    os.mkdir(path, 0o770)
                    ret = FS_NO_ERROR
                except OSError as exc:
                    ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))
            log_detail = f"mkdir {path} -> {ret}"

        elif op == OP_REMOVEDIR:
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            if perr != FS_NO_ERROR:
                ret = perr
            else:
                try:
                    os.rmdir(path)
                    ret = FS_NO_ERROR
                except OSError as exc:
                    ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))

        elif op == OP_DELETE:
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            if perr != FS_NO_ERROR:
                ret = perr
            else:
                try:
                    os.unlink(path)
                    ret = FS_NO_ERROR
                except OSError as exc:
                    ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))

        elif op == OP_XDELETE:
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            ret = FS_NO_ERROR
            if perr != FS_NO_ERROR:
                ret = perr
            elif os.path.isdir(path):
                for e in os.listdir(path):
                    ep = os.path.join(path, e)
                    try:
                        if os.path.isdir(ep):
                            shutil.rmtree(ep)
                        else:
                            os.unlink(ep)
                    except OSError:
                        pass
            elif os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError as exc:
                    ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))

        elif op in (OP_RENAME, OP_MOVE):
            if len(args) < 2:
                ret = FS_PARAM_ERROR
            else:
                _d1, p1, e1 = resolve_path(args[0])
                _d2, p2, e2 = resolve_path(args[1])
                if e1 != FS_NO_ERROR:
                    ret = e1
                elif e2 != FS_NO_ERROR:
                    ret = e2
                else:
                    try:
                        if op == OP_MOVE and os.path.isfile(p1):
                            os.makedirs(os.path.dirname(p2), exist_ok=True)
                            shutil.copy2(p1, p2)
                            flags = struct.unpack_from("<I", args[2], 0)[0] if len(args) >= 3 and len(args[2]) >= 4 else 2
                            if flags & 2:
                                os.unlink(p1)
                        else:
                            os.rename(p1, p2)
                        ret = FS_NO_ERROR
                    except OSError as exc:
                        ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))

        elif op == OP_GETATTRIBUTES:
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            if perr != FS_NO_ERROR:
                ret = perr
            else:
                try:
                    ret = attr_from_mode(os.lstat(path).st_mode)
                except OSError as exc:
                    ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))
            log_detail = f"attr {path} -> {ret}"

        elif op == OP_GETFILEDETAIL:
            detail = bytes(24)
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            if perr != FS_NO_ERROR:
                ret = perr
            else:
                try:
                    st = os.lstat(path)
                    detail = struct.pack("<QQQ", int(st.st_mtime), int(st.st_atime), int(st.st_ctime))
                    ret = FS_NO_ERROR
                except OSError as exc:
                    ret = errno_to_fs(exc.errno)
            out.append(struct.pack("<i", ret))
            out.append(detail)

        elif op == OP_FINDFIRST:
            dos = bytes(52)
            wname = b""
            if len(args) < 4:
                ret = FS_PARAM_ERROR
            else:
                _drv, path, perr = resolve_path(args[0])
                max_chars = min(struct.unpack_from("<I", args[3], 0)[0], 256)
                if perr != FS_NO_ERROR:
                    ret = perr
                else:
                    dpath = os.path.dirname(path)
                    pat = os.path.basename(path) or "*"
                    if not os.path.isdir(dpath):
                        ret = FS_PATH_NOT_FOUND
                    else:
                        try:
                            entries = sorted(os.listdir(dpath))
                            obj = {"dir": dpath, "pat": pat, "entries": entries, "idx": 0}
                            rc, dos, wname = self._find_scan(obj, max_chars)
                            if rc == FS_NO_ERROR:
                                ret = self._alloc_handle(obj)
                            else:
                                ret = rc
                        except OSError as exc:
                            ret = errno_to_fs(exc.errno)
                log_detail = f"findfirst {path} -> {ret}"
            out.append(struct.pack("<i", ret))
            out.append(dos)
            out.append(wname)

        elif op == OP_FINDNEXT:
            dos = bytes(52)
            wname = b""
            if len(args) < 2:
                ret = FS_PARAM_ERROR
            else:
                h = struct.unpack_from("<I", args[0], 0)[0]
                max_chars = min(struct.unpack_from("<I", args[1], 0)[0], 256)
                obj = self.handles.get(h)
                if not obj or "entries" not in obj:
                    ret = FS_INVALID_FILE_HANDLE
                else:
                    ret, dos, wname = self._find_scan(obj, max_chars)
            out.append(struct.pack("<i", ret))
            out.append(dos)
            out.append(wname)

        elif op == OP_FINDCLOSE:
            h = struct.unpack_from("<I", args[0], 0)[0] if args and len(args[0]) >= 4 else 0
            ret = self._close_handle(h)
            out.append(struct.pack("<i", ret))

        elif op == OP_GETDRIVE:
            out.append(struct.pack("<i", ord("Z")))
            log_detail = "-> 'Z'"

        elif op == OP_GETCLUSTERSIZE:
            out.append(struct.pack("<i", 4096))

        elif op == OP_GETDISKINFO:
            di = bytearray(84)
            drv = "Z"
            if args:
                s = decode_wstr(args[0])
                if s:
                    drv = s[0].upper()
            root = DRIVE_ROOTS.get(drv)
            if root and os.path.isdir(root):
                stv = os.statvfs(root)
                spc = max(1, stv.f_bsize // 512)
                di[0x18] = ord(drv)
                di[0x19] = 0
                struct.pack_into("<I", di, 0x30, 512)
                struct.pack_into("<I", di, 0x34, spc)
                struct.pack_into("<I", di, 0x38, min(stv.f_blocks, 0xFFFFFFFF))
                struct.pack_into("<I", di, 0x40, min(stv.f_bavail, 0xFFFFFFFF))
                ret = FS_NO_ERROR
            else:
                ret = FS_DRIVE_NOT_FOUND
            out.append(struct.pack("<i", ret))
            out.append(bytes(di))
            log_detail = f"diskinfo {drv}: -> {ret}"

        elif op == OP_CMPT_READ:
            ret_bmp = 0
            fs_ret = FS_PARAM_ERROR
            file_sz = 0
            data = b""
            if len(args) >= 2 and len(args[1]) >= 40:
                _drv, path, perr = resolve_path(args[0])
                para = args[1]
                opid_map = struct.unpack_from("<I", para, 0x00)[0]
                flag = struct.unpack_from("<I", para, 0x0C)[0]
                offset = struct.unpack_from("<i", para, 0x14)[0]
                whence = struct.unpack_from("<I", para, 0x18)[0]
                req_len = min(struct.unpack_from("<I", para, 0x20)[0], 16384)
                if perr != FS_NO_ERROR:
                    fs_ret = perr
                elif opid_map & CMPT_OPEN:
                    h = self._open_path(path, flag)
                    if h < 0:
                        fs_ret = h
                    else:
                        ret_bmp |= CMPT_OPEN
                        fs_ret = FS_NO_ERROR
                        if opid_map & CMPT_GETFILESIZE:
                            rc, file_sz = self._get_size(h)
                            if rc < 0:
                                fs_ret = rc
                            else:
                                ret_bmp |= CMPT_GETFILESIZE
                        if fs_ret == FS_NO_ERROR and (opid_map & CMPT_SEEK):
                            pos = self._seek(h, offset, whence)
                            if pos < 0:
                                fs_ret = pos
                            else:
                                ret_bmp |= CMPT_SEEK
                        if fs_ret == FS_NO_ERROR and (opid_map & CMPT_READ):
                            rc, data = self._read(h, req_len)
                            if rc < 0:
                                fs_ret = rc
                            else:
                                ret_bmp |= CMPT_READ
                        rc = self._close_handle(h)
                        if fs_ret == FS_NO_ERROR:
                            if rc < 0:
                                fs_ret = rc
                            else:
                                ret_bmp |= CMPT_CLOSE
                log_detail = f"cmpt_read {path} map=0x{opid_map:x} -> {fs_ret} sz={file_sz} rd={len(data)}"
            out.append(struct.pack("<Ii", ret_bmp, fs_ret))
            out.append(struct.pack("<I", file_sz))
            out.append(struct.pack("<I", len(data)))
            out.append(data)

        elif op == OP_CMPT_WRITE:
            ret_bmp = 0
            fs_ret = FS_PARAM_ERROR
            h_out = -1
            act_wr = 0
            if len(args) >= 2 and len(args[1]) >= 44:
                _drv, path, perr = resolve_path(args[0])
                para = args[1]
                opid_map = struct.unpack_from("<I", para, 0x00)[0]
                flag = struct.unpack_from("<I", para, 0x0C)[0]
                offset = struct.unpack_from("<i", para, 0x10)[0]
                whence = struct.unpack_from("<I", para, 0x14)[0]
                req_len = struct.unpack_from("<I", para, 0x1C)[0]
                in_h = struct.unpack_from("<i", para, 0x20)[0]
                if perr != FS_NO_ERROR:
                    fs_ret = perr
                else:
                    if in_h < 0:
                        h = self._open_path(path, flag)
                        if h < 0:
                            fs_ret = h
                        else:
                            h_out = h
                            ret_bmp |= CMPT_OPEN
                            fs_ret = FS_NO_ERROR
                    else:
                        h = in_h
                        h_out = h
                        fs_ret = FS_NO_ERROR
                    if fs_ret == FS_NO_ERROR and (opid_map & CMPT_SEEK):
                        pos = self._seek(h, offset, whence)
                        if pos < 0:
                            fs_ret = pos
                        else:
                            ret_bmp |= CMPT_SEEK
                    if fs_ret == FS_NO_ERROR and (opid_map & CMPT_WRITE):
                        wdata = args[2][:req_len] if len(args) >= 3 else b""
                        rc, act_wr = self._write(h, wdata)
                        if rc < 0:
                            fs_ret = rc
                        else:
                            ret_bmp |= CMPT_WRITE
                    if (opid_map & CMPT_CLOSE) and h_out >= 0:
                        rc = self._close_handle(h_out)
                        if fs_ret == FS_NO_ERROR:
                            if rc < 0:
                                fs_ret = rc
                            else:
                                ret_bmp |= CMPT_CLOSE
                log_detail = f"cmpt_write {path} map=0x{opid_map:x} -> {fs_ret} wr={act_wr}"
            out.append(struct.pack("<Ii", ret_bmp, fs_ret))
            out.append(struct.pack("<i", h_out))
            out.append(struct.pack("<I", act_wr))

        elif op in (OP_LOCKFAT, OP_UNLOCKALL, OP_SHUTDOWN, OP_CLEARDISKFLAG, OP_SETDISKFLAG):
            out.append(struct.pack("<i", FS_NO_ERROR))

        elif op == OP_RESTORE:
            _drv, path, perr = resolve_path(args[0]) if args else (None, None, FS_PARAM_ERROR)
            ret = FS_NO_ERROR if (perr == FS_NO_ERROR and os.path.exists(path)) else FS_FILE_NOT_FOUND
            out.append(struct.pack("<i", ret))
            log_detail = f"restore {path} -> {ret}"

        elif op in (OP_OTP_READ, OP_OTP_QUERYLEN):
            out.append(struct.pack("<i", FS_ACCESS_DENIED))
            out.append(struct.pack("<I", 0))

        elif op in (OP_OTP_WRITE, OP_OTP_LOCK, OP_BIN_REGION_ACCESS):
            out.append(struct.pack("<i", FS_ACCESS_DENIED))

        else:
            out.append(struct.pack("<i", FS_UNSUPPORTED_FUNC))
            log_detail = f"UNSUPPORTED op=0x{op:04x}"

        if self.verbose and (self.op_count <= 40 or self.op_count >= 4480 or (self.op_count % 500 == 0) or "UNSUPPORTED" in log_detail):
            print(f"[fsd #{self.op_count}] op=0x{op:04x} slot={res} {log_detail}", flush=True)
        return build_reply(d0, res, op, out)

    def feed_pkt(self, fd: int, pkt: bytes):
        if len(pkt) < 20:
            return
        d0, d1, w2, res = struct.unpack_from("<IIII", pkt, 0)
        ch = w2 & 0xFFFF
        if ch != CCCI_CH_FS_RX or res >= 5:
            return
        plen = min(len(pkt), d1) if d1 >= 20 else len(pkt)
        slot = self.rx_slots[res]
        again = bool(d0 & FS_REQ_SEND_AGAIN)
        if again:
            if not slot["wait"]:
                slot["buf"] = bytearray(pkt[:plen])
                slot["wait"] = True
            else:
                slot["buf"] += pkt[20:plen]
            return
        if not slot["wait"]:
            full = pkt[:plen]
        else:
            slot["buf"] += pkt[20:plen]
            full = bytearray(slot["buf"])
            full[0:16] = pkt[0:16]
            struct.pack_into("<I", full, 4, len(full))
            slot["wait"] = False
            slot["buf"] = bytearray()
            full = bytes(full)
        reply = self.handle_full_req(full)
        if reply:
            send_reply_frags(fd, reply)


def main():
    print("ccci_fsd.py starting, waiting for /dev/ccci_fs0 ...", flush=True)
    while not os.path.exists(DEV_PATH):
        time.sleep(0.05)
    fd = os.open(DEV_PATH, os.O_RDWR)
    print(f"ccci_fsd.py opened {DEV_PATH} (fd={fd})", flush=True)
    fsd = CcciFsd(verbose=True)
    while True:
        r, _, _ = select.select([fd], [], [], 1.0)
        if not r:
            continue
        try:
            pkt = os.read(fd, 4096)
        except OSError as exc:
            print(f"ccci_fsd.py read err: {exc}", flush=True)
            break
        if not pkt:
            print("ccci_fsd.py EOF (device closed/removed)", flush=True)
            break
        fsd.feed_pkt(fd, pkt)
    os.close(fd)


if __name__ == "__main__":
    main()

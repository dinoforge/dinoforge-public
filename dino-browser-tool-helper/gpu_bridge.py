import ctypes as c
import json
import msvcrt
import os
import re
import struct
import subprocess
import sys
import time
import uuid
from pathlib import Path
from ctypes import wintypes as w

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "bridge.json"
PENDING = ROOT / "pending.json"
LEASE = ROOT / "acceleration.json"
LOCK = ROOT / "launch.lock"
WHALE = Path(r"C:\Program Files\Naver\Naver Whale\Application\whale.exe")

class GUID(c.Structure):
    _fields_ = [('Data1', w.DWORD), ('Data2', w.WORD), ('Data3', w.WORD), ('Data4', c.c_ubyte * 8)]

class LUID(c.Structure):
    _fields_ = [('LowPart', w.DWORD), ('HighPart', w.LONG)]

class DESC(c.Structure):
    _fields_ = [('Description', c.c_wchar * 128), ('VendorId', w.UINT), ('DeviceId', w.UINT),
                ('SubSysId', w.UINT), ('Revision', w.UINT), ('DedicatedVideoMemory', c.c_size_t),
                ('DedicatedSystemMemory', c.c_size_t), ('SharedSystemMemory', c.c_size_t),
                ('AdapterLuid', LUID), ('Flags', w.UINT)]

def adapters():
    def method(obj, index, restype, *args):
        table = c.cast(obj, c.POINTER(c.POINTER(c.c_void_p))).contents
        return c.WINFUNCTYPE(restype, c.c_void_p, *args)(table[index])
    iid = GUID.from_buffer_copy(uuid.UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    factory = c.c_void_p()
    create = c.WinDLL("dxgi.dll").CreateDXGIFactory1
    create.argtypes = [c.POINTER(GUID), c.POINTER(c.c_void_p)]
    create.restype = w.HRESULT
    if create(c.byref(iid), c.byref(factory)) != 0:
        raise RuntimeError("DXGI initialization failed")
    rows = []
    try:
        for index in range(32):
            adapter = c.c_void_p()
            hr = method(factory, 12, w.HRESULT, w.UINT, c.POINTER(c.c_void_p))(factory, index, c.byref(adapter))
            if hr != 0:
                break
            try:
                desc = DESC()
                if method(adapter, 10, w.HRESULT, c.POINTER(DESC))(adapter, c.byref(desc)) != 0:
                    continue
                if desc.Flags & 2:  # software adapter
                    continue
                key = f"{desc.VendorId:04x}:{desc.DeviceId:04x}:{desc.SubSysId:08x}"
                label = desc.Description.strip()
                if desc.VendorId == 0x1002 and desc.DeviceId == 0x1638:
                    label = "내장 GPU · " + label
                elif desc.VendorId == 0x1002 and desc.DeviceId == 0x6fdf:
                    label = "외장 GPU · " + label
                rows.append({"id": key, "label": label,
                             "luid": f"{desc.AdapterLuid.HighPart},{desc.AdapterLuid.LowPart}"})
            finally:
                method(adapter, 2, w.ULONG)(adapter)
    finally:
        method(factory, 2, w.ULONG)(factory)
    return [row for row in rows if sum(x["id"] == row["id"] for x in rows) == 1]

def gpu_mode(mode):
    if mode == "auto":
        return None
    found = [x for x in adapters() if x["id"] == mode]
    if len(found) != 1:
        raise ValueError("선택한 GPU를 찾을 수 없습니다.")
    return found[0]

def local_state():
    return Path(os.environ["LOCALAPPDATA"]) / "Naver" / "Naver Whale" / "User Data" / "Local State"

def get_accel(path):
    v = json.loads(path.read_bytes().decode("utf-8-sig"))["hardware_acceleration_mode"]["enabled"]
    if not isinstance(v, bool):
        raise ValueError("Unexpected acceleration setting")
    return v

def set_accel(path, target):
    raw = path.read_bytes()
    parsed = json.loads(raw.decode("utf-8-sig"))
    old = parsed["hardware_acceleration_mode"]["enabled"]
    if not isinstance(old, bool):
        raise ValueError("Unexpected acceleration setting")
    if old == target:
        return old
    pattern = rb'("hardware_acceleration_mode"\s*:\s*\{\s*"enabled"\s*:\s*)(true|false)\b'
    new, n = re.subn(pattern, lambda m: m.group(1) + (b"true" if target else b"false"), raw)
    parsed["hardware_acceleration_mode"]["enabled"] = target
    if n != 1 or json.loads(new.decode("utf-8-sig")) != parsed:
        raise ValueError("Unrecognized preference format")
    tmp = path.with_name("Local State.wvg-" + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as handle:
            handle.write(new)
            handle.flush()
            os.fsync(handle.fileno())
        if path.read_bytes() != raw:
            raise RuntimeError("Browser settings changed")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return old

def atomic_json(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex)
    try:
        with temporary.open("x", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)

def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))

class ENTRY(c.Structure):
    _fields_ = [("dwSize", w.DWORD), ("cntUsage", w.DWORD), ("th32ProcessID", w.DWORD),
                ("th32DefaultHeapID", c.c_size_t), ("th32ModuleID", w.DWORD),
                ("cntThreads", w.DWORD), ("th32ParentProcessID", w.DWORD),
                ("pcPriClassBase", w.LONG), ("dwFlags", w.DWORD), ("szExeFile", w.WCHAR * 260)]

def whale_running():
    k = c.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.Process32FirstW.argtypes = [w.HANDLE, c.POINTER(ENTRY)]
    k.Process32NextW.argtypes = [w.HANDLE, c.POINTER(ENTRY)]
    k.CloseHandle.argtypes = [w.HANDLE]
    snapshot = k.CreateToolhelp32Snapshot(2, 0)
    if snapshot == c.c_void_p(-1).value:
        raise OSError(c.get_last_error())
    try:
        entry = ENTRY()
        entry.dwSize = c.sizeof(entry)
        ok = k.Process32FirstW(snapshot, c.byref(entry))
        while ok:
            if entry.szExeFile.casefold() == "whale.exe":
                return True
            ok = k.Process32NextW(snapshot, c.byref(entry))
        if c.get_last_error() != 18:
            raise OSError(c.get_last_error())
        return False
    finally:
        k.CloseHandle(snapshot)

def restore(path):
    if not LEASE.exists():
        return
    prior = read_json(LEASE)["original"]
    if not isinstance(prior, bool):
        raise ValueError("Invalid recovery marker")
    if whale_running():
        raise RuntimeError("Whale is still running")
    if get_accel(path) is True and prior is False:
        set_accel(path, False)
    LEASE.unlink(missing_ok=True)

def show(message):
    c.windll.user32.MessageBoxW(None, message, "Write & Video Guard", 0x30)

def launch_worker(token):
    deadline = time.monotonic() + 180
    claimed = False
    try:
        config = read_json(CONFIG)
        if not config.get("allow_apply") or not WHALE.is_file():
            return
        while time.monotonic() < deadline:
            try:
                if read_json(PENDING)["token"] != token:
                    return
            except FileNotFoundError:
                return
            if whale_running():
                time.sleep(0.75)
                continue
            with LOCK.open("a+b") as lock:
                lock.seek(0)
                if not lock.read(1):
                    lock.write(b"\0")
                    lock.flush()
                lock.seek(0)
                try:
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                except OSError:
                    time.sleep(0.75)
                    continue
                try:
                    if whale_running():
                        continue
                    try:
                        command = read_json(PENDING)
                        if command["token"] != token:
                            return
                        PENDING.unlink()
                    except FileNotFoundError:
                        return
                    claimed = True
                    path = local_state()
                    restore(path)
                    selection = gpu_mode(command["mode"])
                    args = [str(WHALE)]
                    if selection:
                        original = get_accel(path)
                        atomic_json(LEASE, {"original": original})
                        if whale_running():
                            raise RuntimeError("Whale started concurrently")
                        set_accel(path, True)
                        args.append("--use-adapter-luid=" + selection["luid"])
                    if whale_running():
                        raise RuntimeError("Whale started concurrently")
                    try:
                        subprocess.Popen(args, close_fds=True)
                        time.sleep(5)
                        while whale_running():
                            time.sleep(2)
                    finally:
                        if not whale_running():
                            restore(path)
                    return
                finally:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        show("3분 이내에 웨일이 완전히 종료되지 않아 GPU 변경을 취소했습니다.")
    except Exception:
        try:
            if not whale_running() and LEASE.exists():
                restore(local_state())
        except Exception:
            pass
        show("GPU 설정을 적용하지 못했습니다. 웨일을 완전히 종료한 뒤 다시 시도해 주세요.")
    finally:
        if not claimed:
            try:
                if read_json(PENDING)["token"] == token:
                    PENDING.unlink()
            except (OSError, ValueError, KeyError):
                pass

def request(message, origin):
    cfg = read_json(CONFIG)
    if origin not in cfg["origins"]:
        return {"ok": False, "error": "허용되지 않은 확장입니다."}
    if not isinstance(message, dict):
        return {"ok": False, "error": "잘못된 요청입니다."}
    action = message.get("action")
    if action == "status" and set(message) == {"action"}:
        pending = None
        if PENDING.exists():
            try:
                record = read_json(PENDING)
                if time.time() - record["created"] <= 180:
                    pending = record["mode"]
            except (OSError, ValueError, KeyError):
                pass
        return {"ok": True, "adapters": [{"id": x["id"], "label": x["label"]} for x in adapters()],
                "pending": pending, "canApply": cfg.get("allow_apply") is True}
    if action == "cancel" and set(message) == {"action"} and cfg.get("allow_apply") is True:
        try:
            PENDING.unlink()
        except FileNotFoundError:
            return {"ok": False, "error": "이미 적용이 시작되었거나 대기 중인 변경이 없습니다."}
        return {"ok": True}
    if action == "apply" and set(message) == {"action", "mode"} and cfg.get("allow_apply") is True:
        mode = message["mode"]
        if not isinstance(mode, str):
            raise ValueError("Invalid mode")
        gpu_mode(mode)
        if not WHALE.is_file() or not local_state().is_file():
            raise ValueError("Whale not installed")
        if PENDING.exists():
            # Never replace an active pending request: explicit cancellation first.
            if time.time() - read_json(PENDING)["created"] <= 180:
                return {"ok": False, "error": "이미 대기 중입니다. 먼저 취소해 주세요."}
            PENDING.unlink()
        token = uuid.uuid4().hex
        record = {"token": token, "mode": mode, "created": time.time()}
        with PENDING.open("x", encoding="utf-8") as fh:
            json.dump(record, fh)
        try:
            pythonw = Path(sys.executable).with_name("pythonw.exe")
            subprocess.Popen([str(pythonw), str(Path(__file__).resolve()), "--worker", token],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             close_fds=True, creationflags=subprocess.CREATE_BREAKAWAY_FROM_JOB | subprocess.DETACHED_PROCESS)
        except Exception:
            PENDING.unlink(missing_ok=True)
            raise
        return {"ok": True, "pending": mode}
    return {"ok": False, "error": "지원하지 않는 요청입니다."}

def native(origin):
    try:
        prefix = sys.stdin.buffer.read(4)
        if len(prefix) != 4:
            return
        size = struct.unpack("<I", prefix)[0]
        if not 0 < size <= 4096:
            return
        data = sys.stdin.buffer.read(size)
        if len(data) != size:
            return
        result = request(json.loads(data.decode("utf-8")), origin)
    except Exception:
        result = {"ok": False, "error": "GPU 도우미 요청을 처리할 수 없습니다."}
    payload = json.dumps(result, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(struct.pack("<I", len(payload)) + payload)
    sys.stdout.buffer.flush()

if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker" and re.fullmatch("[0-9a-f]{32}", sys.argv[2]):
        launch_worker(sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1].startswith("chrome-extension://"):
        native(sys.argv[1])



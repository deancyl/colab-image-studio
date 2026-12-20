"""Windows Desktop Shell: Edge/Chrome --app launcher, single-instance guard, port fallback, tray."""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import uvicorn
from fastapi import FastAPI

try:
    from .storage_utils import append_bounded_log, atomic_write_text, safe_read_json
except (ImportError, ValueError):
    from core.storage_utils import append_bounded_log, atomic_write_text, safe_read_json  # type: ignore


@dataclass
class AppShellConfig:
    app_id: str
    app_title: str
    app_subtitle: str
    mutex_name: str
    default_port: int = 18792
    tray_icon_name: str = "ColabImageStudio"


_BUILD_ID_CACHE: Dict[str, tuple[float, Dict[str, str]]] = {}
_BUILD_ID_TTL_SEC = 1.0


def _hash_dir_files(src_dir: Path, watched_exts: set[str]) -> str:
    h = hashlib.sha256()
    root = Path(src_dir)
    if not root.exists():
        return ""
    skip_dirs = {"__pycache__", ".pytest_cache", ".git", "node_modules"}
    matched: list[Path] = []
    for cur_root, dirs, files in os.walk(root):
        dirs[:] = sorted([d for d in dirs if d not in skip_dirs])
        for fname in sorted(files):
            p = Path(cur_root) / fname
            if p.suffix.lower() in watched_exts:
                matched.append(p)
    for p in sorted(matched, key=lambda x: x.relative_to(root).as_posix()):
        try:
            st = p.stat()
            rel = p.relative_to(root).as_posix()
            h.update(f"{rel}:{st.st_mtime_ns}:{st.st_size};".encode("utf-8"))
        except OSError:
            continue
    return h.hexdigest()[:12]


def compute_split_build_ids(src_dir: Path, *, use_cache: bool = True) -> Dict[str, str]:
    """Compute separate hashes for backend (.py) and frontend (.html/.js/.css) assets with short TTL cache."""
    key = str(Path(src_dir).resolve())
    now = time.monotonic()
    if use_cache:
        cached = _BUILD_ID_CACHE.get(key)
        if cached and (now - cached[0]) < _BUILD_ID_TTL_SEC:
            return dict(cached[1])
    backend_id = _hash_dir_files(src_dir, {".py"})
    frontend_id = _hash_dir_files(src_dir, {".html", ".js", ".css"})
    combined = hashlib.sha256(f"{backend_id}:{frontend_id}".encode("utf-8")).hexdigest()[:12]
    res = {
        "build_id": combined,
        "backend_build_id": backend_id,
        "frontend_build_id": frontend_id,
    }
    _BUILD_ID_CACHE[key] = (now, res)
    return dict(res)


def compute_disk_build_id(src_dir: Path) -> str:
    return compute_split_build_ids(src_dir, use_cache=False)["build_id"]


def load_shell_config(config_file: Path, data_dir: Path, defaults: Dict[str, Any]) -> Dict[str, Any]:
    cfg = dict(defaults)
    loaded = safe_read_json(config_file)
    if isinstance(loaded, dict):
        cfg.update(loaded)
    local_override = safe_read_json(data_dir / "local_config.json")
    if isinstance(local_override, dict):
        cfg.update(local_override)
    return cfg


def _local_urlopen(url_or_req: Any, timeout: float = 2.0):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(url_or_req, timeout=timeout)


def probe_local_health(port: int, app_id: str, timeout: float = 1.5) -> bool:
    try:
        with _local_urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("app_id") == app_id and bool(data.get("ok"))
    except Exception:
        return False


def find_available_port(preferred: int, max_tries: int = 20) -> int:
    for offset in range(max_tries):
        cand = int(preferred) + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", cand))
                return cand
            except OSError:
                continue
    return int(preferred)


def _force_window_foreground(hwnd: int) -> None:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.ShowWindow(hwnd, 9 if user32.IsIconic(hwnd) else 5)
    fg_hwnd = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0
    attached = bool(fg_tid and fg_tid != cur_tid and user32.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        user32.AllowSetForegroundWindow(0xFFFFFFFF)
        user32.BringWindowToTop(hwnd)
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0043)
        user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0043)
        user32.SetForegroundWindow(hwnd)
        with contextlib.suppress(Exception):
            user32.SwitchToThisWindow(hwnd, True)
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def focus_existing_gui_window(app_title: str) -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        found: List[tuple] = []
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if buf.value.startswith(app_title):
                        if not user32.IsIconic(hwnd):
                            rect = wt.RECT()
                            user32.GetWindowRect(hwnd, ctypes.byref(rect))
                            if (rect.right - rect.left) < 200 or (rect.bottom - rect.top) < 150:
                                return True
                        found.append((hwnd, buf.value))
                        return False
            return True

        user32.EnumWindows(EnumWindowsProc(callback), 0)
        if found:
            _force_window_foreground(found[0][0])
            return True
    except Exception:
        pass
    return False


def _find_chromium_browsers(data_dir: Path) -> List[tuple]:
    edge_p = str(data_dir / "edge-profile")
    chrome_p = str(data_dir / "chrome-profile")
    candidates = [
        ("edge", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", edge_p),
        ("edge", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", edge_p),
        ("edge", os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"), edge_p),
        ("chrome", r"C:\Program Files\Google\Chrome\Application\chrome.exe", chrome_p),
        ("chrome", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", chrome_p),
        ("chrome", os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"), chrome_p),
    ]
    found, seen = [], set()
    for name, exe_path, profile_dir in candidates:
        if name not in seen and exe_path and os.path.isfile(exe_path):
            found.append((name, exe_path, profile_dir))
            seen.add(name)
    return found


def launch_edge_app(url: str, *, app_title: str, data_dir: Path, log_fn: Callable[[str], None]) -> bool:
    if focus_existing_gui_window(app_title):
        return True
    for name, exe_path, profile_dir in _find_chromium_browsers(data_dir):
        try:
            os.makedirs(profile_dir, exist_ok=True)
            cmd = [
                exe_path,
                f"--app={url}",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-background-mode",
                "--new-window",
                "--window-size=1480,960",
            ]
            # Never pass CREATE_NO_WINDOW to GUI browser host
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            log_fn(f"Launched {name} --app window -> {url}")
            return True
        except Exception as exc:
            log_fn(f"Failed to launch {name}: {exc}")
    webbrowser.open(url)
    return True


def ensure_valid_stdio(logs_dir: Path) -> None:
    """Redirect None stdout/stderr under pythonw.exe so uvicorn and logging never crash on isatty()."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    stdio_log = logs_dir / "desktop_stdio.log"
    if sys.stdout is None:
        sys.stdout = open(stdio_log, "a", encoding="utf-8", errors="replace")
    if sys.stderr is None:
        sys.stderr = open(stdio_log, "a", encoding="utf-8", errors="replace")


def build_uvicorn_config(app: FastAPI, port: int) -> uvicorn.Config:
    """Build a pythonw-safe uvicorn Config without TTY-dependent default logging formatters."""
    return uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", log_config=None)


def acquire_single_instance_mutex(mutex_name: str, runtime_state: Dict[str, Any]) -> bool:
    """Acquire a Windows named mutex to prevent duplicate background instances."""
    if os.name != "nt":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.CreateMutexW(None, False, str(mutex_name))
        if not handle:
            return True
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            with contextlib.suppress(Exception):
                kernel32.CloseHandle(handle)
            return False
        runtime_state["mutex_handle"] = handle
        return True
    except Exception:
        return True


def wake_existing_instance(shell_cfg: AppShellConfig, data_dir: Path, log_fn: Callable[[str], None]) -> bool:
    """Ask an already-running instance to bring its GUI window to foreground, or open it directly."""
    port_file = data_dir / "active_port.txt"
    port = shell_cfg.default_port
    if port_file.is_file():
        with contextlib.suppress(Exception):
            port = int(port_file.read_text(encoding="utf-8-sig").strip())
    if probe_local_health(port, shell_cfg.app_id, timeout=1.5):
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/system/open-gui", data=b"{}", method="POST")
            req.add_header("Content-Type", "application/json")
            with _local_urlopen(req, timeout=2.0) as resp:
                if resp.status == 200:
                    log_fn(f"Woke existing {shell_cfg.app_title} instance on port {port}")
                    return True
        except Exception:
            pass
        return launch_edge_app(
            f"http://127.0.0.1:{port}",
            app_title=shell_cfg.app_title,
            data_dir=data_dir,
            log_fn=log_fn,
        )
    return focus_existing_gui_window(shell_cfg.app_title)


def build_tray_icon_image(assets_dir: Optional[Path] = None) -> Any:
    """Load the app .ico for the tray icon, falling back to a crisp Pillow-drawn icon."""
    from PIL import Image, ImageDraw

    if assets_dir is not None:
        ico_path = Path(assets_dir) / "colab-image-studio.ico"
        if ico_path.is_file():
            try:
                with Image.open(ico_path) as im:
                    return im.convert("RGBA").resize((64, 64))
            except Exception:
                pass
    img = Image.new("RGBA", (64, 64), (15, 23, 42, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((4, 4, 60, 60), radius=14, fill=(99, 102, 241, 255))
    draw.ellipse((16, 16, 48, 48), outline=(255, 255, 255, 255), width=4)
    draw.polygon([(24, 40), (32, 24), (42, 40)], fill=(199, 210, 254, 255))
    return img


def run_tray_main_loop(
    shell_cfg: AppShellConfig,
    *,
    url: str,
    data_dir: Path,
    assets_dir: Optional[Path],
    stop_event: threading.Event,
    on_release_gpu: Optional[Callable[[], None]],
    on_shutdown: Optional[Callable[[], None]],
    on_shutdown_keep_free: Optional[Callable[[], None]] = None,
    log_fn: Callable[[str], None],
) -> None:
    """Run Windows system tray icon on main thread while FastAPI/uvicorn serves in background."""
    try:
        import pystray

        img = build_tray_icon_image(assets_dir)

        def on_open(_icon, _item):
            threading.Thread(
                target=launch_edge_app,
                args=(url,),
                kwargs={"app_title": shell_cfg.app_title, "data_dir": data_dir, "log_fn": log_fn},
                daemon=True,
            ).start()

        def on_open_gallery(_icon, _item):
            outputs_dir = data_dir / "outputs"
            outputs_dir.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                subprocess.Popen(["explorer.exe", str(outputs_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def on_release(_icon, _item):
            if callable(on_release_gpu):
                threading.Thread(target=on_release_gpu, daemon=True).start()
                log_fn("Tray requested GPU release.")

        def on_exit_keep_free(icon, _item):
            log_fn("Tray requested local exit (keep Free warm GPU, auto-stop Pro)...")
            stop_event.set()
            if callable(on_shutdown_keep_free):
                with contextlib.suppress(Exception):
                    on_shutdown_keep_free()
            elif callable(on_shutdown):
                with contextlib.suppress(Exception):
                    on_shutdown()
            with contextlib.suppress(Exception):
                icon.stop()
            with contextlib.suppress(Exception):
                sys.stdout.flush()
                sys.stderr.flush()
            os._exit(0)

        def on_exit(icon, _item):
            log_fn("Tray requested graceful shutdown (releasing Colab GPU)...")
            stop_event.set()
            if callable(on_shutdown):
                with contextlib.suppress(Exception):
                    on_shutdown()
            with contextlib.suppress(Exception):
                icon.stop()
            with contextlib.suppress(Exception):
                sys.stdout.flush()
                sys.stderr.flush()
            os._exit(0)

        menu = pystray.Menu(
            pystray.MenuItem(f"打开 {shell_cfg.app_title}", on_open, default=True),
            pystray.MenuItem("打开画廊输出目录", on_open_gallery),
            pystray.MenuItem("释放云端 GPU", on_release),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("仅退出本地（保留 Free 热机，Pro 必止费）", on_exit_keep_free),
            pystray.MenuItem("安全退出并释放全部 GPU", on_exit),
        )
        tooltip = f"{shell_cfg.app_title} · {shell_cfg.app_subtitle}"
        icon = pystray.Icon(shell_cfg.tray_icon_name, img, tooltip, menu)

        def _watch():
            stop_event.wait()
            with contextlib.suppress(Exception):
                icon.stop()

        def _setup(tray_icon):
            tray_icon.visible = True
            log_fn("System tray icon is now visible.")

        threading.Thread(target=_watch, daemon=True).start()
        icon.run(setup=_setup)
    except Exception as exc:
        log_fn(f"系统托盘不可用 ({exc})，转入后台常驻模式。")
        while not stop_event.is_set():
            time.sleep(0.4)


def run_desktop_main(
    *,
    app: FastAPI,
    shell_cfg: AppShellConfig,
    data_dir: Path,
    logs_dir: Path,
    preferred_port: int,
    on_shutdown: Optional[Callable[[], None]] = None,
    on_shutdown_keep_free: Optional[Callable[[], None]] = None,
    on_release_gpu: Optional[Callable[[], None]] = None,
    assets_dir: Optional[Path] = None,
) -> int:
    data_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    ensure_valid_stdio(logs_dir)

    parser = argparse.ArgumentParser(description=shell_cfg.app_title)
    parser.add_argument("--port", type=int, default=preferred_port)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()

    boot_log = logs_dir / "desktop_boot.log"

    def _log(msg: str) -> None:
        append_bounded_log(boot_log, f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}")

    def _sys_excepthook(exc_type, exc_val, exc_tb) -> None:
        _log("[UNCAUGHT] " + "".join(traceback.format_exception(exc_type, exc_val, exc_tb)).strip())

    def _thread_excepthook(t_args) -> None:
        _log(
            f"[THREAD_UNCAUGHT:{getattr(t_args.thread, 'name', '?')}] "
            + "".join(traceback.format_exception(t_args.exc_type, t_args.exc_value, t_args.exc_traceback)).strip()
        )

    sys.excepthook = _sys_excepthook
    threading.excepthook = _thread_excepthook

    runtime_state: Dict[str, Any] = {"mutex_handle": None}
    owns_instance = (not args.no_browser) and (not args.headless)
    if owns_instance and not acquire_single_instance_mutex(shell_cfg.mutex_name, runtime_state):
        wake_existing_instance(shell_cfg, data_dir, _log)
        return 0

    port_file = data_dir / "active_port.txt"
    pid_file = data_dir / "app.pid"
    if owns_instance and port_file.is_file():
        with contextlib.suppress(Exception):
            existing_port = int(port_file.read_text(encoding="utf-8-sig").strip())
            if probe_local_health(existing_port, shell_cfg.app_id):
                launch_edge_app(
                    f"http://127.0.0.1:{existing_port}",
                    app_title=shell_cfg.app_title,
                    data_dir=data_dir,
                    log_fn=_log,
                )
                return 0

    port = find_available_port(args.port)
    app_url = f"http://127.0.0.1:{port}"
    my_pid = str(os.getpid())
    if owns_instance:
        atomic_write_text(pid_file, my_pid)
        atomic_write_text(port_file, str(port))

    stop_event = threading.Event()
    server_cfg = build_uvicorn_config(app, port)
    server = uvicorn.Server(server_cfg)

    def _cleanup_files() -> None:
        if not owns_instance:
            return
        with contextlib.suppress(OSError):
            if pid_file.is_file() and pid_file.read_text(encoding="utf-8-sig").strip() != my_pid:
                return
        for p in (pid_file, port_file):
            with contextlib.suppress(OSError):
                if p.is_file():
                    p.unlink()

    def _request_shutdown() -> None:
        app.state.shutting_down = True
        _cleanup_files()
        stop_event.set()
        server.should_exit = True

    def _open_gui() -> None:
        launch_edge_app(app_url, app_title=shell_cfg.app_title, data_dir=data_dir, log_fn=_log)

    app.state.request_shutdown = _request_shutdown
    app.state.on_open_gui = _open_gui
    app.state.active_port = port

    def _run_server() -> None:
        try:
            server.install_signal_handlers = lambda: None  # type: ignore[method-assign]
            server.run()
        except Exception:
            _log("Fatal error in server.run():\n" + traceback.format_exc())
        finally:
            stop_event.set()

    _log(f"Starting {shell_cfg.app_title} on {app_url} (PID={os.getpid()})")
    server_thread = threading.Thread(target=_run_server, daemon=True)
    server_thread.start()

    if owns_instance:
        def _delayed_open() -> None:
            for _ in range(45):
                if probe_local_health(port, shell_cfg.app_id, timeout=0.6):
                    _open_gui()
                    return
                time.sleep(0.2)

        threading.Thread(target=_delayed_open, daemon=True).start()

    shutdown_mode: Dict[str, bool] = {"done": False, "keep_free": False}

    def _shutdown_all() -> None:
        if shutdown_mode["done"]:
            return
        shutdown_mode["done"] = True
        server.should_exit = True
        if callable(on_shutdown):
            with contextlib.suppress(Exception):
                on_shutdown()
        _cleanup_files()

    def _shutdown_keep_free_all() -> None:
        if shutdown_mode["done"]:
            return
        shutdown_mode["done"] = True
        shutdown_mode["keep_free"] = True
        server.should_exit = True
        if callable(on_shutdown_keep_free):
            with contextlib.suppress(Exception):
                on_shutdown_keep_free()
        elif callable(on_shutdown):
            with contextlib.suppress(Exception):
                on_shutdown()
        _cleanup_files()

    try:
        if args.no_tray or args.headless:
            while not stop_event.is_set() and server_thread.is_alive():
                time.sleep(0.3)
        else:
            run_tray_main_loop(
                shell_cfg,
                url=app_url,
                data_dir=data_dir,
                assets_dir=assets_dir,
                stop_event=stop_event,
                on_release_gpu=on_release_gpu,
                on_shutdown=_shutdown_all,
                on_shutdown_keep_free=_shutdown_keep_free_all,
                log_fn=_log,
            )
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        if not shutdown_mode["done"]:
            if shutdown_mode["keep_free"]:
                _shutdown_keep_free_all()
            else:
                _shutdown_all()
        _log(f"{shell_cfg.app_title} gracefully exited.")
    return 0

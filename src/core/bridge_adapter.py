"""Persistent worker-pool adapter for sibling `tools/colab-bridge`."""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
import weakref
from collections import deque
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from .storage_utils import CREATE_NO_WINDOW, safe_decode
except (ImportError, ValueError):
    from core.storage_utils import CREATE_NO_WINDOW, safe_decode  # type: ignore

_IDEMPOTENT_ACTIONS = frozenset({
    "__ping__",
    "list_accounts",
    "list_runtimes",
    "prepare_drive_cache",
    "adopt_runtime",
    "stop_runtime",
    "download_file",
    "upload_file",
})

_TRANSPORT_ERROR_TOKENS = (
    "ssleoferror",
    "unexpected_eof_while_reading",
    "eof occurred in violation of protocol",
    "connectionreseterror",
    "remotedisconnected",
    "connection aborted",
    "connection broken",
    "proxyerror",
    "readtimeout",
    "read timed out",
    "connecttimeout",
    "winerror 10054",
    "connection was lost",
    "socket is already closed",
    "connection is already closed",
    "websocketconnectionclosedexception",
    "broken pipe",
)


def is_transport_error(err_text: Any) -> bool:
    """Detect broken TLS/socket/proxy transport errors where persistent worker pool should be recycled."""
    low = str(err_text or "").lower()
    if "412" in low or "too many assignments" in low:
        return False
    return any(tok in low for tok in _TRANSPORT_ERROR_TOKENS)


def detect_colab_cli_version(app_root: Path, configured_home: str = "") -> Dict[str, Any]:
    """Zero-subprocess inspection of installed google-colab-cli version in colab-bridge's venv."""
    py_exe, _src, _home = discover_colab_bridge(app_root, configured_home)
    site_pkgs = py_exe.parent.parent / "Lib" / "site-packages"
    if not site_pkgs.is_dir():
        site_pkgs = py_exe.parent.parent / "lib"
    ver_str = ""
    if site_pkgs.is_dir():
        for dist in site_pkgs.glob("google_colab_cli-*.dist-info"):
            name = dist.name
            if name.startswith("google_colab_cli-") and name.endswith(".dist-info"):
                ver_str = name[len("google_colab_cli-") : -len(".dist-info")]
                break
    outdated = False
    if ver_str:
        try:
            parts = tuple(int(p) for p in ver_str.split(".")[:3] if p.isdigit())
            outdated = parts < (0, 8, 1)
        except Exception:
            outdated = False
    return {"version": ver_str or "unknown", "outdated": outdated, "min_required": "0.8.1"}


class BridgeAdapterError(RuntimeError):
    def __init__(self, message: str, *, code: str = "BRIDGE_ERROR") -> None:
        super().__init__(message)
        self.code = code


class _PersistentBridgeWorker:
    """Single long-lived `bridge_worker_cli.py --serve` subprocess communicating via NDJSON."""

    def __init__(self, python_exe: str, worker_cli: str, env: Dict[str, str], config_key: Tuple[str, ...]) -> None:
        self.config_key = config_key
        self.last_used_mono = time.monotonic()
        self._closed = False
        self._proc = subprocess.Popen(
            [python_exe, worker_cli, "--serve"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        self._resp_q: "queue.Queue[Optional[str]]" = queue.Queue()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        stdout = self._proc.stdout
        if stdout is None:
            self._resp_q.put(None)
            return
        try:
            for raw in stdout:
                line = safe_decode(raw).strip()
                if line:
                    self._resp_q.put(line)
        except Exception:
            pass
        finally:
            self._resp_q.put(None)

    def is_alive(self) -> bool:
        return (not self._closed) and (self._proc.poll() is None)

    def call(self, action: str, params: Dict[str, Any], timeout_sec: float) -> Dict[str, Any]:
        if not self.is_alive() or self._proc.stdin is None:
            raise BridgeAdapterError("常驻 bridge worker 已退出", code="RPC_PROCESS_ERROR")
        req_id = uuid.uuid4().hex[:12]
        line = json.dumps({"id": req_id, "action": action, "params": params}, ensure_ascii=False) + "\n"
        try:
            self._proc.stdin.write(line.encode("utf-8"))
            self._proc.stdin.flush()
        except OSError as exc:
            self.kill()
            raise BridgeAdapterError(f"写入常驻 bridge worker 失败: {exc}", code="RPC_PROCESS_ERROR") from exc

        deadline = time.monotonic() + max(0.5, float(timeout_sec))
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                self.kill()
                raise BridgeAdapterError(f"Colab 请求 '{action}' 超时（>{timeout_sec:.0f}s）", code="RPC_TIMEOUT")
            try:
                raw_resp = self._resp_q.get(timeout=rem)
            except queue.Empty as exc:
                self.kill()
                raise BridgeAdapterError(f"Colab 请求 '{action}' 超时（>{timeout_sec:.0f}s）", code="RPC_TIMEOUT") from exc
            if raw_resp is None:
                rc = self._proc.poll()
                self.kill()
                raise BridgeAdapterError(f"常驻 bridge worker 意外退出 (rc={rc})", code="RPC_PROCESS_ERROR")
            try:
                parsed = json.loads(raw_resp)
            except json.JSONDecodeError:
                continue
            if not isinstance(parsed, dict):
                continue
            resp_id = parsed.get("id")
            if resp_id is not None and resp_id != req_id:
                continue
            self.last_used_mono = time.monotonic()
            return parsed

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):
            if self._proc.poll() is None and self._proc.stdin is not None:
                self._proc.stdin.write(b'{"id":"shutdown","action":"__shutdown__","params":{}}\n')
                self._proc.stdin.flush()
                self._proc.stdin.close()
        with contextlib.suppress(Exception):
            self._proc.wait(timeout=1.5)
        self.kill()

    def kill(self) -> None:
        self._closed = True
        with contextlib.suppress(Exception):
            if self._proc.stdin:
                self._proc.stdin.close()
        with contextlib.suppress(Exception):
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout=1.0)
        with contextlib.suppress(Exception):
            if self._proc.stdout:
                self._proc.stdout.close()


class _PersistentBridgeWorkerPool:
    """Thread-safe pool of reusable persistent bridge workers supporting concurrent account racing."""

    def __init__(self, max_workers: int = 4, idle_ttl_sec: float = 300.0) -> None:
        self.max_workers = max(1, int(max_workers))
        self.idle_ttl_sec = max(10.0, float(idle_ttl_sec))
        self._lock = threading.Lock()
        self._idle: deque[_PersistentBridgeWorker] = deque()
        self._active: set[_PersistentBridgeWorker] = set()
        self._closed = False

    def _evict_expired_locked(self, config_key: Tuple[str, ...]) -> List[_PersistentBridgeWorker]:
        now = time.monotonic()
        stale: List[_PersistentBridgeWorker] = []
        kept: deque[_PersistentBridgeWorker] = deque()
        while self._idle:
            w = self._idle.popleft()
            if (not w.is_alive()) or w.config_key != config_key or (now - w.last_used_mono) > self.idle_ttl_sec:
                stale.append(w)
            else:
                kept.append(w)
        self._idle = kept
        return stale

    def acquire(self, python_exe: str, worker_cli: str, env: Dict[str, str], config_key: Tuple[str, ...]) -> _PersistentBridgeWorker:
        stale: List[_PersistentBridgeWorker] = []
        with self._lock:
            if self._closed:
                raise BridgeAdapterError("bridge worker 池已关闭", code="POOL_CLOSED")
            stale = self._evict_expired_locked(config_key)
            if self._idle:
                worker = self._idle.pop()
                self._active.add(worker)
                for s in stale:
                    threading.Thread(target=s.close, daemon=True).start()
                return worker
        for s in stale:
            threading.Thread(target=s.close, daemon=True).start()
        worker = _PersistentBridgeWorker(python_exe, worker_cli, env, config_key)
        with self._lock:
            self._active.add(worker)
        return worker

    def release(self, worker: _PersistentBridgeWorker, *, healthy: bool) -> None:
        to_close: Optional[_PersistentBridgeWorker] = None
        with self._lock:
            self._active.discard(worker)
            if self._closed or (not healthy) or (not worker.is_alive()) or len(self._idle) >= self.max_workers:
                to_close = worker
            else:
                self._idle.append(worker)
        if to_close is not None:
            to_close.close()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            workers = list(self._idle) + list(self._active)
            self._idle.clear()
            self._active.clear()
        for w in workers:
            with contextlib.suppress(Exception):
                w.close()


def discover_colab_bridge(app_root: Path, configured_home: str = "") -> Tuple[Path, Path, Path]:
    """Locate (bridge_python, bridge_src_dir, bridge_home_dir)."""
    candidates: List[Path] = []
    if configured_home.strip():
        candidates.append(Path(configured_home.strip()).expanduser().resolve())
    env_home = (os.environ.get("COLAB_BRIDGE_HOME") or "").strip()
    if env_home:
        candidates.append(Path(env_home).expanduser().resolve())
    candidates.append((app_root.parent / "colab-bridge").resolve())
    candidates.append((Path.home() / ".gemini" / "colab-bridge").resolve())

    src_dir: Optional[Path] = None
    py_exe: Optional[Path] = None
    home_dir: Optional[Path] = None

    for cand in candidates:
        c_src = cand / "src"
        c_py = cand / ".venv" / "Scripts" / "python.exe"
        if not c_py.is_file():
            c_py = cand / ".venv" / "bin" / "python"
        if c_src.is_dir() and src_dir is None:
            src_dir = c_src
            if c_py.is_file():
                py_exe = c_py
            home_dir = cand
            break

    if home_dir is None:
        home_dir = (Path.home() / ".gemini" / "colab-bridge").resolve()
    if src_dir is None:
        src_dir = (app_root.parent / "colab-bridge" / "src").resolve()
    if py_exe is None:
        sibling_py = app_root.parent / "colab-bridge" / ".venv" / "Scripts" / "python.exe"
        py_exe = sibling_py if sibling_py.is_file() else Path(sys.executable)
    return py_exe, src_dir, home_dir


class ColabBridgeAdapter:
    """High-level RPC client to `colab-bridge` backed by a persistent NDJSON worker pool."""

    def __init__(
        self,
        *,
        app_root: Path,
        bridge_home: str = "",
        proxy_url: str = "",
        persistent_worker: bool = True,
        max_workers: int = 4,
        worker_python_override: Optional[str] = None,
        worker_cli_override: Optional[str] = None,
    ) -> None:
        self.app_root = Path(app_root).resolve()
        self.bridge_home_override = bridge_home
        self.proxy_url = proxy_url
        self.persistent_worker = bool(persistent_worker)
        self._worker_python_override = worker_python_override
        self._worker_cli = str(
            Path(worker_cli_override).resolve()
            if worker_cli_override
            else (Path(__file__).resolve().parent / "bridge_worker_cli.py")
        )
        self._pool = _PersistentBridgeWorkerPool(max_workers=max_workers)
        weakref.finalize(self, self._pool.close)
        atexit.register(self._safe_atexit_close)

    def _safe_atexit_close(self) -> None:
        with contextlib.suppress(Exception):
            self._pool.close()

    def close(self) -> None:
        self._pool.close()

    def _build_env_and_key(self) -> Tuple[str, Dict[str, str], Tuple[str, ...]]:
        py_path, src_dir, home_dir = discover_colab_bridge(self.app_root, self.bridge_home_override)
        py_exe = self._worker_python_override or str(py_path)
        env = dict(os.environ)
        env["COLAB_BRIDGE_HOME"] = str(home_dir)
        env["COLAB_BRIDGE_SRC"] = str(src_dir)
        env["PYTHONIOENCODING"] = "utf-8"
        if self.proxy_url.strip():
            env["HTTPS_PROXY"] = self.proxy_url.strip()
            env["HTTP_PROXY"] = self.proxy_url.strip()
        key = (py_exe, str(src_dir), str(home_dir), self.proxy_url.strip())
        return py_exe, env, key

    def _call(self, action: str, params: Dict[str, Any], *, timeout_sec: float = 120.0) -> Any:
        py_exe, env, cfg_key = self._build_env_and_key()
        if not self.persistent_worker:
            payload = json.dumps({"action": action, "params": params}, ensure_ascii=False).encode("utf-8")
            proc = subprocess.run(
                [py_exe, self._worker_cli],
                input=payload,
                capture_output=True,
                timeout=timeout_sec,
                env=env,
                creationflags=CREATE_NO_WINDOW,
            )
            out = safe_decode(proc.stdout).strip()
            if not out:
                raise BridgeAdapterError(safe_decode(proc.stderr).strip() or f"RPC failed rc={proc.returncode}")
            parsed = json.loads(out.splitlines()[-1])
            if not parsed.get("ok"):
                raise BridgeAdapterError(str(parsed.get("error") or "Unknown bridge error"))
            return parsed.get("result")

        attempts = 2 if action in _IDEMPOTENT_ACTIONS else 1
        last_exc: Optional[Exception] = None
        for attempt in range(attempts):
            worker = self._pool.acquire(py_exe, self._worker_cli, env, cfg_key)
            healthy = False
            try:
                resp = worker.call(action, params, timeout_sec=timeout_sec)
                healthy = True
            except BridgeAdapterError as exc:
                last_exc = exc
                self._pool.release(worker, healthy=False)
                if attempt + 1 < attempts and exc.code == "RPC_PROCESS_ERROR":
                    continue
                raise
            except Exception as exc:
                self._pool.release(worker, healthy=False)
                raise BridgeAdapterError(str(exc)) from exc
            if not resp.get("ok"):
                err_msg = str(resp.get("error") or "Unknown bridge error")
                if is_transport_error(err_msg):
                    # Recycle worker whose underlying requests/urllib3 session broke after sleep/proxy switch
                    self._pool.release(worker, healthy=False)
                    if attempt + 1 < attempts:
                        continue
                else:
                    self._pool.release(worker, healthy=healthy)
                raise BridgeAdapterError(err_msg)
            self._pool.release(worker, healthy=healthy)
            return resp.get("result")
        raise last_exc or BridgeAdapterError("RPC retry exhausted")

    def ping(self) -> Dict[str, Any]:
        return self._call("__ping__", {}, timeout_sec=15.0)

    def list_accounts(self, refresh_usage: bool = False) -> Dict[str, Any]:
        res = self._call("list_accounts", {"refresh_usage": bool(refresh_usage)}, timeout_sec=60.0)
        return res if isinstance(res, dict) else {"accounts": []}

    def list_runtimes(self, account: Optional[str] = None, sync_remote: bool = True) -> Dict[str, Any]:
        res = self._call("list_runtimes", {"account": account, "sync_remote": bool(sync_remote)}, timeout_sec=60.0)
        return res if isinstance(res, dict) else {"runtimes": []}

    def adopt_runtime(
        self,
        *,
        account: str,
        session_name: str,
        gpu: str = "T4",
        require_session_name: str = "",
        exclude_session_names: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        params: Dict[str, Any] = {"account": account, "session_name": session_name, "gpu": gpu}
        if require_session_name:
            params["require_session_name"] = require_session_name
        if exclude_session_names:
            params["exclude_session_names"] = list(exclude_session_names)
        res = self._call("adopt_runtime", params, timeout_sec=45.0)
        return res if isinstance(res, dict) else {"adopted": False}

    def create_runtime(
        self,
        *,
        account: str,
        session_name: str,
        gpu: str = "T4",
        high_mem: bool = False,
        assign_retries: int = 1,
    ) -> Dict[str, Any]:
        res = self._call(
            "create_runtime",
            {
                "account": account,
                "session_name": session_name,
                "gpu": gpu,
                "high_mem": bool(high_mem),
                "assign_retries": int(assign_retries),
            },
            timeout_sec=150.0,
        )
        return res if isinstance(res, dict) else {}

    def stop_runtime(self, *, account: str, session_name: Optional[str] = None, stop_all_for_account: bool = False) -> Dict[str, Any]:
        res = self._call(
            "stop_runtime",
            {
                "account": account,
                "session_name": session_name,
                "stop_all_for_account": bool(stop_all_for_account),
            },
            timeout_sec=45.0,
        )
        return res if isinstance(res, dict) else {}

    def exec_code(
        self,
        *,
        code: str,
        account: str,
        session_name: str,
        timeout_sec: float = 180.0,
        auto_create: bool = False,
    ) -> Dict[str, Any]:
        res = self._call(
            "exec_code",
            {
                "code": code,
                "account": account,
                "session_name": session_name,
                "auto_create": bool(auto_create),
                "timeout_sec": float(timeout_sec),
            },
            timeout_sec=max(timeout_sec + 30.0, 90.0),
        )
        return res if isinstance(res, dict) else {}

    def upload_file(self, *, local_path: str, remote_path: str, account: str, session_name: str) -> Dict[str, Any]:
        res = self._call(
            "upload_file",
            {
                "local_path": str(Path(local_path).resolve()),
                "remote_path": remote_path,
                "account": account,
                "session_name": session_name,
            },
            timeout_sec=180.0,
        )
        return res if isinstance(res, dict) else {}

    def download_file(self, *, remote_path: str, local_path: str, account: str, session_name: str) -> Dict[str, Any]:
        res = self._call(
            "download_file",
            {
                "remote_path": remote_path,
                "local_path": str(Path(local_path).resolve()),
                "account": account,
                "session_name": session_name,
            },
            timeout_sec=180.0,
        )
        return res if isinstance(res, dict) else {}

    def login_start(self, *, account_hint: Optional[str] = None, label: Optional[str] = None, open_browser: bool = True) -> Dict[str, Any]:
        res = self._call(
            "login_start",
            {"account_hint": account_hint, "label": label, "open_browser": bool(open_browser)},
            timeout_sec=30.0,
        )
        return res if isinstance(res, dict) else {}

    def login_finish(
        self,
        *,
        flow_id: str,
        code: str,
        account: Optional[str] = None,
        label: Optional[str] = None,
    ) -> Dict[str, Any]:
        res = self._call(
            "login_finish",
            {"flow_id": flow_id, "code": code, "account": account, "label": label},
            timeout_sec=60.0,
        )
        return res if isinstance(res, dict) else {}

    def remove_account(self, account: str) -> Dict[str, Any]:
        res = self._call("remove_account", {"account": account}, timeout_sec=30.0)
        return res if isinstance(res, dict) else {}

    def set_default_account(self, account: str) -> Dict[str, Any]:
        res = self._call("set_default_account", {"account": account}, timeout_sec=30.0)
        return res if isinstance(res, dict) else {}

    def prepare_drive_cache(
        self,
        *,
        account: str = "auto",
        preferred_account: str = "",
        cached_quota_projects: Optional[Dict[str, str]] = None,
        auto_enable: bool = False,
        timeout_sec: float = 25.0,
    ) -> Dict[str, Any]:
        res = self._call(
            "prepare_drive_cache",
            {
                "account": account,
                "preferred_account": preferred_account,
                "cached_quota_projects": dict(cached_quota_projects or {}),
                "auto_enable": bool(auto_enable),
            },
            timeout_sec=max(10.0, float(timeout_sec)),
        )
        return res if isinstance(res, dict) else {"ok": False, "enabled": False, "reason": "无效的 Drive 检测返回"}

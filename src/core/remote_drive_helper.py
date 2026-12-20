"""Shared headless Google Drive REST API v3 client & detached async background uploader.

Injected into both `sd-cpp` and `diffusers` remote Colab deploy scripts with zero `drive.mount`
or `google.colab` dependencies.
"""

from __future__ import annotations

DRIVE_MAX_UPLOAD_BYTES = 10 * 1024 * 1024 * 1024  # 10 GiB (guarded by live Drive storageQuota check)
DRIVE_QUOTA_MARGIN_BYTES = 512 * 1024 * 1024  # keep at least 512 MiB free on user's Drive

_DRIVE_CLIENT_BODY = '''
import contextlib, json, os, shutil, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

DRIVE_MAX_UPLOAD_BYTES = __DRIVE_MAX_UPLOAD_BYTES__
DRIVE_QUOTA_MARGIN_BYTES = __DRIVE_QUOTA_MARGIN_BYTES__


class DriveRestClient:
    """Headless Google Drive REST API v3 client using short-lived OAuth token + X-Goog-User-Project."""

    def __init__(self, access_token, quota_project=""):
        self.token = str(access_token or "").strip()
        self.qp = str(quota_project or "").strip()
        self.folder_ids = {}

    def _headers(self, extra=None):
        h = {"Authorization": f"Bearer {self.token}"}
        if self.qp:
            h["X-Goog-User-Project"] = self.qp
        if extra:
            h.update(extra)
        return h

    def _json_req(self, url, method="GET", body=None, timeout=30):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        extra = {"Content-Type": "application/json; charset=UTF-8"} if data is not None else None
        req = urllib.request.Request(url, data=data, headers=self._headers(extra), method=method)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw else {}

    def get_free_quota_bytes(self):
        """Return remaining Drive bytes, or None if unlimited/unavailable."""
        try:
            info = self._json_req("https://www.googleapis.com/drive/v3/about?fields=storageQuota", timeout=20)
            q = info.get("storageQuota") if isinstance(info, dict) else None
            if not isinstance(q, dict) or not q.get("limit"):
                return None
            limit = int(q["limit"])
            usage = int(q.get("usage") or 0)
            if limit <= 0:
                return None
            return max(0, limit - usage)
        except Exception:
            return None

    def ensure_folder(self, name, parent_id=None):
        q_parts = [f"name='{name}'", "mimeType='application/vnd.google-apps.folder'", "trashed=false"]
        if parent_id:
            q_parts.append(f"'{parent_id}' in parents")
        q = urllib.parse.quote(" and ".join(q_parts))
        res = self._json_req(f"https://www.googleapis.com/drive/v3/files?q={q}&fields=files(id,name)&pageSize=1")
        files = res.get("files") or []
        if files:
            return files[0]["id"]
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent_id:
            meta["parents"] = [parent_id]
        created = self._json_req("https://www.googleapis.com/drive/v3/files?fields=id", method="POST", body=meta)
        return created["id"]

    def init_layout(self):
        root_id = self.ensure_folder("ColabImageStudio")
        self.folder_ids["root"] = root_id
        for sub in ("bin", "models", "loras"):
            self.folder_ids[sub] = self.ensure_folder(sub, parent_id=root_id)

    def find_file(self, folder_key, filename):
        pid = self.folder_ids.get(folder_key)
        if not pid:
            return None
        safe_fn = filename.replace("'", "\\\\'")
        q = urllib.parse.quote(f"name='{safe_fn}' and '{pid}' in parents and trashed=false")
        res = self._json_req(f"https://www.googleapis.com/drive/v3/files?q={q}&fields=files(id,name,size)&pageSize=1")
        files = res.get("files") or []
        return files[0] if files else None

    def download_file(self, folder_key, filename, dst_path):
        info = self.find_file(folder_key, filename)
        if not info or not info.get("id"):
            return False
        url = f"https://www.googleapis.com/drive/v3/files/{info['id']}?alt=media"
        req = urllib.request.Request(url, headers=self._headers())
        tmp = Path(dst_path).with_suffix(Path(dst_path).suffix + ".drvpart")
        with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as out:
            shutil.copyfileobj(resp, out, 1024 * 1024)
        os.replace(tmp, dst_path)
        return True

    def upload_file(self, folder_key, filename, src_path):
        pid = self.folder_ids.get(folder_key)
        if not pid or not Path(src_path).is_file():
            return False
        existing = self.find_file(folder_key, filename)
        file_size = Path(src_path).stat().st_size
        init_url = (
            f"https://www.googleapis.com/upload/drive/v3/files/{existing['id']}?uploadType=resumable"
            if existing else
            "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable"
        )
        method = "PATCH" if existing else "POST"
        meta = {"name": filename} if existing else {"name": filename, "parents": [pid]}
        init_req = urllib.request.Request(
            init_url,
            data=json.dumps(meta).encode("utf-8"),
            headers=self._headers({"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Length": str(file_size)}),
            method=method,
        )
        with urllib.request.urlopen(init_req, timeout=30) as resp:
            upload_uri = resp.headers.get("Location")
        if not upload_uri or file_size <= 0:
            return False
        chunk_size = 8 * 1024 * 1024
        offset = 0
        with open(src_path, "rb") as fh:
            while offset < file_size:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                end = offset + len(chunk) - 1
                put_req = urllib.request.Request(
                    upload_uri,
                    data=chunk,
                    headers={
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {offset}-{end}/{file_size}",
                        "Content-Type": "application/octet-stream",
                    },
                    method="PUT",
                )
                try:
                    with urllib.request.urlopen(put_req, timeout=300) as put_resp:
                        if put_resp.status in (200, 201):
                            return True
                except urllib.error.HTTPError as he:
                    if he.code == 308:
                        offset += len(chunk)
                        continue
                    raise
                offset += len(chunk)
        return True


def _write_drive_sync_status(work_dir, payload):
    sf = Path(work_dir) / "drive_sync_status.json"
    tmp = Path(work_dir) / "drive_sync_status.tmp"
    data = dict(payload)
    data["ts"] = time.time()
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, sf)


def spawn_async_drive_uploader(work_dir, upload_items, auth_file, max_upload_bytes=DRIVE_MAX_UPLOAD_BYTES):
    """Spawn a detached background process to sync newly downloaded weights to Drive without blocking startup."""
    wd = Path(work_dir)
    af = Path(auth_file)
    items = [it for it in (upload_items or []) if it and Path(it.get("src_path", "")).is_file()]
    if not items or not af.is_file():
        return False
    upload_auth = wd / ".drive_upload_auth.json"
    queue_file = wd / "drive_upload_queue.json"
    uploader_py = wd / "drive_uploader.py"
    log_file = wd / "drive_uploader.log"
    shutil.copy2(af, upload_auth)
    os.chmod(upload_auth, 0o600)
    queue_file.write_text(json.dumps({"items": items, "max_upload_bytes": int(max_upload_bytes)}, ensure_ascii=False), encoding="utf-8")
    client_src = _EMBED_DRIVE_CLIENT_SRC
    worker_body = (
        "\\n"
        "def _run_uploader():\\n"
        "    wd = Path(" + repr(str(wd)) + ")\\n"
        "    af = wd / '.drive_upload_auth.json'\\n"
        "    qf = wd / 'drive_upload_queue.json'\\n"
        "    try:\\n"
        "        auth = json.loads(af.read_text(encoding='utf-8'))\\n"
        "        qdata = json.loads(qf.read_text(encoding='utf-8'))\\n"
        "        tok = str(auth.get('access_token') or '').strip()\\n"
        "        qp = str(auth.get('quota_project_id') or '').strip()\\n"
        "        if not tok:\\n"
        "            return\\n"
        "        cli = DriveRestClient(tok, qp)\\n"
        "        cli.init_layout()\\n"
        "        items = list(qdata.get('items') or [])\\n"
        "        cap = int(qdata.get('max_upload_bytes') or DRIVE_MAX_UPLOAD_BYTES)\\n"
        "        free_bytes = cli.get_free_quota_bytes()\\n"
        "        done, skipped, total = 0, 0, len(items)\\n"
        "        for it in items:\\n"
        "            fk = str(it.get('folder_key') or 'models')\\n"
        "            fn = str(it.get('filename') or '')\\n"
        "            sp = Path(str(it.get('src_path') or ''))\\n"
        "            if not fn or not sp.is_file():\\n"
        "                skipped += 1\\n"
        "                continue\\n"
        "            sz = sp.stat().st_size\\n"
        "            if sz > cap:\\n"
        "                skipped += 1\\n"
        "                _write_drive_sync_status(wd, {'state': 'syncing', 'done': done, 'skipped': skipped, 'total': total, 'current': fn, 'message': f'跳过超大文件 {fn} ({sz/1024**3:.2f} GiB)'})\\n"
        "                continue\\n"
        "            ex = cli.find_file(fk, fn)\\n"
        "            if ex and int(ex.get('size') or 0) == sz:\\n"
        "                done += 1\\n"
        "                continue\\n"
        "            if free_bytes is not None and free_bytes < sz + DRIVE_QUOTA_MARGIN_BYTES:\\n"
        "                skipped += 1\\n"
        "                _write_drive_sync_status(wd, {'state': 'skipped', 'done': done, 'skipped': skipped, 'total': total, 'current': fn, 'message': f'网盘剩余空间不足 ({free_bytes/1024**3:.2f} GiB)，已跳过后台备份 {fn}'})\\n"
        "                continue\\n"
        "            _write_drive_sync_status(wd, {'state': 'syncing', 'done': done, 'skipped': skipped, 'total': total, 'current': fn, 'message': f'后台同步 {fn} 到 Drive ({done}/{total})'})\\n"
        "            if cli.upload_file(fk, fn, sp):\\n"
        "                done += 1\\n"
        "                if free_bytes is not None:\\n"
        "                    free_bytes = max(0, free_bytes - sz)\\n"
        "        final_state = 'done' if skipped == 0 else ('skipped' if done == 0 else 'done')\\n"
        "        msg = f'网盘缓存同步完成（已备份 {done}/{total}）' if skipped == 0 else f'网盘同步结束（备份 {done}/{total}，跳过 {skipped} 个）'\\n"
        "        _write_drive_sync_status(wd, {'state': final_state, 'done': done, 'skipped': skipped, 'total': total, 'current': '', 'message': msg})\\n"
        "    except Exception as exc:\\n"
        "        _write_drive_sync_status(wd, {'state': 'error', 'done': 0, 'skipped': 0, 'total': 0, 'current': '', 'message': f'后台网盘同步告警: {exc}'})\\n"
        "    finally:\\n"
        "        with contextlib.suppress(OSError):\\n"
        "            if af.is_file():\\n"
        "                af.unlink()\\n"
        "        with contextlib.suppress(OSError):\\n"
        "            if qf.is_file():\\n"
        "                qf.unlink()\\n"
        "_run_uploader()\\n"
    )
    uploader_py.write_text(client_src + worker_body, encoding="utf-8")
    _write_drive_sync_status(wd, {
        "state": "syncing",
        "done": 0,
        "skipped": 0,
        "total": len(items),
        "current": items[0].get("filename", ""),
        "message": f"引擎已就绪，后台正在同步 {len(items)} 个文件到 Drive 网盘...",
    })
    lf = open(log_file, "w", encoding="utf-8")
    subprocess.Popen([sys.executable, str(uploader_py)], stdout=lf, stderr=subprocess.STDOUT, start_new_session=True)
    return True
'''


def get_drive_rest_client_code() -> str:
    """Return standalone, AST-valid Python source defining DriveRestClient & spawn_async_drive_uploader."""
    base = (
        _DRIVE_CLIENT_BODY
        .replace("__DRIVE_MAX_UPLOAD_BYTES__", str(DRIVE_MAX_UPLOAD_BYTES))
        .replace("__DRIVE_QUOTA_MARGIN_BYTES__", str(DRIVE_QUOTA_MARGIN_BYTES))
        .lstrip("\n")
    )
    # Self-embed only the pure DriveRestClient part so the detached uploader script is self-contained.
    client_only = base.split("\ndef spawn_async_drive_uploader(", 1)[0].rstrip() + "\n"
    return f"_EMBED_DRIVE_CLIENT_SRC = {client_only!r}\n\n" + base

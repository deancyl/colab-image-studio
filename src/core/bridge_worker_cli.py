"""Subprocess JSON-RPC helper executed inside colab-bridge's Python runtime.

Supports both one-shot CLI mode and persistent `--serve` NDJSON mode so the desktop app
avoids repeated cold imports of google-auth / requests / colab_cli.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict


def _setup_sys_path() -> Path:
    src_override = (os.environ.get("COLAB_BRIDGE_SRC") or "").strip()
    bridge_home = Path(os.environ.get("COLAB_BRIDGE_HOME", "")).resolve()
    src_dir = Path(src_override).resolve() if src_override else (bridge_home / "src")
    if not src_dir.is_dir():
        raise FileNotFoundError(f"colab-bridge src directory not found: {src_dir}")
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))
    return bridge_home


def _patch_bridge_storage_retries(storage_mod: Any) -> None:
    """Retry transient Windows WinError 5/32 locks in colab-bridge's atomic_write_bytes."""
    orig: Callable[[Path, bytes], None] | None = getattr(storage_mod, "atomic_write_bytes", None)
    if orig is None or getattr(orig, "_img_studio_win_retry", False):
        return

    def _retrying(path: Path, payload: bytes) -> None:
        delay = 0.04
        for attempt in range(8):
            try:
                orig(path, payload)
                return
            except PermissionError:
                if attempt >= 7:
                    raise
                time.sleep(delay)
                delay = min(0.5, delay * 1.5)

    setattr(_retrying, "_img_studio_win_retry", True)
    storage_mod.atomic_write_bytes = _retrying


def _parse_env_ws_proxy() -> Dict[str, Any]:
    raw = (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or ""
    ).strip()
    if not raw:
        return {}
    from urllib.parse import unquote, urlparse

    url_s = raw if "://" in raw else f"http://{raw}"
    parsed = urlparse(url_s)
    if not parsed.hostname or not parsed.port:
        return {}
    scheme = (parsed.scheme or "http").lower()
    ptype = scheme if scheme in {"socks5h", "socks5", "socks4", "socks4a"} else "http"
    opts: Dict[str, Any] = {
        "http_proxy_host": parsed.hostname,
        "http_proxy_port": int(parsed.port),
        "proxy_type": ptype,
    }
    if parsed.username is not None:
        opts["http_proxy_auth"] = (unquote(parsed.username), unquote(parsed.password or ""))
    no_raw = (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").strip()
    if no_raw:
        no_list = [item.strip() for item in no_raw.split(",") if item.strip()]
        if no_list:
            opts["http_no_proxy"] = no_list
    return opts


def _patch_websocket_env_proxy() -> bool:
    proxy_opts = _parse_env_ws_proxy()
    if not proxy_opts:
        return False
    try:
        import websocket as ws_mod
    except Exception:
        return False

    def _inject(kwargs: Dict[str, Any]) -> Dict[str, Any]:
        if kwargs.get("http_proxy_host"):
            return kwargs
        merged = dict(kwargs)
        for k, v in proxy_opts.items():
            merged.setdefault(k, v)
        return merged

    ws_app = getattr(ws_mod, "WebSocketApp", None)
    orig_rf = getattr(ws_app, "run_forever", None) if ws_app is not None else None
    if callable(orig_rf) and not getattr(orig_rf, "_img_studio_ws_proxy", False):
        def _patched_rf(self_app: Any, *args: Any, **kwargs: Any) -> Any:
            return orig_rf(self_app, *args, **_inject(kwargs))
        setattr(_patched_rf, "_img_studio_ws_proxy", True)
        ws_app.run_forever = _patched_rf

    orig_create = getattr(ws_mod, "create_connection", None)
    if callable(orig_create) and not getattr(orig_create, "_img_studio_ws_proxy", False):
        def _patched_create(url: str, *args: Any, **options: Any) -> Any:
            return orig_create(url, *args, **_inject(options))
        setattr(_patched_create, "_img_studio_ws_proxy", True)
        ws_mod.create_connection = _patched_create

    return True


def _build_local_service(bridge_home: Path) -> Any:
    _patch_websocket_env_proxy()
    import storage as _bridge_storage
    _patch_bridge_storage_retries(_bridge_storage)

    from auth_manager import AuthManager
    from colab_service import ColabService
    from router import AccountRouter
    from storage import BridgePaths, StateRepository, TokenStore, load_config, setup_logging

    paths = BridgePaths(home=bridge_home)
    paths.ensure_dirs()
    setup_logging(paths.logs_dir, log_to_stderr=False)
    config = load_config(paths)
    repo = StateRepository(paths)
    token_store = TokenStore(paths.tokens_dir)
    auth_manager = AuthManager(paths, repo, token_store, config)
    router = AccountRouter()
    return ColabService(paths, repo, token_store, config, auth_manager, router)


def _build_drive_failure_payload(
    *,
    req_acc: str,
    pref_acc: str,
    cached_qp: Dict[str, str],
    reasons: list[str],
    action_by_acc: Dict[str, Dict[str, Any]],
    net_err_accounts: set[str],
    quota_updates: Dict[str, str],
) -> Dict[str, Any]:
    """Build prepare_drive_cache failure payload without misleadingly prompting secondary GCP setup on primary SSL glitch."""
    cached_net_hit = sorted(
        a for a in net_err_accounts
        if (cached_qp.get(a) or (pref_acc and a == pref_acc))
    )
    if req_acc.lower() == "auto" and cached_net_hit:
        detail = "；".join(reasons[:4])
        return {
            "ok": True,
            "enabled": False,
            "transient_network_error": True,
            "reason": (
                f"主网盘账号（{', '.join(cached_net_hit)}）连接 Google API 时遇本机代理/TLS 瞬断，"
                f"请待代理稳定后点「重新检测」重试（无需给其他小号新建 GCP 项目）。明细：{detail}"
            ),
            "quota_map_updates": quota_updates,
        }
    first_action = action_by_acc.get(req_acc) or action_by_acc.get(pref_acc) or next(iter(action_by_acc.values()), None)
    fail_res: Dict[str, Any] = {
        "ok": True,
        "enabled": False,
        "reason": "；".join(reasons[:4]) or "未找到已启用 Drive API 的账号",
        "quota_map_updates": quota_updates,
    }
    if first_action:
        fail_res["action_required"] = first_action
    return fail_res


def _is_transient_drive_net_err(exc: Exception) -> bool:
    low = f"{type(exc).__name__}: {exc}".lower()
    return any(tok in low for tok in ("ssl", "eof", "timed out", "timeout", "connection", "proxy", "10054", "reset"))


def _dispatch_with_service(svc: Any, action: str, params: Dict[str, Any]) -> Any:
    if action == "__ping__":
        return {"ok": True, "pid": os.getpid()}

    if action in {"create_runtime", "exec_code", "exec_file"}:
        os.environ["COLAB_CLI_ASSIGN_RETRIES"] = str(int(params.get("assign_retries", 1)))
        os.environ.setdefault("COLAB_CLI_RETRY_BACKOFF", "5")

    if action == "list_accounts":
        return svc.list_accounts(refresh_usage=bool(params.get("refresh_usage", False)))

    if action == "list_runtimes":
        return svc.sync_and_list_runtimes(
            account=params.get("account") or None,
            sync_remote=bool(params.get("sync_remote", True)),
        )

    if action == "adopt_runtime":
        import uuid as _uuid
        from colab_service import _accelerator_to_str, _shape_value_to_label, _variant_to_str
        from models import SessionRecord, utc_now_iso

        acct = str(params.get("account") or "").strip()
        sess_name = str(params.get("session_name") or f"image-studio-{_uuid.uuid4().hex[:6]}").strip()
        target_gpu = str(params.get("gpu") or "T4").strip().upper()
        if not acct:
            return {"ok": True, "adopted": False}

        client = svc._client_factory(acct)
        assignments = client.list_assignments()
        local_sessions = svc.repo.list_sessions(acct)
        by_ep = {s.endpoint: s for s in local_sessions}

        for remote in assignments:
            acc_val = _accelerator_to_str(remote.accelerator)
            hw = "CPU" if acc_val == "NONE" else acc_val.upper()
            if target_gpu and target_gpu not in hw and hw != "GPU":
                continue
            proxy = remote.runtime_proxy_info
            exp_at = proxy.expires_at().isoformat() if hasattr(proxy, "expires_at") else None
            if remote.endpoint in by_ep:
                existing = by_ep[remote.endpoint]
                existing.url = proxy.url
                existing.token = proxy.token
                existing.token_expires_at = exp_at
                svc.repo.upsert_session(existing)
                return {
                    "ok": True,
                    "adopted": True,
                    "account": acct,
                    "session_name": existing.session_name,
                    "endpoint": existing.endpoint,
                    "hardware": hw,
                }
            chosen = sess_name
            if svc.repo.get_session(acct, chosen) is not None:
                chosen = f"{sess_name}-{_uuid.uuid4().hex[:4]}"
            now_iso = utc_now_iso()
            rec = SessionRecord(
                account=acct,
                session_name=chosen,
                endpoint=remote.endpoint,
                notebook_hash=str(_uuid.uuid4()),
                url=proxy.url,
                token=proxy.token,
                token_expires_at=exp_at,
                accelerator=acc_val,
                variant=_variant_to_str(remote.variant),
                machine_shape=_shape_value_to_label(getattr(remote, "machine_shape", 0)),
                created_at=now_iso,
                last_used_at=now_iso,
            )
            svc.repo.upsert_session(rec)
            return {
                "ok": True,
                "adopted": True,
                "account": acct,
                "session_name": rec.session_name,
                "endpoint": rec.endpoint,
                "hardware": hw,
            }
        return {"ok": True, "adopted": False}

    if action == "create_runtime":
        return svc.create_runtime(
            account=params.get("account") or None,
            session_name=params.get("session_name") or None,
            gpu=params.get("gpu") or None,
            tpu=params.get("tpu") or None,
            high_mem=bool(params.get("high_mem", False)),
            fallback_gpus=params.get("fallback_gpus") or None,
        )

    if action == "stop_runtime":
        return svc.stop_runtime(
            account=params.get("account") or None,
            session_name=params.get("session_name") or None,
            stop_all_for_account=bool(params.get("stop_all_for_account", False)),
        )

    if action == "upload_file":
        return svc.upload_file(
            local_path=str(params["local_path"]),
            remote_path=str(params["remote_path"]),
            account=str(params["account"]),
            session_name=params.get("session_name") or None,
        )

    if action == "download_file":
        return svc.download_file(
            remote_path=str(params["remote_path"]),
            local_path=str(params["local_path"]),
            account=params.get("account") or None,
            session_name=params.get("session_name") or None,
        )

    if action == "exec_code":
        return svc.exec_code(
            code=str(params["code"]),
            account=params.get("account") or None,
            session_name=params.get("session_name") or None,
            gpu=params.get("gpu") or None,
            high_mem=bool(params.get("high_mem", False)),
            auto_create=bool(params.get("auto_create", True)),
            timeout_sec=float(params.get("timeout_sec", 120.0)),
            env=params.get("env") or None,
            save_images=False,
        )

    if action == "exec_file":
        return svc.exec_file(
            local_path=str(params["local_path"]),
            account=params.get("account") or None,
            session_name=params.get("session_name") or None,
            gpu=params.get("gpu") or None,
            high_mem=bool(params.get("high_mem", False)),
            auto_create=bool(params.get("auto_create", True)),
            timeout_sec=float(params.get("timeout_sec", 180.0)),
            env=params.get("env") or None,
            save_images=False,
        )

    if action == "login_start":
        return svc.auth_manager.start_login(
            account_hint=params.get("account_hint") or None,
            label=params.get("label") or None,
            open_browser=bool(params.get("open_browser", True)),
        )

    if action == "login_finish":
        return svc.auth_manager.finish_login(
            flow_id=str(params["flow_id"]),
            code=str(params["code"]),
            account=params.get("account") or None,
            label=params.get("label") or None,
        )

    if action == "remove_account":
        acct = str(params.get("account") or "").strip()
        if not acct:
            raise ValueError("remove_account requires account")
        return svc.auth_manager.remove_account(acct)

    if action == "set_default_account":
        acct = str(params.get("account") or "").strip()
        if not acct:
            raise ValueError("set_default_account requires account")
        return svc.set_default_account(acct)

    if action == "probe_account_eligibility":
        from pydantic import BaseModel, ConfigDict

        class _RawCcu(BaseModel):
            model_config = ConfigDict(extra="allow")

        acct_name = str(params.get("account") or "").strip()
        gpu_want = str(params.get("gpu") or "T4").strip().upper() or "T4"
        if not acct_name:
            raise ValueError("probe_account_eligibility requires account")
        cli = svc._client_factory(acct_name)
        raw_obj = cli._issue_request(f"{cli.colab_domain}/tun/m/ccu-info", schema=_RawCcu)
        raw_d = raw_obj.model_dump() if hasattr(raw_obj, "model_dump") else {}
        elig_gpus = [str(g).upper() for g in (raw_d.get("eligibleGpus") or [])]
        inelig_gpus = [str(g).upper() for g in (raw_d.get("ineligibleGpus") or [])]
        return {
            "ok": True,
            "account": acct_name,
            "gpu": gpu_want,
            "eligible_gpus": elig_gpus,
            "ineligible_gpus": inelig_gpus,
            "gpu_eligible": (gpu_want in elig_gpus) if (elig_gpus or inelig_gpus) else True,
            "assignments_count": int(raw_d.get("assignmentsCount") or 0),
            "ccu_balance": float(raw_d.get("currentBalance") or 0.0),
        }

    if action == "prepare_drive_cache":
        import urllib.error as _uerr
        import urllib.parse as _uparse
        import urllib.request as _ureq

        def _http_json(url: str, token: str, *, qp: str = "", method: str = "GET", payload: Any = None, timeout: float = 15.0):
            hdrs = {"Authorization": f"Bearer {token}"}
            if qp:
                hdrs["X-Goog-User-Project"] = qp
            data_b = None
            if payload is not None:
                data_b = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                hdrs["Content-Type"] = "application/json; charset=UTF-8"
            req = _ureq.Request(url, data=data_b, headers=hdrs, method=method)
            try:
                with _ureq.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    return resp.status, (json.loads(raw) if raw else {})
            except _uerr.HTTPError as he:
                raw = he.read().decode("utf-8", errors="replace")
                try:
                    return he.code, json.loads(raw)
                except Exception:
                    return he.code, {"error": raw[:300]}

        def _resolve_qp(aname: str, token: str, preferred_pid: str, auto_enable: bool):
            pid = (preferred_pid or "").strip()
            if not pid:
                st_p, d_p = _http_json("https://cloudresourcemanager.googleapis.com/v1/projects", token)
                if st_p != 200:
                    return "", f"列出 GCP 项目失败 (HTTP {st_p})", None
                projs = [
                    p.get("projectId")
                    for p in (d_p.get("projects") or [])
                    if p.get("lifecycleState") == "ACTIVE" and p.get("projectId")
                ]
                if not projs:
                    return "", "该账号暂无 ACTIVE GCP 项目", {
                        "code": "CREATE_GCP_PROJECT",
                        "account": aname,
                        "project_id": "",
                        "url": "https://console.cloud.google.com/projectcreate",
                        "button_label": f"打开浏览器为 {aname} 创建免费 GCP 项目",
                        "message": f"账号 {aname} 尚未创建 GCP 项目，请点击按钮在浏览器新建免费项目后点「我已完成，重新检测」。",
                    }
                pid = str(projs[0])
            svc_url = f"https://serviceusage.googleapis.com/v1/projects/{_uparse.quote(pid)}/services/drive.googleapis.com"
            st_s, d_s = _http_json(svc_url, token)
            if st_s != 200:
                return "", f"检查 drive.googleapis.com 状态失败 (HTTP {st_s})", None
            if d_s.get("state") == "ENABLED":
                return pid, "", None
            if not auto_enable:
                return "", f"项目 {pid} 尚未启用 drive.googleapis.com", {
                    "code": "ENABLE_DRIVE_API",
                    "account": aname,
                    "project_id": pid,
                    "url": "https://console.developers.google.com/terms/universal",
                    "enable_url": f"https://console.cloud.google.com/apis/library/drive.googleapis.com?project={_uparse.quote(pid)}",
                    "button_label": f"打开浏览器同意条款（{aname}）",
                    "message": f"账号 {aname}（项目 {pid}）尚未启用 Google Drive API；可点「尝试自动启用」或在浏览器完成授权。",
                }
            st_en, d_en = _http_json(f"{svc_url}:enable", token, method="POST", payload={})
            if st_en not in (200, 201, 202):
                err_txt = json.dumps(d_en, ensure_ascii=False)
                if "UREQ_TOS_NOT_ACCEPTED" in err_txt or "terms/universal" in err_txt:
                    return "", f"项目 {pid} 需先同意 Google Cloud 服务条款", {
                        "code": "ACCEPT_GCP_TOS",
                        "account": aname,
                        "project_id": pid,
                        "url": "https://console.developers.google.com/terms/universal",
                        "enable_url": f"https://console.cloud.google.com/apis/library/drive.googleapis.com?project={_uparse.quote(pid)}",
                        "button_label": f"打开浏览器同意条款（{aname}）",
                        "message": f"账号 {aname}（项目 {pid}）需先在浏览器用该账号点一次「同意条款」，完成后点右侧「我已完成，立即启用」。",
                    }
                return "", f"自动启用 drive.googleapis.com 失败 (HTTP {st_en})", {
                    "code": "ENABLE_DRIVE_API",
                    "account": aname,
                    "project_id": pid,
                    "url": f"https://console.cloud.google.com/apis/library/drive.googleapis.com?project={_uparse.quote(pid)}",
                    "button_label": f"打开浏览器手动启用 Drive API（{aname}）",
                    "message": f"账号 {aname}（项目 {pid}）自动启用 Drive API 返回 HTTP {st_en}，请点按钮在浏览器手工启用。",
                }
            op_name = d_en.get("name")
            if op_name and not d_en.get("done"):
                deadline = time.monotonic() + 25.0
                while time.monotonic() < deadline:
                    st_o, d_o = _http_json(f"https://serviceusage.googleapis.com/v1/{op_name}", token)
                    if st_o == 200 and d_o.get("done"):
                        break
                    time.sleep(1.2)
            return pid, "", None

        req_acc = str(params.get("account") or "auto").strip() or "auto"
        pref_acc = str(params.get("preferred_account") or "").strip()
        cached_qp = dict(params.get("cached_quota_projects") or {})
        auto_enable = bool(params.get("auto_enable", False))

        all_accts_data = svc.list_accounts(refresh_usage=False)
        all_names = [
            str(a.get("account") or a.get("name") or "")
            for a in (all_accts_data.get("accounts") or [])
            if isinstance(a, dict) and (a.get("account") or a.get("name"))
        ]
        if not all_names:
            return {"ok": True, "enabled": False, "reason": "尚未绑定任何 Google 账号，请先点击「+ 绑定账号」"}

        if req_acc.lower() != "auto" and req_acc in all_names:
            candidates = [req_acc]
        else:
            candidates = []
            if pref_acc and pref_acc in all_names:
                candidates.append(pref_acc)
            for n in all_names:
                if n not in candidates:
                    candidates.append(n)

        reasons: list[str] = []
        action_by_acc: Dict[str, Dict[str, Any]] = {}
        net_err_accounts: set[str] = set()
        quota_updates: Dict[str, str] = {}

        for aname in candidates:
            try:
                if hasattr(svc.auth_manager, "get_credentials"):
                    creds = svc.auth_manager.get_credentials(aname)
                    token = str(getattr(creds, "token", "") or "")
                elif hasattr(svc.auth_manager, "get_valid_access_token"):
                    tok_obj = svc.auth_manager.get_valid_access_token(aname)
                    token = tok_obj[0] if isinstance(tok_obj, tuple) else str(tok_obj or "")
                else:
                    token = ""
                if not token:
                    reasons.append(f"{aname}: 未获取到有效 OAuth Token")
                    continue
                pid, err_msg, act = _resolve_qp(aname, token, str(cached_qp.get(aname) or ""), auto_enable)
                if pid:
                    quota_updates[aname] = pid
                    return {
                        "ok": True,
                        "enabled": True,
                        "account": aname,
                        "project_id": pid,
                        "quota_project_id": pid,
                        "access_token": token,
                        "quota_map_updates": quota_updates,
                        "message": f"Google Drive 缓存就绪（账号 {aname} · 项目 {pid}）",
                    }
                if err_msg:
                    reasons.append(f"{aname}: {err_msg}")
                if act:
                    action_by_acc[aname] = act
            except Exception as exc:
                if _is_transient_drive_net_err(exc):
                    net_err_accounts.add(aname)
                reasons.append(f"{aname}: {type(exc).__name__}: {exc}")

        return _build_drive_failure_payload(
            req_acc=req_acc,
            pref_acc=pref_acc,
            cached_qp=cached_qp,
            reasons=reasons,
            action_by_acc=action_by_acc,
            net_err_accounts=net_err_accounts,
            quota_updates=quota_updates,
        )

    raise ValueError(f"Unsupported bridge RPC action: {action!r}")


def _serve_forever() -> int:
    proto_fd = os.dup(1)
    proto_out = os.fdopen(proto_fd, "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr

    svc: Any = None
    init_err: str = ""
    try:
        bridge_home = _setup_sys_path()
        svc = _build_local_service(bridge_home)
    except Exception as exc:
        init_err = f"{type(exc).__name__}: {exc}"

    def _emit(payload: Dict[str, Any]) -> None:
        proto_out.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")
        proto_out.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            action = str(req.get("action") or "").strip()
            params = req.get("params") if isinstance(req.get("params"), dict) else {}
            if action == "__shutdown__":
                _emit({"id": req_id, "ok": True, "result": {"shutdown": True}})
                break
            if action == "__ping__":
                _emit({"id": req_id, "ok": True, "result": {"ok": True, "pid": os.getpid()}})
                continue
            if svc is None:
                _emit({"id": req_id, "ok": False, "error": init_err or "bridge service init failed"})
                continue
            result = _dispatch_with_service(svc, action, params)
            _emit({"id": req_id, "ok": True, "result": result})
        except Exception as exc:
            _emit({
                "id": req_id,
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc(limit=4),
            })
    return 0


def main() -> int:
    if "--serve" in sys.argv[1:]:
        return _serve_forever()
    raw = sys.stdin.read().strip()
    if not raw:
        print(json.dumps({"ok": False, "error": "empty RPC stdin"}, ensure_ascii=False))
        return 1
    try:
        req = json.loads(raw)
        action = str(req.get("action") or "").strip()
        params = req.get("params") if isinstance(req.get("params"), dict) else {}
        if action == "__ping__":
            print(json.dumps({"ok": True, "result": {"ok": True, "pid": os.getpid()}}, ensure_ascii=False))
            return 0
        bridge_home = _setup_sys_path()
        svc = _build_local_service(bridge_home)
        res = _dispatch_with_service(svc, action, params)
        print(json.dumps({"ok": True, "result": res}, ensure_ascii=False, default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

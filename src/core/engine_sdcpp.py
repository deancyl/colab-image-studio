"""Primary Engine Adapter: `stable-diffusion.cpp` (sd-server + sd-cli) with Drive binary/model cache."""

from __future__ import annotations

import json
import textwrap
from typing import Any, Dict, List

try:
    from .engine_base import GenerateRequest, ImageEngineAdapter, build_common_health_probe_code, sanitize_lora_filename
    from .remote_drive_helper import get_drive_rest_client_code
except (ImportError, ValueError):
    from core.engine_base import GenerateRequest, ImageEngineAdapter, build_common_health_probe_code, sanitize_lora_filename  # type: ignore
    from core.remote_drive_helper import get_drive_rest_client_code  # type: ignore

ALLOWED_SAMPLERS = frozenset({
    "euler", "euler_a", "heun", "dpm2", "dpm++2s_a", "dpm++2m", "dpm++2mv2", "dpm++2m_sde", "dpm++2m_sde_bt", "res_2s", "res_multistep", "er_sde", "ipndm", "lcm", "ddim_trailing", "tcd"
})
ALLOWED_ATTN_TYPES = frozenset({
    "auto", "flash", "int8", "sage", "sage1", "sage2", "sage3", "off,diffusion=flash"
})
_REF_ANCHOR_RE = None


def _has_ref_image_anchor(text: str) -> bool:
    import re as _re
    global _REF_ANCHOR_RE
    if _REF_ANCHOR_RE is None:
        _REF_ANCHOR_RE = _re.compile(r"(?:图\s*1|参考图\s*1?|原图|image\s*1|img\s*1)", _re.IGNORECASE)
    return bool(_REF_ANCHOR_RE.search(text or ""))


def _has_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in (text or ""))


def build_sdcpp_cli_args(plan: Dict[str, Any], *, server_mode: bool = True) -> List[str]:
    """Assemble deterministic `sd-server` or `sd-cli` command-line flags."""
    args: List[str] = []
    if server_mode:
        port = int(plan.get("sd_server_port") or 8088)
        args.extend(["--listen-ip", "127.0.0.1", "--listen-port", str(port)])

    mode = str(plan.get("model_mode") or "diffusion_model")
    if mode == "checkpoint":
        args.extend(["-m", "{MODEL_PATH}"])
    else:
        args.extend(["--diffusion-model", "{MODEL_PATH}"])
        if plan.get("vae_path"):
            args.extend(["--vae", "{VAE_PATH}"])
        if plan.get("llm_path"):
            args.extend(["--llm", "{LLM_PATH}"])
        if plan.get("tokenizer_path"):
            args.extend(["--tokenizer", "{TOKENIZER_PATH}"])
        if plan.get("llm_vision_path"):
            args.extend(["--llm_vision", "{LLM_VISION_PATH}"])

    raw_attn = str(plan.get("attn_type") or "").strip().lower()
    if raw_attn in ALLOWED_ATTN_TYPES:
        args.extend(["--attn-type", raw_attn])
    elif plan.get("diffusion_fa", True):
        args.extend(["--attn-type", "off,diffusion=flash"])
    if plan.get("offload_to_cpu", False):
        args.append("--offload-to-cpu")
    if plan.get("lora_dir"):
        args.extend(["--lora-model-dir", "{LORA_DIR}"])
    sched = str(plan.get("scheduler") or "").strip().lower()
    if sched:
        args.extend(["--scheduler", sched])
    sigmas = str(plan.get("sigmas") or "").strip()
    if sigmas:
        args.extend(["--sigmas", sigmas])
    flow_shift = plan.get("flow_shift")
    if flow_shift is not None and float(flow_shift) > 0:
        fs_val = float(flow_shift)
        fs_str = str(int(fs_val)) if abs(fs_val - round(fs_val)) < 1e-6 else f"{fs_val:g}"
        args.extend(["--flow-shift", fs_str])
    cache_mode = str(plan.get("cache_mode") or "").strip().lower()
    est_steps = plan.get("default_steps")
    if est_steps is None and isinstance(plan.get("scenario"), dict):
        est_steps = plan["scenario"].get("default_steps")
    if cache_mode == "taylorseer" and est_steps is not None and int(est_steps) < 16:
        # Never enable TaylorSeer caching on distilled/turbo low-step schedules.
        cache_mode = ""
    if cache_mode:
        args.extend(["--cache-mode", cache_mode])
        cache_opt = str(plan.get("cache_option") or "").strip()
        if cache_opt:
            args.extend(["--cache-option", cache_opt])
    # Never enable any NSFW / safety checker filter; full user prompt passthrough.
    return args


class StableDiffusionCppEngine(ImageEngineAdapter):
    """Pure C++/CUDA `stable-diffusion.cpp` engine running headless inside Colab GPU."""

    engine_id = "sd-cpp"

    def build_deploy_script(self, plan: Dict[str, Any]) -> str:
        spec = plan.get("model_spec") or {}
        cli_template = build_sdcpp_cli_args({
            "sd_server_port": int(plan.get("sd_server_port") or 8088),
            "model_mode": str(spec.get("mode") or "diffusion_model"),
            "vae_path": bool(spec.get("vae_repo") or spec.get("vae_url")),
            "llm_path": bool(spec.get("llm_repo") or spec.get("llm_url")),
            "tokenizer_path": bool(spec.get("tokenizer_repo") or spec.get("tokenizer_url")),
            "llm_vision_path": bool(spec.get("llm_vision_repo") or spec.get("llm_vision_url")),
            "diffusion_fa": bool(plan.get("diffusion_fa", True)),
            "attn_type": plan.get("attn_type") or "",
            "offload_to_cpu": bool(plan.get("offload_to_cpu", False)),
            "lora_dir": True,
            "scheduler": plan.get("scheduler") or "",
            "sigmas": plan.get("sigmas") or "",
            "flow_shift": plan.get("flow_shift"),
            "cache_mode": plan.get("cache_mode") or "",
            "cache_option": plan.get("cache_option") or "",
            "default_steps": plan.get("default_steps") if plan.get("default_steps") is not None else spec.get("default_steps"),
        }, server_mode=True)
        plan_with_cli = dict(plan)
        plan_with_cli["_sd_server_cli_template"] = cli_template
        cfg_json = json.dumps(plan_with_cli, ensure_ascii=False)
        body = textwrap.dedent(f"""\
            import concurrent.futures, contextlib, glob, hashlib, importlib.util, json, os, re, shutil, subprocess, sys, threading, time, urllib.error, urllib.parse, urllib.request
            from pathlib import Path

            CFG = json.loads({cfg_json!r})
            WORK_DIR = Path("/content/colab_image_studio")
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            STATUS_FILE = WORK_DIR / "deploy_status.json"
            LOG_FILE = WORK_DIR / "sd_server.log"
            DRIVE_AUTH_FILE = WORK_DIR / ".drive_auth.json"
            _STATUS_LOCK = threading.Lock()

            def write_status(stage, msg, progress=0, extra=None):
                data = {{
                    "deploy_id": CFG.get("deploy_id", ""),
                    "engine": "sd-cpp",
                    "stage": stage,
                    "message": msg,
                    "progress": progress,
                    "ts": time.time(),
                }}
                if extra:
                    data.update(extra)
                with _STATUS_LOCK:
                    tmp = STATUS_FILE.with_suffix(f".{{threading.get_ident()}}.tmp")
                    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, STATUS_FILE)

            def run_cmd(cmd, cwd=None, check=True):
                proc = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
                if check and proc.returncode != 0:
                    raise RuntimeError(f"Command failed ({{proc.returncode}}): {{' '.join(cmd)}}\\n{{proc.stdout[-1500:]}}")
                return proc.stdout

            def detect_gpu_arch():
                out = run_cmd(["nvidia-smi", "--query-gpu=name,compute_cap,memory.total", "--format=csv,noheader"], check=False).strip()
                if not out:
                    return ("T4", "75", 15360)
                parts = [p.strip() for p in out.splitlines()[0].split(",")]
                name = parts[0] if len(parts) > 0 else "T4"
                cc = parts[1].replace(".", "") if len(parts) > 1 else "75"
                mem = int(parts[2].split()[0]) if len(parts) > 2 and parts[2].split()[0].isdigit() else 15360
                return (name, cc, mem)

            def init_drive_client():
                if not CFG.get("drive_cache_enabled") or not DRIVE_AUTH_FILE.is_file():
                    return None
                try:
                    auth = json.loads(DRIVE_AUTH_FILE.read_text(encoding="utf-8"))
                    tok = str(auth.get("access_token") or "").strip()
                    qp = str(auth.get("quota_project_id") or "").strip()
                    if not tok:
                        return None
                    cli = DriveRestClient(tok, qp)
                    cli.init_layout()
                    return cli
                except Exception:
                    return None

            def _cuda_env():
                env = os.environ.copy()
                cur = env.get("LD_LIBRARY_PATH", "")
                sys_paths = [
                    "/usr/lib64-nvidia",
                    "/usr/local/cuda/lib64",
                    "/usr/local/cuda/targets/x86_64-linux/lib",
                    "/usr/lib/x86_64-linux-gnu",
                ]
                py_nvidia = sorted(set(glob.glob("/usr/local/lib/python*/dist-packages/nvidia/*/lib")))
                parts = []
                for p in sys_paths + ([cur] if cur else []) + py_nvidia:
                    for item in str(p).split(":"):
                        item = item.strip()
                        if item and item not in parts and os.path.isdir(item):
                            parts.append(item)
                env["LD_LIBRARY_PATH"] = ":".join(parts)
                return env

            def verify_sdcpp_binaries(sd_server, sd_cli=None):
                if not sd_server.is_file():
                    return False, "sd-server binary missing"
                try:
                    os.chmod(sd_server, 0o755)
                    if sd_cli and sd_cli.is_file():
                        os.chmod(sd_cli, 0o755)
                    r = subprocess.run([str(sd_server), "--help"], capture_output=True, timeout=10, env=_cuda_env())
                    if r.returncode == 0:
                        return True, ""
                    err = (r.stderr or r.stdout or b"").decode("utf-8", errors="replace").strip().replace("\\n", " ")[:180]
                    return False, f"rc={{r.returncode}} {{err}}"
                except Exception as exc:
                    return False, f"{{type(exc).__name__}}: {{exc}}"

            def ensure_sdcpp_binaries(arch, drive_cli):
                bin_dir = WORK_DIR / "bin"
                bin_dir.mkdir(exist_ok=True)
                sd_server = bin_dir / "sd-server"
                sd_cli = bin_dir / "sd-cli"
                warmup_mode = str(CFG.get("warmup_mode") or "release_first").strip().lower()
                force_rebuild = bool(CFG.get("force_rebuild_engine", False))
                prebuilt_tpl = str(CFG.get("prebuilt_release_url_template") or "").strip()
                fallback_reason = ""

                if not force_rebuild:
                    ok_bin, _ = verify_sdcpp_binaries(sd_server, sd_cli)
                    if ok_bin:
                        return sd_server, sd_cli

                tar_name = f"sd-cpp-sm{{arch}}.tar.gz"
                local_tar = WORK_DIR / tar_name
                if not force_rebuild and drive_cli:
                    try:
                        write_status("downloading_engine", f"正在检查 Google Drive 预编译缓存 ({{tar_name}})...", 15)
                        if drive_cli.download_file("bin", tar_name, local_tar):
                            write_status("downloading_engine", f"命中 Drive 缓存！正在解压并烟测 sd-cpp (sm_{{arch}})...", 22)
                            run_cmd(["tar", "-xzf", str(local_tar), "-C", str(bin_dir)])
                            with contextlib.suppress(OSError):
                                local_tar.unlink()
                            ok_drv, err_drv = verify_sdcpp_binaries(sd_server, sd_cli)
                            if ok_drv:
                                return sd_server, sd_cli
                            fallback_reason = f"Drive 缓存烟测失败: {{err_drv}}"
                            print(f"[WARN] {{fallback_reason}}", flush=True)
                            write_status("downloading_engine", f"{{fallback_reason}}，尝试 GitHub 预编译包...", 16)
                    except Exception as exc:
                        print(f"[WARN] Drive cache check failed: {{exc}}", flush=True)

                if not force_rebuild and warmup_mode == "release_first" and prebuilt_tpl:
                    try:
                        dl_url = prebuilt_tpl.replace("{{arch}}", str(arch))
                        write_status("downloading_engine", f"正在尝试直拉 GitHub Release 预编译包 ({{tar_name}})...", 17)
                        req = urllib.request.Request(dl_url, headers={{"User-Agent": "ColabImageStudio/1.0"}})
                        tmp_tar = local_tar.with_suffix(".part")
                        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp_tar, "wb") as fh:
                            shutil.copyfileobj(resp, fh, 1024 * 1024)
                        os.replace(tmp_tar, local_tar)
                        run_cmd(["tar", "-xzf", str(local_tar), "-C", str(bin_dir)])
                        ok_rel, err_rel = verify_sdcpp_binaries(sd_server, sd_cli)
                        if ok_rel:
                            write_status("downloading_engine", f"预编译包 ({{tar_name}}) 烟测通过！免编译秒启...", 28)
                            if drive_cli:
                                with contextlib.suppress(Exception):
                                    drive_cli.upload_file("bin", tar_name, local_tar)
                            with contextlib.suppress(OSError):
                                local_tar.unlink()
                            return sd_server, sd_cli
                        with contextlib.suppress(OSError):
                            local_tar.unlink()
                        fallback_reason = f"预编译包烟测失败: {{err_rel}}"
                        print(f"[WARN] {{fallback_reason}}", flush=True)
                        write_status("downloading_engine", f"{{fallback_reason}}，自动回退源码编译...", 18)
                    except Exception as exc:
                        fallback_reason = f"预编译包拉取失败: {{type(exc).__name__}}: {{exc}}"
                        print(f"[WARN] {{fallback_reason}}", flush=True)
                        write_status("downloading_engine", f"{{fallback_reason}}，自动回退源码编译...", 18)
                elif not force_rebuild and warmup_mode == "release_first" and not prebuilt_tpl:
                    fallback_reason = "未配置预编译包 URL 模板"

                reason_tag = f"（原因: {{fallback_reason}}）" if fallback_reason else ""
                if force_rebuild:
                    write_status("downloading_engine", f"已开启「强制最新源码重编」，正在重新编译 stable-diffusion.cpp CUDA (sm_{{arch}})（T4 约 15~30 分钟）...", 18)
                else:
                    write_status("downloading_engine", f"首次编译 stable-diffusion.cpp CUDA (sm_{{arch}}){{reason_tag}}（T4 首次约 15~30 分钟，完成后自动回传至 Drive 缓存，下次秒启）...", 18)
                src_dir = WORK_DIR / "sd_cpp_src"
                if not src_dir.is_dir():
                    write_status("downloading_engine", f"正在拉取 stable-diffusion.cpp 源码仓库...{{reason_tag}}", 18)
                    run_cmd(["git", "clone", "--depth", "1", "--recursive", "https://github.com/leejet/stable-diffusion.cpp", str(src_dir)])
                build_dir = src_dir / "build"
                build_dir.mkdir(exist_ok=True)
                write_status("downloading_engine", f"正在配置 CMake CUDA (sm_{{arch}}) 构建环境（已裁剪无关量化模板与测试）...{{reason_tag}}", 19)
                cmake_cmd = [
                    "cmake", "..",
                    "-DCMAKE_BUILD_TYPE=Release",
                    "-DSD_CUDA=ON",
                    f"-DCMAKE_CUDA_ARCHITECTURES={{arch}}",
                    "-DGGML_CUDA_FA_ALL_QUANTS=OFF",
                    "-DGGML_BUILD_TESTS=OFF",
                    "-DGGML_BUILD_EXAMPLES=OFF",
                ]
                if not (build_dir / "CMakeCache.txt").is_file() and shutil.which("ninja"):
                    cmake_cmd.extend(["-G", "Ninja"])
                run_cmd(cmake_cmd, cwd=str(build_dir))

                build_cmd = ["cmake", "--build", ".", "--target", "sd-server", "-j", str(os.cpu_count() or 2)]
                proc = subprocess.Popen(
                    build_cmd,
                    cwd=str(build_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    errors="replace",
                )
                last_lines = []
                last_emit = 0.0
                pct_re = re.compile(r"\\[(?:\\s*(\\d{{1,3}})%|(\\d+)/(\\d+))\\]\\s*(.*)")
                assert proc.stdout is not None
                for raw_ln in proc.stdout:
                    ln = raw_ln.strip()
                    if ln:
                        last_lines.append(ln)
                        if len(last_lines) > 40:
                            last_lines.pop(0)
                    m = pct_re.match(ln)
                    now_t = time.time()
                    if m and (now_t - last_emit >= 2.0):
                        if m.group(1):
                            bpct = max(0, min(100, int(m.group(1))))
                        else:
                            cur_s, tot_s = int(m.group(2)), max(1, int(m.group(3)))
                            bpct = max(0, min(100, int(cur_s * 100 / tot_s)))
                        detail = (m.group(4) or "").strip()
                        short_target = detail.split("/")[-1][:42] if detail else ""
                        mapped_pct = 19 + int(bpct * 0.11)
                        write_status(
                            "downloading_engine",
                            f"正在编译 stable-diffusion.cpp CUDA (sm_{{arch}}) [{{bpct}}%] {{short_target}}（T4 首次约 15~30 分钟）...",
                            mapped_pct,
                        )
                        last_emit = now_t
                rc = proc.wait()
                if rc != 0:
                    raise RuntimeError(f"Command failed ({{rc}}): {{' '.join(build_cmd)}}\\n" + "\\n".join(last_lines[-20:]))

                found = list(build_dir.rglob("sd-server"))
                if not found:
                    raise RuntimeError("Compiled binary sd-server not found in build output")
                shutil.copy2(found[0], bin_dir / "sd-server")
                os.chmod(bin_dir / "sd-server", 0o755)

                if drive_cli:
                    try:
                        write_status("downloading_engine", "正在将编译好的 sd-server 回传至 Google Drive（下次换号秒启）...", 30)
                        tar_members = ["sd-server"] + (["sd-cli"] if sd_cli.is_file() else [])
                        run_cmd(["tar", "-czf", str(local_tar), "-C", str(bin_dir), *tar_members], check=False)
                        if local_tar.is_file():
                            drive_cli.upload_file("bin", tar_name, local_tar)
                            with contextlib.suppress(OSError):
                                local_tar.unlink()
                    except Exception:
                        pass
                return sd_server, sd_cli

            def download_asset(repo, filename, direct_url, target_dir, drive_cli=None, min_bytes=1024 * 1024, keep_basename=False, preferred_name=""):
                target_dir.mkdir(parents=True, exist_ok=True)
                if direct_url:
                    fname = str(preferred_name or "").strip() or direct_url.split("?")[0].rstrip("/").split("/")[-1] or "custom_model.safetensors"
                    if not any(fname.endswith(ext) for ext in (".safetensors", ".gguf", ".ckpt", ".pt", ".json")):
                        fname += ".safetensors"
                    dst = target_dir / fname
                    if dst.is_file() and dst.stat().st_size >= min_bytes:
                        return dst, None
                    if drive_cli:
                        with contextlib.suppress(Exception):
                            if drive_cli.download_file("models", fname, dst):
                                return dst, None
                    headers = {{"User-Agent": "ColabImageStudio/1.0"}}
                    civitai_key = str(CFG.get("civitai_api_key") or "").strip()
                    url = direct_url
                    if civitai_key and "civitai.com" in url and "token=" not in url:
                        sep = "&" if "?" in url else "?"
                        url = f"{{url}}{{sep}}token={{civitai_key}}"
                    req = urllib.request.Request(url, headers=headers)
                    tmp = dst.with_suffix(dst.suffix + f".{{threading.get_ident()}}.part")
                    with urllib.request.urlopen(req, timeout=600) as resp:
                        ctype = str(resp.headers.get("Content-Type") or "").lower()
                        if "text/html" in ctype or "application/xhtml" in ctype:
                            raise RuntimeError(
                                "下载返回了登录网页而非模型权重文件（常见于 Civitai 需要鉴权或账号未开启 NSFW 展示）。"
                                "请检查 Civitai API Key 是否有效并已保存在设置中。"
                            )
                        with open(tmp, "wb") as out:
                            shutil.copyfileobj(resp, out, 1024 * 1024)
                    if not tmp.is_file() or tmp.stat().st_size < min_bytes:
                        sz = tmp.stat().st_size if tmp.is_file() else 0
                        with contextlib.suppress(OSError):
                            tmp.unlink()
                        raise RuntimeError(f"下载的模型文件过小（{{sz}} 字节），疑似下载被拦截或链接失效")
                    os.replace(tmp, dst)
                    upload_item = None
                    if drive_cli and dst.stat().st_size <= DRIVE_MAX_UPLOAD_BYTES:
                        upload_item = {{"folder_key": "models", "filename": fname, "src_path": str(dst)}}
                    return dst, upload_item

                if not repo or not filename:
                    return None, None
                raw_name = Path(filename).name if keep_basename else filename.replace("/", "_")
                if re.fullmatch(r"[A-Za-z0-9._-]+", raw_name):
                    safe_name = raw_name
                else:
                    stem, dot, ext = raw_name.rpartition(".")
                    ext_clean = re.sub(r"[^A-Za-z0-9]+", "", ext) if dot else ""
                    stem_src = stem if dot else raw_name
                    stem_clean = re.sub(r"[^A-Za-z0-9._-]+", "_", stem_src).strip("._") or "asset"
                    short_h = hashlib.sha1(filename.encode("utf-8", errors="replace")).hexdigest()[:8]
                    safe_name = f"{{stem_clean}}_{{short_h}}.{{ext_clean}}" if ext_clean else f"{{stem_clean}}_{{short_h}}"
                dst = target_dir / safe_name
                if dst.is_file() and dst.stat().st_size >= min_bytes:
                    return dst, None
                # Public HuggingFace repos download dramatically faster via multi-threaded hf_transfer than single-stream Drive REST.
                hf_failed = False
                if min_bytes >= 1024 * 1024 and importlib.util.find_spec("hf_transfer") is None:
                    with contextlib.suppress(Exception):
                        run_cmd([sys.executable, "-m", "pip", "install", "-q", "hf_transfer"], check=False)
                if importlib.util.find_spec("hf_transfer") is not None:
                    os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "1")
                try:
                    try:
                        import huggingface_hub
                    except ImportError:
                        run_cmd([sys.executable, "-m", "pip", "install", "-q", "huggingface_hub"])
                        import huggingface_hub
                    token = str(CFG.get("hf_token") or "").strip() or None
                    hf_cache = target_dir / f"_hf_cache_{{threading.get_ident()}}"
                    local_file = huggingface_hub.hf_hub_download(
                        repo_id=repo,
                        filename=filename,
                        local_dir=str(hf_cache),
                        token=token,
                    )
                    tmp_dst = dst.with_suffix(dst.suffix + f".{{threading.get_ident()}}.mv")
                    shutil.move(str(local_file), str(tmp_dst))
                    os.replace(tmp_dst, dst)
                    with contextlib.suppress(Exception):
                        shutil.rmtree(hf_cache, ignore_errors=True)
                except Exception:
                    hf_failed = True
                if hf_failed and drive_cli:
                    with contextlib.suppress(Exception):
                        if drive_cli.download_file("models", safe_name, dst):
                            return dst, None
                if hf_failed and (not dst.is_file() or dst.stat().st_size < min_bytes):
                    raise RuntimeError(f"无法从 HuggingFace 或 Drive 缓存获取资产: {{repo}}/{{filename}}")
                upload_item = None
                if drive_cli and dst.stat().st_size <= DRIVE_MAX_UPLOAD_BYTES:
                    upload_item = {{"folder_key": "models", "filename": safe_name, "src_path": str(dst)}}
                return dst, upload_item

            def main():
                try:
                    prev_status = {{}}
                    if STATUS_FILE.is_file():
                        with contextlib.suppress(Exception):
                            prev_status = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
                    gpu_name, arch, mem_mib = detect_gpu_arch()
                    write_status("booting", f"已就绪 GPU: {{gpu_name}} (sm_{{arch}}, {{mem_mib/1024:.2f}} GiB)", 12, {{"gpu_name": gpu_name, "mem_mib": mem_mib}})
                    drive_cli = init_drive_client()
                    sd_server, _sd_cli = ensure_sdcpp_binaries(arch, drive_cli)

                    models_dir = WORK_DIR / "models"
                    loras_dir = WORK_DIR / "loras"
                    models_dir.mkdir(parents=True, exist_ok=True)
                    loras_dir.mkdir(parents=True, exist_ok=True)

                    spec = CFG.get("model_spec") or {{}}
                    mode = spec.get("mode", "diffusion_model")
                    tasks = []
                    if mode == "checkpoint":
                        tasks.append(("main", "主权重", spec.get("checkpoint_repo"), spec.get("checkpoint_file"), spec.get("checkpoint_url", ""), models_dir, 1024 * 1024, False, spec.get("checkpoint_filename", "")))
                    else:
                        tasks.append(("main", "主权重", spec.get("diffusion_repo"), spec.get("diffusion_file"), spec.get("diffusion_url", ""), models_dir, 1024 * 1024, False, spec.get("diffusion_filename", "")))
                        if spec.get("vae_repo") or spec.get("vae_url"):
                            tasks.append(("vae", "VAE", spec.get("vae_repo"), spec.get("vae_file"), spec.get("vae_url", ""), models_dir, 1024 * 1024, False, ""))
                        if spec.get("llm_repo") or spec.get("llm_url"):
                            tasks.append(("llm", "文本编码器", spec.get("llm_repo"), spec.get("llm_file"), spec.get("llm_url", ""), models_dir, 1024 * 1024, False, ""))
                        if spec.get("tokenizer_repo") or spec.get("tokenizer_url"):
                            tasks.append(("tokenizer", "词表", spec.get("tokenizer_repo"), spec.get("tokenizer_file"), spec.get("tokenizer_url", ""), models_dir, 1024, False, ""))
                        if spec.get("llm_vision_repo") or spec.get("llm_vision_url"):
                            tasks.append(("llm_vision", "视觉投影", spec.get("llm_vision_repo"), spec.get("llm_vision_file"), spec.get("llm_vision_url", ""), models_dir, 1024 * 1024, False, ""))
                        if spec.get("edit_lora_repo") and spec.get("edit_lora_file"):
                            tasks.append(("edit_lora", "改图 LoRA", spec.get("edit_lora_repo"), spec.get("edit_lora_file"), spec.get("edit_lora_url", ""), loras_dir, 1024 * 1024, True, ""))

                    write_status("downloading_model", f"正在并行拉取/校验 {{len(tasks)}} 个模型资产（命中 Drive 缓存免重下）...", 40)
                    resolved = {{}}
                    pending_uploads = []
                    done_labels = []
                    with concurrent.futures.ThreadPoolExecutor(max_workers=min(3, max(1, len(tasks)))) as pool:
                        fut_map = {{
                            pool.submit(download_asset, t[2], t[3], t[4], t[5], drive_cli, t[6], t[7], t[8]): (t[0], t[1])
                            for t in tasks
                        }}
                        for fut in concurrent.futures.as_completed(fut_map):
                            key, label = fut_map[fut]
                            path_obj, up_item = fut.result()
                            resolved[key] = path_obj
                            if up_item:
                                pending_uploads.append(up_item)
                            done_labels.append(label)
                            pct = 40 + int(32 * len(done_labels) / max(1, len(tasks)))
                            write_status("downloading_model", f"并行下载模型资产中（{{len(done_labels)}}/{{len(tasks)}} 已就绪：{{'、'.join(done_labels)}}）...", pct)

                    model_path = resolved.get("main")
                    vae_path = resolved.get("vae")
                    llm_path = resolved.get("llm")
                    tokenizer_path = resolved.get("tokenizer")
                    llm_vision_path = resolved.get("llm_vision")

                    if pending_uploads and drive_cli and DRIVE_AUTH_FILE.is_file():
                        with contextlib.suppress(Exception):
                            spawn_async_drive_uploader(WORK_DIR, pending_uploads, DRIVE_AUTH_FILE, DRIVE_MAX_UPLOAD_BYTES)

                    if not model_path or not Path(model_path).is_file():
                        raise RuntimeError("未找到可用的主模型权重文件")

                    def _probe_sdcpp_capabilities(bin_path):
                        caps = {{"supports_attn_type": False, "supports_cache_mode": False, "supports_taylorseer": False}}
                        try:
                            pr = subprocess.run([str(bin_path), "--help"], capture_output=True, timeout=10, env=_cuda_env())
                            htxt = ((pr.stdout or b"") + b"\\n" + (pr.stderr or b"")).decode("utf-8", errors="replace").lower()
                            caps["supports_attn_type"] = "--attn-type" in htxt
                            caps["supports_cache_mode"] = "--cache-mode" in htxt
                            caps["supports_taylorseer"] = "taylorseer" in htxt
                        except Exception:
                            pass
                        return caps

                    bin_caps = _probe_sdcpp_capabilities(sd_server)
                    port = int(CFG.get("sd_server_port") or 8088)
                    tpl_args = list(CFG.get("_sd_server_cli_template") or [])
                    repl_map = {{
                        "{{MODEL_PATH}}": str(model_path),
                        "{{VAE_PATH}}": str(vae_path) if vae_path else "",
                        "{{LLM_PATH}}": str(llm_path) if llm_path else "",
                        "{{TOKENIZER_PATH}}": str(tokenizer_path) if tokenizer_path else "",
                        "{{LLM_VISION_PATH}}": str(llm_vision_path) if llm_vision_path else "",
                        "{{LORA_DIR}}": str(loras_dir),
                    }}
                    cmd = [str(sd_server)]
                    skip_cache_opt = False
                    idx_a = 0
                    while idx_a < len(tpl_args):
                        tok = tpl_args[idx_a]
                        if tok == "--attn-type" and idx_a + 1 < len(tpl_args):
                            if bin_caps.get("supports_attn_type"):
                                cmd.extend([tok, tpl_args[idx_a + 1]])
                            else:
                                print("[WARN] sd-server binary does not support --attn-type; skipping flag safely", flush=True)
                            idx_a += 2
                            continue
                        if tok == "--cache-mode" and idx_a + 1 < len(tpl_args):
                            cm_val = str(tpl_args[idx_a + 1] or "").strip().lower()
                            if bin_caps.get("supports_cache_mode") and (cm_val != "taylorseer" or bin_caps.get("supports_taylorseer")):
                                cmd.extend([tok, tpl_args[idx_a + 1]])
                                skip_cache_opt = False
                            else:
                                print(f"[WARN] sd-server binary does not support --cache-mode {{cm_val}}; skipping flag safely", flush=True)
                                skip_cache_opt = True
                            idx_a += 2
                            continue
                        if tok == "--cache-option" and idx_a + 1 < len(tpl_args):
                            if not skip_cache_opt:
                                cmd.extend([tok, tpl_args[idx_a + 1]])
                            idx_a += 2
                            continue
                        if idx_a + 1 < len(tpl_args) and tpl_args[idx_a + 1] in repl_map:
                            val = repl_map[tpl_args[idx_a + 1]]
                            if val:
                                cmd.extend([tok, val])
                            idx_a += 2
                            continue
                        cmd.append(tok)
                        idx_a += 1
                    cli_sig = json.dumps(cmd, ensure_ascii=False)

                    # Idempotent reattach: only reuse live sd-server when model slots + exact CLI flags match
                    if (
                        prev_status.get("model_path") == str(model_path)
                        and prev_status.get("tokenizer_path", "") == (str(tokenizer_path) if tokenizer_path else "")
                        and prev_status.get("llm_vision_path", "") == (str(llm_vision_path) if llm_vision_path else "")
                        and prev_status.get("cli_sig") == cli_sig
                        and prev_status.get("port") == port
                    ):
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{{port}}/v1/models", timeout=2.0) as resp:
                                if resp.status == 200:
                                    write_status("ready", "sd-server 同模型热机已幂等附着（免重载防 OOM）", 100, {{
                                        "gpu_name": gpu_name,
                                        "mem_mib": mem_mib,
                                        "model_path": str(model_path),
                                        "tokenizer_path": str(tokenizer_path) if tokenizer_path else "",
                                        "llm_vision_path": str(llm_vision_path) if llm_vision_path else "",
                                        "cli_sig": cli_sig,
                                        "loras_dir": str(loras_dir),
                                        "port": port,
                                        "reattached": True,
                                    }})
                                    return
                        except Exception:
                            pass

                    # Kill any previous inference engine processes to prevent cross-engine VRAM OOM
                    for pat in ("sd-server", "diffusers_server:app", "ComfyUI/main.py"):
                        subprocess.run(["pkill", "-f", pat], check=False)
                    time.sleep(0.5)

                    write_status("starting_server", f"正在启动常驻 sd-server (端口 {{port}}) 并装载显存...", 78)
                    log_fh = open(LOG_FILE, "w", encoding="utf-8")
                    subprocess.Popen(cmd, stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True, env=_cuda_env())

                    ready = False
                    for _ in range(90):
                        time.sleep(2.0)
                        try:
                            with urllib.request.urlopen(f"http://127.0.0.1:{{port}}/v1/models", timeout=2.0) as resp:
                                if resp.status == 200:
                                    ready = True
                                    break
                        except Exception:
                            pass
                    if not ready:
                        tail = LOG_FILE.read_text(encoding="utf-8", errors="replace")[-1500:] if LOG_FILE.is_file() else ""
                        raise RuntimeError(f"sd-server 启动超时，日志尾部:\\n{{tail}}")

                    write_status("ready", "sd-server 推理引擎已就绪（零隧道直连）", 100, {{
                        "gpu_name": gpu_name,
                        "mem_mib": mem_mib,
                        "model_path": str(model_path),
                        "tokenizer_path": str(tokenizer_path) if tokenizer_path else "",
                        "llm_vision_path": str(llm_vision_path) if llm_vision_path else "",
                        "cli_sig": cli_sig,
                        "loras_dir": str(loras_dir),
                        "port": port,
                    }})
                except Exception as exc:
                    write_status("failed", f"部署失败: {{exc}}", 0, {{"error": str(exc)}})
                    raise
                finally:
                    with contextlib.suppress(OSError):
                        if DRIVE_AUTH_FILE.is_file():
                            DRIVE_AUTH_FILE.unlink()

            main()
        """)
        return get_drive_rest_client_code() + "\n" + body

    @staticmethod
    def _strip_b64_prefix(val: Optional[str]) -> str:
        s = str(val or "").strip()
        if s.startswith("data:") and "," in s:
            s = s.split(",", 1)[1].strip()
        return s

    def build_generate_code(self, req: GenerateRequest, plan: Dict[str, Any], remote_out_path: str) -> str:
        port = int(plan.get("sd_server_port") or 8088)
        sampler = req.sampler if req.sampler in ALLOWED_SAMPLERS else "euler"
        _family = str((plan.get("scenario") or {}).get("family") or plan.get("family") or "").strip().lower()
        init_b64 = self._strip_b64_prefix(req.init_image_b64)
        mask_b64 = self._strip_b64_prefix(req.mask_image_b64)
        pose_ref_b64 = self._strip_b64_prefix(getattr(req, "pose_ref_image_b64", None))
        prompt_text = req.prompt
        eff_seed = int(req.seed)
        if req.mode == "edit" and init_b64 and _family in {"qwen-image-2.1", "qwen-image", "qwen"}:
            # Explicit reference-slot anchor helps Qwen-Image-2.1 edit instructions replace backgrounds faithfully.
            if not _has_ref_image_anchor(prompt_text):
                prefix = "基于图1进行编辑：" if _has_cjk(prompt_text) else "Edit based on image 1: "
                prompt_text = f"{prefix}{prompt_text.strip()}"
            # Decorrelate explicit non-negative seed in edit mode to avoid latent self-reinforcement / oversaturation
            # when editing an image generated with the exact same txt2img seed.
            if eff_seed >= 0:
                eff_seed = (eff_seed + 7919) % 2147483647

        # Deduplicated structured LoRA array — works across ALL modes on /sdcpp/v1/img_gen.
        structured_loras: List[Dict[str, Any]] = []
        seen_lora_paths: set[str] = set()
        for lora in req.loras:
            safe_fn = sanitize_lora_filename(lora.name)
            if safe_fn and safe_fn not in seen_lora_paths:
                seen_lora_paths.add(safe_fn)
                structured_loras.append({"path": safe_fn, "multiplier": float(lora.weight)})

        edit_lora_name = str((plan.get("model_spec") or {}).get("edit_lora_name") or "").strip()
        if req.mode == "edit" and init_b64 and edit_lora_name:
            safe_edit_fn = sanitize_lora_filename(edit_lora_name)
            if safe_edit_fn and safe_edit_fn not in seen_lora_paths:
                seen_lora_paths.add(safe_edit_fn)
                structured_loras.append({"path": safe_edit_fn, "multiplier": 1.0})

        req_sched = str(getattr(req, "scheduler", "") or "").strip().lower()
        req_clip_skip = getattr(req, "clip_skip", None)
        if req_clip_skip is None:
            raw_plan_cs = plan.get("clip_skip")
            if raw_plan_cs is None and isinstance(plan.get("scenario"), dict):
                raw_plan_cs = plan["scenario"].get("clip_skip")
            if raw_plan_cs is not None:
                req_clip_skip = int(raw_plan_cs)
        req_w = max(32, (int(req.width) // 32) * 32)
        req_h = max(32, (int(req.height) // 32) * 32)
        sample_params: Dict[str, Any] = {
            "sample_steps": int(req.steps),
            "sample_method": sampler,
            "guidance": {"txt_cfg": float(req.cfg_scale)},
        }
        if req_sched:
            sample_params["scheduler"] = req_sched

        native_payload: Dict[str, Any] = {
            "prompt": prompt_text,
            "negative_prompt": req.negative_prompt or "",
            "width": req_w,
            "height": req_h,
            "seed": eff_seed,
            "output_format": "png",
            "sample_params": sample_params,
        }
        if req_clip_skip is not None and int(req_clip_skip) >= 1:
            native_payload["clip_skip"] = int(req_clip_skip)
        if structured_loras:
            native_payload["lora"] = structured_loras

        if req.mode == "img2img" and init_b64:
            native_payload["init_image"] = init_b64
            native_payload["strength"] = float(req.strength)
            native_payload["ref_images"] = []
        elif req.mode == "inpaint" and init_b64:
            native_payload["init_image"] = init_b64
            if mask_b64:
                native_payload["mask_image"] = mask_b64
            native_payload["strength"] = float(req.strength)
            native_payload["ref_images"] = []
        elif req.mode == "edit" and init_b64:
            refs = [init_b64]
            if pose_ref_b64:
                refs.append(pose_ref_b64)
            native_payload["ref_images"] = refs

        # Keep metadata marker for family-aware telemetry without affecting sd-server payload.
        _ = _family
        payload_json = json.dumps(native_payload, ensure_ascii=False)
        return textwrap.dedent(f"""\
            import base64, json, re, time, urllib.error, urllib.request
            from pathlib import Path

            t0 = time.time()
            out = Path({remote_out_path!r})
            out.parent.mkdir(parents=True, exist_ok=True)
            for _old in out.parent.glob("out_*.png"):
                try:
                    if time.time() - _old.stat().st_mtime > 180:
                        _old.unlink()
                except Exception:
                    pass
            log_file = Path("/content/colab_image_studio/sd_server.log")
            log_start = log_file.stat().st_size if log_file.is_file() else 0

            def _tail_log(n=40):
                if not log_file.is_file():
                    return "(sd_server.log missing)"
                lines = log_file.read_text(encoding="utf-8", errors="replace").splitlines()
                return "\\n".join(lines[-n:])

            payload = json.loads({payload_json!r})
            url = "http://127.0.0.1:{port}/sdcpp/v1/img_gen"
            http_req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={{"Content-Type": "application/json"}},
                method="POST",
            )
            try:
                with urllib.request.urlopen(http_req, timeout=120) as resp:
                    init_data = json.loads(resp.read().decode("utf-8"))
            except Exception as exc:
                print("SD_SERVER_LOG_TAIL:\\n" + _tail_log(), flush=True)
                raise RuntimeError(f"sdcpp img_gen submit failed: {{exc}}")
            b64_img = ""
            if isinstance(init_data, dict) and init_data.get("poll_url"):
                poll_url = "http://127.0.0.1:{port}" + str(init_data["poll_url"])
                deadline = time.time() + 600
                while time.time() < deadline:
                    time.sleep(2.0)
                    print(f"HB_WAIT:{{int(time.time()-t0)}}s", flush=True)
                    with urllib.request.urlopen(poll_url, timeout=30) as pr:
                        pdata = json.loads(pr.read().decode("utf-8"))
                    st = str(pdata.get("status") or "").lower()
                    if st in {{"done", "completed", "succeeded"}}:
                        imgs = (pdata.get("result") or {{}}).get("images") or pdata.get("images") or []
                        if imgs:
                            item = imgs[0]
                            b64_img = item if isinstance(item, str) else ((item.get("b64_json") or item.get("data") or "") if isinstance(item, dict) else "")
                        break
                    if st in {{"failed", "error", "cancelled"}}:
                        print("SD_SERVER_LOG_TAIL:\\n" + _tail_log(), flush=True)
                        raise RuntimeError(f"sdcpp img_gen failed: {{pdata}}")
            elif isinstance(init_data, dict):
                imgs = init_data.get("images") or init_data.get("data") or []
                if imgs:
                    item = imgs[0]
                    b64_img = item if isinstance(item, str) else ((item.get("b64_json") or item.get("data") or "") if isinstance(item, dict) else "")
            if not b64_img:
                print("SD_SERVER_LOG_TAIL:\\n" + _tail_log(), flush=True)
                raise RuntimeError(f"sdcpp img_gen returned no image: {{str(init_data)[:400]}}")
            if b64_img.startswith("data:"):
                b64_img = b64_img.split(",", 1)[1]
            out.write_bytes(base64.b64decode(b64_img))
            actual_steps = None
            ec_skipped = None
            cache_mode_used = {str(plan.get("cache_mode") or "").lower()!r}
            if log_file.is_file():
                with open(log_file, "r", encoding="utf-8", errors="replace") as lf:
                    lf.seek(log_start)
                    delta = lf.read()
                ms = re.findall(r"\\|\\s*(\\d+)/(\\d+)\\s*-\\s*[\\d.]+\\s*(?:s/it|it/s)", delta)
                if ms:
                    actual_steps = int(ms[-1][1])
                me = re.search(r"EasyCache skipped (\\d+)/(\\d+) steps", delta)
                if me:
                    ec_skipped = int(me.group(1))
                else:
                    mspec = re.search(r"Spectrum(?:\\s+cache)?\\s+(?:skipped|reused)\\s+(\\d+)/(\\d+)\\s+steps", delta, re.IGNORECASE)
                    if mspec:
                        ec_skipped = int(mspec.group(1))
            print("IMAGE_GEN_RESULT:" + json.dumps({{
                "ok": True,
                "seed": int(payload.get("seed", -1)),
                "elapsed_sec": round(time.time() - t0, 2),
                "remote_path": str(out),
                "bytes": out.stat().st_size,
                "actual_steps": actual_steps,
                "easycache_skipped": ec_skipped,
                "cache_mode": cache_mode_used,
                "endpoint": "/sdcpp/v1/img_gen",
            }}, ensure_ascii=False))
        """)

    def build_health_probe_code(self, plan: Dict[str, Any]) -> str:
        port = int(plan.get("sd_server_port") or 8088)
        return build_common_health_probe_code(f"http://127.0.0.1:{port}/v1/models")

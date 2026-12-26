"""Secondary Extensible Engine Adapter: Headless ComfyUI API (no public tunnel) + Diffusers hook."""

from __future__ import annotations

import json
import textwrap
from typing import Any, Dict

try:
    from .engine_base import GenerateRequest, ImageEngineAdapter, build_common_health_probe_code
    from .remote_drive_helper import get_drive_rest_client_code
except (ImportError, ValueError):
    from core.engine_base import GenerateRequest, ImageEngineAdapter, build_common_health_probe_code  # type: ignore
    from core.remote_drive_helper import get_drive_rest_client_code  # type: ignore


def validate_comfy_workflow_json(workflow: Any) -> Dict[str, Any]:
    """Ensure uploaded ComfyUI API workflow JSON is a non-empty node dict with safe structure."""
    if not isinstance(workflow, dict) or not workflow:
        raise ValueError("ComfyUI workflow_api.json 必须是非空节点字典")
    if len(workflow) > 500:
        raise ValueError("ComfyUI 工作流节点数超限（最大 500）")
    for node_id, node_val in workflow.items():
        if not isinstance(node_val, dict) or "class_type" not in node_val:
            raise ValueError(f"节点 {node_id!r} 缺少 class_type，请导出 ComfyUI API Format JSON")
    return workflow


class ComfyHeadlessEngine(ImageEngineAdapter):
    """Runs ComfyUI strictly on 127.0.0.1:8188 inside Colab (no tunnel) and submits API workflows."""

    engine_id = "comfyui"

    def build_deploy_script(self, plan: Dict[str, Any]) -> str:
        port = int(plan.get("comfy_port") or 8188)
        cfg_json = json.dumps(plan, ensure_ascii=False)
        return textwrap.dedent(f"""\
            import json, os, subprocess, sys, time, urllib.request
            from pathlib import Path

            CFG = json.loads({cfg_json!r})
            WORK_DIR = Path("/content/colab_image_studio")
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            STATUS_FILE = WORK_DIR / "deploy_status.json"
            COMFY_DIR = WORK_DIR / "ComfyUI"

            def write_status(stage, msg, progress=0, extra=None):
                data = {{"deploy_id": CFG.get("deploy_id", ""), "engine": "comfyui", "stage": stage, "message": msg, "progress": progress, "ts": time.time()}}
                if extra:
                    data.update(extra)
                tmp = STATUS_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, STATUS_FILE)

            try:
                write_status("downloading_engine", "正在准备无头 ComfyUI 引擎（仅监听 127.0.0.1，零公网隧道）...", 25)
                if not COMFY_DIR.is_dir():
                    subprocess.run(["git", "clone", "--depth", "1", "https://github.com/comfyanonymous/ComfyUI.git", str(COMFY_DIR)], check=True)
                subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(COMFY_DIR / "requirements.txt")], check=True)

                for pat in ("sd-server", "diffusers_server:app", "ComfyUI/main.py"):
                    subprocess.run(["pkill", "-f", pat], check=False)
                time.sleep(0.5)
                write_status("starting_server", "正在启动无头 ComfyUI API (127.0.0.1:{port})...", 80)
                log_fh = open(WORK_DIR / "comfy_server.log", "w", encoding="utf-8")
                subprocess.Popen([
                    sys.executable, str(COMFY_DIR / "main.py"),
                    "--listen", "127.0.0.1", "--port", "{port}", "--lowvram"
                ], stdout=log_fh, stderr=subprocess.STDOUT, start_new_session=True)

                ready = False
                for _ in range(60):
                    time.sleep(2.0)
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:{port}/system_stats", timeout=2.0) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        pass
                if not ready:
                    raise RuntimeError("ComfyUI Headless API 启动超时")
                write_status("ready", "无头 ComfyUI API 已就绪（可导入 workflow_api.json 执行）", 100, {{"port": {port}}})
            except Exception as exc:
                write_status("failed", f"ComfyUI 部署失败: {{exc}}", 0, {{"error": str(exc)}})
                raise
            finally:
                auth_f = WORK_DIR / ".drive_auth.json"
                if auth_f.is_file():
                    try:
                        auth_f.unlink()
                    except OSError:
                        pass
        """)

    def build_generate_code(self, req: GenerateRequest, plan: Dict[str, Any], remote_out_path: str) -> str:
        port = int(plan.get("comfy_port") or 8188)
        wf = validate_comfy_workflow_json(req.comfy_workflow)
        wf_json = json.dumps(wf, ensure_ascii=False)
        return textwrap.dedent(f"""\
            import json, shutil, time, urllib.request
            from pathlib import Path

            t0 = time.time()
            wf = json.loads({wf_json!r})
            body = json.dumps({{"prompt": wf}}).encode("utf-8")
            req = urllib.request.Request("http://127.0.0.1:{port}/prompt", data=body, headers={{"Content-Type": "application/json"}}, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                prompt_id = json.loads(resp.read().decode("utf-8"))["prompt_id"]

            out_file = None
            for _ in range(300):
                time.sleep(1.5)
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/history/{{prompt_id}}", timeout=10) as r:
                    hist = json.loads(r.read().decode("utf-8"))
                entry = hist.get(prompt_id)
                if entry and entry.get("outputs"):
                    for _nid, node_out in entry["outputs"].items():
                        imgs = node_out.get("images") or []
                        if imgs:
                            fn = imgs[0]["filename"]
                            sub = imgs[0].get("subfolder", "")
                            cand = Path("/content/colab_image_studio/ComfyUI/output") / sub / fn
                            if cand.is_file():
                                out_file = cand
                                break
                if out_file:
                    break
            if not out_file:
                raise RuntimeError("ComfyUI 执行超时或未生成图像节点输出")
            dst = Path({remote_out_path!r})
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_file, dst)
            print("IMAGE_GEN_RESULT:" + json.dumps({{
                "ok": True,
                "remote_path": str(dst),
                "bytes": dst.stat().st_size,
                "elapsed_sec": round(time.time() - t0, 2),
                "seed": {int(req.seed)},
            }}, ensure_ascii=False))
        """)

    def build_health_probe_code(self, plan: Dict[str, Any]) -> str:
        port = int(plan.get("comfy_port") or 8188)
        return build_common_health_probe_code(f"http://127.0.0.1:{port}/system_stats")


_DIFFUSERS_SERVER_SOURCE = '''import base64, io, os, time
from typing import Optional
import torch
from PIL import Image
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI()
PIPE = None
PIPE_I2I = None
PIPE_INPAINT = None
BASE_SCHED_CFG = None
CUR_SAMPLER = ""
PIPE_META = {
    "model_path": os.environ.get("CIS_MODEL_PATH", ""),
    "model_repo": os.environ.get("CIS_MODEL_REPO", ""),
    "offload_to_cpu": os.environ.get("CIS_OFFLOAD_TO_CPU", "0") == "1",
    "default_clip_skip": int(os.environ.get("CIS_CLIP_SKIP", "1") or "1"),
}

def _apply_scheduler(pipe, sampler: str, scheduler: str = ""):
    global BASE_SCHED_CFG, CUR_SAMPLER
    key = str(sampler or "euler_a").strip().lower()
    sched = str(scheduler or "").strip().lower()
    cache_key = f"{key}:{sched}"
    if BASE_SCHED_CFG is None:
        BASE_SCHED_CFG = dict(pipe.scheduler.config)
    if cache_key == CUR_SAMPLER:
        return
    from diffusers import (
        DDIMScheduler,
        DPMSolverMultistepScheduler,
        DPMSolverSinglestepScheduler,
        EulerAncestralDiscreteScheduler,
        EulerDiscreteScheduler,
        HeunDiscreteScheduler,
        LCMScheduler,
    )
    def _build_sched(cls, cfg_dict, **kwargs):
        try:
            return cls.from_config(cfg_dict, **kwargs)
        except TypeError:
            safe_kw = {k: v for k, v in kwargs.items() if k != "use_beta_sigmas"}
            return cls.from_config(cfg_dict, **safe_kw)

    cfg = dict(BASE_SCHED_CFG)
    use_beta = (sched == "beta")
    use_karras = (sched == "karras") if sched else True
    if key == "euler_a":
        pipe.scheduler = _build_sched(EulerAncestralDiscreteScheduler, cfg, use_beta_sigmas=True) if use_beta else EulerAncestralDiscreteScheduler.from_config(cfg)
    elif key == "euler":
        if use_beta:
            pipe.scheduler = _build_sched(EulerDiscreteScheduler, cfg, use_beta_sigmas=True)
        elif sched == "karras":
            pipe.scheduler = EulerDiscreteScheduler.from_config(cfg, use_karras_sigmas=True)
        else:
            pipe.scheduler = EulerDiscreteScheduler.from_config(cfg)
    elif key in ("dpm++2m", "dpm++2mv2"):
        if use_beta:
            pipe.scheduler = _build_sched(DPMSolverMultistepScheduler, cfg, use_beta_sigmas=True, use_karras_sigmas=False, algorithm_type="dpmsolver++")
        else:
            pipe.scheduler = DPMSolverMultistepScheduler.from_config(cfg, use_karras_sigmas=use_karras, algorithm_type="dpmsolver++")
    elif key in ("dpm++2s_a", "dpm2"):
        if use_beta:
            pipe.scheduler = _build_sched(DPMSolverSinglestepScheduler, cfg, use_beta_sigmas=True, use_karras_sigmas=False)
        else:
            pipe.scheduler = DPMSolverSinglestepScheduler.from_config(cfg, use_karras_sigmas=use_karras)
    elif key == "heun":
        pipe.scheduler = HeunDiscreteScheduler.from_config(cfg)
    elif key == "ddim_trailing":
        pipe.scheduler = DDIMScheduler.from_config(cfg, timestep_spacing="trailing")
    elif key == "lcm":
        pipe.scheduler = LCMScheduler.from_config(cfg)
    else:
        pipe.scheduler = EulerAncestralDiscreteScheduler.from_config(cfg)
    CUR_SAMPLER = cache_key

def load_pipe():
    global PIPE
    if PIPE is not None:
        return PIPE
    from diffusers import AutoPipelineForText2Image, StableDiffusionXLPipeline
    mp = PIPE_META["model_path"]
    mr = PIPE_META["model_repo"]
    if mp and os.path.isfile(mp):
        pipe = StableDiffusionXLPipeline.from_single_file(mp, torch_dtype=torch.float16, use_safetensors=mp.endswith(".safetensors"))
    elif mr:
        pipe = AutoPipelineForText2Image.from_pretrained(mr, torch_dtype=torch.float16, safety_checker=None)
    else:
        raise RuntimeError("No diffusers model configured")
    if hasattr(pipe, "safety_checker"):
        pipe.safety_checker = None
    if hasattr(pipe, "enable_vae_slicing"):
        pipe.enable_vae_slicing()
    # Dynamic VAE tiling: disabled below 1024px for crisp speed; enabled at >=1024px to cap T4 peak VRAM.
    if hasattr(pipe, "disable_vae_tiling"):
        pipe.disable_vae_tiling()
    if torch.cuda.is_available():
        try:
            torch.backends.cudnn.benchmark = True
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
        except Exception:
            pass
    use_offload = bool(PIPE_META["offload_to_cpu"])
    if not use_offload and torch.cuda.is_available():
        try:
            total_gib = torch.cuda.get_device_properties(0).total_memory / (1024 ** 3)
            if total_gib < 11.5:
                use_offload = True
        except Exception:
            pass
    if use_offload and hasattr(pipe, "enable_model_cpu_offload"):
        pipe.enable_model_cpu_offload()
    else:
        pipe = pipe.to("cuda")
    if hasattr(pipe, "unet") and pipe.unet is not None:
        try:
            pipe.unet.to(memory_format=torch.channels_last)
        except Exception:
            pass
    PIPE = pipe
    if os.environ.get("CIS_WARMUP_PASS", "0") == "1" and torch.cuda.is_available():
        try:
            with torch.inference_mode():
                pipe(prompt="warmup", width=256, height=256, num_inference_steps=1, guidance_scale=1.0)
        except Exception:
            pass
    return PIPE

def _get_i2i_pipe():
    global PIPE_I2I
    if PIPE_I2I is None:
        from diffusers import AutoPipelineForImage2Image
        PIPE_I2I = AutoPipelineForImage2Image.from_pipe(load_pipe())
    return PIPE_I2I

def _get_inpaint_pipe():
    global PIPE_INPAINT
    if PIPE_INPAINT is None:
        from diffusers import AutoPipelineForInpainting
        PIPE_INPAINT = AutoPipelineForInpainting.from_pipe(load_pipe())
    return PIPE_INPAINT

class GenPayload(BaseModel):
    prompt: str
    negative_prompt: str = ""
    width: int = 1024
    height: int = 1024
    steps: int = 24
    cfg_scale: float = 6.5
    sampler: str = "euler_a"
    scheduler: str = ""
    clip_skip: int = 1
    seed: int = -1
    mode: str = "txt2img"
    strength: float = 0.75
    init_image_b64: Optional[str] = None
    mask_image_b64: Optional[str] = None

def _parse_prompt_weights(text: str):
    """Parse A1111/SD-WebUI prompt emphasis syntax: (phrase:1.3), (phrase), [phrase], escaped parens."""
    import re
    s = str(text or "")
    out = []
    pos = 0
    pat = re.compile(r"\\\\([()\\[\\]])|\\(([^()]+?)(?::([0-9]+(?:\\.[0-9]+)?))?\\)|\\[([^\\[\\]]+?)\\]")
    for m in pat.finditer(s):
        if m.start() > pos:
            plain = s[pos:m.start()]
            if plain:
                out.append((plain, 1.0))
        if m.group(1) is not None:
            out.append((m.group(1), 1.0))
        elif m.group(2) is not None:
            w = float(m.group(3)) if m.group(3) else 1.1
            out.append((m.group(2), max(0.1, min(w, 2.5))))
        elif m.group(4) is not None:
            out.append((m.group(4), 1.0 / 1.1))
        pos = m.end()
    if pos < len(s):
        out.append((s[pos:], 1.0))
    return out or [("", 1.0)]

def _tokenize_weighted(tokenizer, text: str):
    segs = _parse_prompt_weights(text)
    ids = []
    weights = []
    for seg_txt, w in segs:
        if not seg_txt:
            continue
        toks = tokenizer(seg_txt, add_special_tokens=False).input_ids
        ids.extend(toks)
        weights.extend([w] * len(toks))
    return ids, weights

def _encode_sdxl_long_prompt(pipe, prompt: str, neg_prompt: str, clip_skip: Optional[int]):
    """Chunked 75-token SDXL encoder breaking the 77-token CLIP truncation limit with (word:weight) support."""
    if not (hasattr(pipe, "tokenizer") and hasattr(pipe, "tokenizer_2") and hasattr(pipe, "text_encoder") and hasattr(pipe, "text_encoder_2")):
        return None
    has_weights = any(ch in (prompt or "") or ch in (neg_prompt or "") for ch in ("(", ")", "[", "]"))
    p_ids1, p_w1 = _tokenize_weighted(pipe.tokenizer, prompt or "")
    n_ids1, n_w1 = _tokenize_weighted(pipe.tokenizer, neg_prompt or "")
    p_ids2, p_w2 = _tokenize_weighted(pipe.tokenizer_2, prompt or "")
    n_ids2, n_w2 = _tokenize_weighted(pipe.tokenizer_2, neg_prompt or "")
    if not has_weights and max(len(p_ids1), len(n_ids1), len(p_ids2), len(n_ids2)) <= 75:
        return None

    max_len = max(len(p_ids1), len(n_ids1), len(p_ids2), len(n_ids2), 1)
    num_chunks = (max_len + 74) // 75
    cskip = int(clip_skip) if clip_skip and int(clip_skip) >= 2 else 1
    layer_idx = -(cskip + 1)

    def _run_enc(tokenizer, encoder, ids, ws, is_te2: bool):
        device = getattr(encoder, "device", torch.device("cuda" if torch.cuda.is_available() else "cpu"))
        bos = tokenizer.bos_token_id
        eos = tokenizer.eos_token_id
        pad_id = 0 if is_te2 else (tokenizer.pad_token_id if tokenizer.pad_token_id is not None else eos)
        chunk_embs = []
        pooled_first = None
        for ci in range(num_chunks):
            sl_ids = ids[ci * 75 : (ci + 1) * 75]
            sl_ws = ws[ci * 75 : (ci + 1) * 75]
            pad_n = 75 - len(sl_ids)
            full_ids = [bos] + sl_ids + [eos] + ([pad_id] * pad_n)
            full_ws = [1.0] + sl_ws + [1.0] + ([1.0] * pad_n)
            inp = torch.tensor([full_ids], dtype=torch.long, device=device)
            with torch.no_grad():
                out = encoder(inp, output_hidden_states=True)
            hid = out.hidden_states[layer_idx]
            if is_te2 and pooled_first is None:
                pooled_first = out[0]
            if any(abs(x - 1.0) > 1e-4 for x in full_ws):
                w_t = torch.tensor(full_ws, dtype=hid.dtype, device=hid.device).view(1, -1, 1)
                orig_mean = hid.mean(dim=(-2, -1), keepdim=True)
                scaled = hid * w_t
                new_mean = scaled.mean(dim=(-2, -1), keepdim=True)
                hid = scaled * (orig_mean / (new_mean + 1e-6))
            chunk_embs.append(hid)
        return torch.cat(chunk_embs, dim=1), pooled_first

    p_e1, _ = _run_enc(pipe.tokenizer, pipe.text_encoder, p_ids1, p_w1, False)
    n_e1, _ = _run_enc(pipe.tokenizer, pipe.text_encoder, n_ids1, n_w1, False)
    p_e2, p_pool = _run_enc(pipe.tokenizer_2, pipe.text_encoder_2, p_ids2, p_w2, True)
    n_e2, n_pool = _run_enc(pipe.tokenizer_2, pipe.text_encoder_2, n_ids2, n_w2, True)
    return {
        "prompt_embeds": torch.cat([p_e1, p_e2], dim=-1),
        "negative_prompt_embeds": torch.cat([n_e1, n_e2], dim=-1),
        "pooled_prompt_embeds": p_pool,
        "negative_pooled_prompt_embeds": n_pool,
    }

@app.get("/health")
def health():
    return {"ok": True, "ready": PIPE is not None}

@app.post("/generate")
def generate(req: GenPayload):
    if req.mode == "edit":
        raise HTTPException(status_code=400, detail="PyTorch Diffusers 免编译模式暂不支持自然语言指令改图，请切回 sd-cpp + Qwen-Image-2.1 Turbo / NoctQ V4 场景")
    seed = req.seed if req.seed >= 0 else int(time.time() * 1000) % 2147483647
    gen = torch.Generator(device="cuda").manual_seed(seed)
    cskip = req.clip_skip if req.clip_skip and req.clip_skip >= 2 else (PIPE_META["default_clip_skip"] if PIPE_META["default_clip_skip"] >= 2 else None)
    if req.mode == "inpaint" and req.init_image_b64 and req.mask_image_b64:
        p = _get_inpaint_pipe()
    elif req.mode == "img2img" and req.init_image_b64:
        p = _get_i2i_pipe()
    else:
        p = load_pipe()
    _apply_scheduler(p, req.sampler, req.scheduler)

    embeds_kw = None
    try:
        embeds_kw = _encode_sdxl_long_prompt(p, req.prompt, req.negative_prompt or "", cskip)
    except Exception:
        embeds_kw = None

    prompt_kw = embeds_kw if embeds_kw is not None else {
        "prompt": req.prompt,
        "negative_prompt": req.negative_prompt or None,
        **({"clip_skip": cskip} if cskip else {}),
    }

    if max(int(req.width), int(req.height)) >= 1024 and hasattr(p, "enable_vae_tiling"):
        p.enable_vae_tiling()
    elif hasattr(p, "disable_vae_tiling"):
        p.disable_vae_tiling()

    with torch.inference_mode():
        if req.mode == "inpaint" and req.init_image_b64 and req.mask_image_b64:
            init_img = Image.open(io.BytesIO(base64.b64decode(req.init_image_b64))).convert("RGB").resize((req.width, req.height))
            mask_img = Image.open(io.BytesIO(base64.b64decode(req.mask_image_b64))).convert("L").resize((req.width, req.height))
            res = p(
                image=init_img,
                mask_image=mask_img,
                width=req.width,
                height=req.height,
                strength=req.strength,
                num_inference_steps=req.steps,
                guidance_scale=req.cfg_scale,
                generator=gen,
                **prompt_kw,
            )
        elif req.mode == "img2img" and req.init_image_b64:
            init_img = Image.open(io.BytesIO(base64.b64decode(req.init_image_b64))).convert("RGB").resize((req.width, req.height))
            res = p(
                image=init_img,
                strength=req.strength,
                num_inference_steps=req.steps,
                guidance_scale=req.cfg_scale,
                generator=gen,
                **prompt_kw,
            )
        else:
            res = p(
                width=req.width,
                height=req.height,
                num_inference_steps=req.steps,
                guidance_scale=req.cfg_scale,
                generator=gen,
                **prompt_kw,
            )
    img = res.images[0]
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=1)
    return {"b64_png": base64.b64encode(buf.getvalue()).decode("ascii"), "seed": seed}

load_pipe()
'''


class DiffusersZeroBuildEngine(ImageEngineAdapter):
    """Zero-compile Python diffusers engine reusing Colab's preinstalled PyTorch + CUDA."""

    engine_id = "diffusers"

    def build_deploy_script(self, plan: Dict[str, Any]) -> str:
        port = int(plan.get("diffusers_port") or 8090)
        cfg_json = json.dumps(plan, ensure_ascii=False)
        body = textwrap.dedent(f"""\
            import contextlib, importlib.util, json, os, shutil, subprocess, sys, time, urllib.parse, urllib.request
            from pathlib import Path

            CFG = json.loads({cfg_json!r})
            WORK_DIR = Path("/content/colab_image_studio")
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            STATUS_FILE = WORK_DIR / "deploy_status.json"
            MODEL_DIR = WORK_DIR / "models"
            MODEL_DIR.mkdir(exist_ok=True)
            SERVER_SCRIPT = WORK_DIR / "diffusers_server.py"
            LOG_FILE = WORK_DIR / "diffusers_server.log"
            DRIVE_AUTH_FILE = WORK_DIR / ".drive_auth.json"

            def write_status(stage, msg, progress=0, extra=None):
                data = {{
                    "deploy_id": CFG.get("deploy_id", ""),
                    "engine": "diffusers",
                    "stage": stage,
                    "message": msg,
                    "progress": progress,
                    "ts": time.time(),
                }}
                if extra:
                    data.update(extra)
                tmp = STATUS_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                os.replace(tmp, STATUS_FILE)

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

            try:
                req_mods = ("diffusers", "transformers", "accelerate", "safetensors", "PIL", "fastapi", "uvicorn", "huggingface_hub")
                missing = [m for m in req_mods if importlib.util.find_spec(m) is None]
                if missing:
                    write_status("downloading_engine", f"免编译模式：正在安装缺失依赖 ({{', '.join(missing)}}，约 20~40 秒)...", 20)
                    subprocess.run(
                        [sys.executable, "-m", "pip", "install", "-q", "diffusers>=0.31.0", "transformers", "accelerate", "safetensors", "pillow", "fastapi", "uvicorn", "huggingface_hub"],
                        check=True,
                    )
                else:
                    write_status("downloading_engine", "命中已装依赖，跳过 pip install（秒速准备）...", 25)

                drive_cli = init_drive_client()
                pending_uploads = []
                spec = CFG.get("model_spec") or {{}}
                hf_token = str(CFG.get("hf_token") or "").strip()
                civitai_key = str(CFG.get("civitai_api_key") or "").strip()
                if hf_token:
                    os.environ["HF_TOKEN"] = hf_token

                model_path = ""
                model_repo = ""
                if spec.get("mode") == "checkpoint":
                    write_status("downloading_model", "正在校验/拉取单文件 Checkpoint 权重（命中 Drive 缓存免重下）...", 45)
                    url = str(spec.get("checkpoint_url") or "").strip()
                    repo = str(spec.get("checkpoint_repo") or "").strip()
                    fname = str(spec.get("checkpoint_file") or "").strip()
                    if url:
                        out_name = url.split("?")[0].rstrip("/").split("/")[-1] or "model.safetensors"
                        if not out_name.endswith((".safetensors", ".ckpt")):
                            out_name += ".safetensors"
                        dst = MODEL_DIR / out_name
                        if not dst.is_file() or dst.stat().st_size < 1024 * 1024:
                            got_from_drive = False
                            if drive_cli:
                                with contextlib.suppress(Exception):
                                    got_from_drive = bool(drive_cli.download_file("models", out_name, dst))
                            if not got_from_drive:
                                dl_url = url
                                if "civitai.com" in dl_url and civitai_key and "token=" not in dl_url:
                                    dl_url += ("&" if "?" in dl_url else "?") + "token=" + urllib.parse.quote(civitai_key)
                                req = urllib.request.Request(dl_url, headers={{"User-Agent": "ColabImageStudio/1.0"}})
                                tmp = dst.with_suffix(".part")
                                with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as fh:
                                    shutil.copyfileobj(resp, fh, 1024 * 1024)
                                os.replace(tmp, dst)
                                if drive_cli and dst.stat().st_size <= DRIVE_MAX_UPLOAD_BYTES:
                                    pending_uploads.append({{"folder_key": "models", "filename": out_name, "src_path": str(dst)}})
                        model_path = str(dst)
                    elif repo and fname:
                        safe_name = fname.replace("/", "_")
                        dst = MODEL_DIR / safe_name
                        if not dst.is_file() or dst.stat().st_size < 1024 * 1024:
                            got_from_drive = False
                            if drive_cli:
                                with contextlib.suppress(Exception):
                                    got_from_drive = bool(drive_cli.download_file("models", safe_name, dst))
                            if not got_from_drive:
                                if importlib.util.find_spec("hf_transfer") is not None:
                                    os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "1")
                                from huggingface_hub import hf_hub_download
                                hf_cache = MODEL_DIR / "_hf_cache_df"
                                local_f = hf_hub_download(repo_id=repo, filename=fname, local_dir=str(hf_cache), token=hf_token or None)
                                shutil.move(str(local_f), str(dst))
                                shutil.rmtree(hf_cache, ignore_errors=True)
                                if drive_cli and dst.stat().st_size <= DRIVE_MAX_UPLOAD_BYTES:
                                    pending_uploads.append({{"folder_key": "models", "filename": safe_name, "src_path": str(dst)}})
                        model_path = str(dst)
                else:
                    model_repo = str(spec.get("diffusers_repo") or spec.get("diffusion_repo") or "").strip()
                    if not model_repo:
                        raise RuntimeError("当前场景使用 GGUF 专用权重，建议切换「极速预编译」或「最新源码编译」以获得最佳 T4 显存体验")

                if pending_uploads and drive_cli and DRIVE_AUTH_FILE.is_file():
                    with contextlib.suppress(Exception):
                        spawn_async_drive_uploader(WORK_DIR, pending_uploads, DRIVE_AUTH_FILE, DRIVE_MAX_UPLOAD_BYTES)

                write_status("starting_server", "正在生成本地无头 Diffusers 推理服务（127.0.0.1:{port}，零公网隧道）...", 72)
                SERVER_SCRIPT.write_text({_DIFFUSERS_SERVER_SOURCE!r}, encoding="utf-8")
                for pat in ("sd-server", "diffusers_server:app", "ComfyUI/main.py"):
                    subprocess.run(["pkill", "-f", pat], check=False)
                time.sleep(0.5)
                env = os.environ.copy()
                env["CIS_MODEL_PATH"] = model_path
                env["CIS_MODEL_REPO"] = model_repo
                env["CIS_OFFLOAD_TO_CPU"] = "1" if CFG.get("offload_to_cpu") else "0"
                env["CIS_CLIP_SKIP"] = str(int(CFG.get("clip_skip") or 1))
                env["CIS_WARMUP_PASS"] = "1"
                log_fh = open(LOG_FILE, "w", encoding="utf-8")
                subprocess.Popen(
                    [sys.executable, "-m", "uvicorn", "diffusers_server:app", "--host", "127.0.0.1", "--port", "{port}"],
                    cwd=str(WORK_DIR),
                    env=env,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
                ready = False
                for _ in range(90):
                    time.sleep(2.0)
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:{port}/health", timeout=3.0) as r:
                            if r.status == 200:
                                ready = True
                                break
                    except Exception:
                        pass
                if not ready:
                    tail = LOG_FILE.read_text(encoding="utf-8", errors="replace")[-1200:] if LOG_FILE.is_file() else ""
                    raise RuntimeError(f"Diffusers 本地服务启动超时:\\n{{tail}}")
                write_status("ready", "PyTorch Diffusers 免编译推理引擎已就绪（零隧道直连）", 100, {{"port": {port}}})
            except Exception as exc:
                write_status("failed", f"Diffusers 部署失败: {{exc}}", 0, {{"error": str(exc)}})
                raise
            finally:
                with contextlib.suppress(OSError):
                    if DRIVE_AUTH_FILE.is_file():
                        DRIVE_AUTH_FILE.unlink()
        """)
        return get_drive_rest_client_code() + "\n" + body

    def build_generate_code(self, req: GenerateRequest, plan: Dict[str, Any], remote_out_path: str) -> str:
        port = int(plan.get("diffusers_port") or 8090)
        req_clip_skip = getattr(req, "clip_skip", None)
        if req_clip_skip is None:
            req_clip_skip = plan.get("clip_skip")
        if req_clip_skip is None and isinstance(plan.get("scenario"), dict):
            req_clip_skip = plan["scenario"].get("clip_skip")
        body_json = json.dumps({
            "prompt": req.prompt,
            "negative_prompt": req.negative_prompt,
            "width": int(req.width),
            "height": int(req.height),
            "steps": int(req.steps),
            "cfg_scale": float(req.cfg_scale),
            "sampler": str(req.sampler or "euler_a"),
            "scheduler": str(getattr(req, "scheduler", "") or plan.get("scheduler") or ""),
            "clip_skip": int(req_clip_skip or 1),
            "seed": int(req.seed),
            "mode": str(req.mode or "txt2img"),
            "strength": float(req.strength),
            "init_image_b64": req.init_image_b64,
            "mask_image_b64": req.mask_image_b64,
        }, ensure_ascii=False)
        return textwrap.dedent(f"""\
            import base64, json, time, urllib.request
            from pathlib import Path

            t0 = time.time()
            req = urllib.request.Request(
                "http://127.0.0.1:{port}/generate",
                data={body_json!r}.encode("utf-8"),
                headers={{"Content-Type": "application/json"}},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=600) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw = base64.b64decode(data["b64_png"])
            dst = Path({remote_out_path!r})
            dst.parent.mkdir(parents=True, exist_ok=True)
            now_ts = time.time()
            for old_p in dst.parent.glob("out_*.png"):
                try:
                    if old_p != dst and (now_ts - old_p.stat().st_mtime) > 180:
                        old_p.unlink()
                except OSError:
                    pass
            dst.write_bytes(raw)
            print("IMAGE_GEN_RESULT:" + json.dumps({{
                "ok": True,
                "remote_path": str(dst),
                "bytes": len(raw),
                "elapsed_sec": round(time.time() - t0, 2),
                "seed": int(data.get("seed", {int(req.seed)})),
            }}, ensure_ascii=False))
        """)

    def build_health_probe_code(self, plan: Dict[str, Any]) -> str:
        port = int(plan.get("diffusers_port") or 8090)
        return build_common_health_probe_code(f"http://127.0.0.1:{port}/health")


def get_engine_adapter(engine_id: str) -> ImageEngineAdapter:
    key = str(engine_id or "sd-cpp").strip().lower()
    if key == "comfyui":
        return ComfyHeadlessEngine()
    if key == "diffusers":
        return DiffusersZeroBuildEngine()
    from .engine_sdcpp import StableDiffusionCppEngine
    return StableDiffusionCppEngine()

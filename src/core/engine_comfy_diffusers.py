"""Secondary Extensible Engine Adapter: Headless ComfyUI API (no public tunnel) + Diffusers hook."""

from __future__ import annotations

import json
import textwrap
from typing import Any, Dict

try:
    from .engine_base import GenerateRequest, ImageEngineAdapter, build_common_health_probe_code
except (ImportError, ValueError):
    from core.engine_base import GenerateRequest, ImageEngineAdapter, build_common_health_probe_code  # type: ignore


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
PIPE_META = {"model_path": os.environ.get("CIS_MODEL_PATH", ""), "model_repo": os.environ.get("CIS_MODEL_REPO", "")}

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
    if hasattr(pipe, "enable_model_cpu_offload"):
        pipe.enable_model_cpu_offload()
    else:
        pipe = pipe.to("cuda")
    PIPE = pipe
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
    seed: int = -1
    mode: str = "txt2img"
    strength: float = 0.75
    init_image_b64: Optional[str] = None
    mask_image_b64: Optional[str] = None

@app.get("/health")
def health():
    return {"ok": True, "ready": PIPE is not None}

@app.post("/generate")
def generate(req: GenPayload):
    if req.mode == "edit":
        raise HTTPException(status_code=400, detail="PyTorch Diffusers 免编译模式暂不支持自然语言指令改图，请切回 sd-cpp + Qwen-Image-Edit 场景")
    seed = req.seed if req.seed >= 0 else int(time.time() * 1000) % 2147483647
    gen = torch.Generator(device="cuda").manual_seed(seed)
    if req.mode == "inpaint" and req.init_image_b64 and req.mask_image_b64:
        init_img = Image.open(io.BytesIO(base64.b64decode(req.init_image_b64))).convert("RGB").resize((req.width, req.height))
        mask_img = Image.open(io.BytesIO(base64.b64decode(req.mask_image_b64))).convert("L").resize((req.width, req.height))
        res = _get_inpaint_pipe()(
            prompt=req.prompt,
            negative_prompt=req.negative_prompt or None,
            image=init_img,
            mask_image=mask_img,
            width=req.width,
            height=req.height,
            strength=req.strength,
            num_inference_steps=req.steps,
            guidance_scale=req.cfg_scale,
            generator=gen,
        )
    elif req.mode == "img2img" and req.init_image_b64:
        init_img = Image.open(io.BytesIO(base64.b64decode(req.init_image_b64))).convert("RGB").resize((req.width, req.height))
        res = _get_i2i_pipe()(
            prompt=req.prompt,
            negative_prompt=req.negative_prompt or None,
            image=init_img,
            strength=req.strength,
            num_inference_steps=req.steps,
            guidance_scale=req.cfg_scale,
            generator=gen,
        )
    else:
        res = load_pipe()(
            prompt=req.prompt,
            negative_prompt=req.negative_prompt or None,
            width=req.width,
            height=req.height,
            num_inference_steps=req.steps,
            guidance_scale=req.cfg_scale,
            generator=gen,
        )
    img = res.images[0]
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return {"b64_png": base64.b64encode(buf.getvalue()).decode("ascii"), "seed": seed}

load_pipe()
'''


class DiffusersZeroBuildEngine(ImageEngineAdapter):
    """Zero-compile Python diffusers engine reusing Colab's preinstalled PyTorch + CUDA."""

    engine_id = "diffusers"

    def build_deploy_script(self, plan: Dict[str, Any]) -> str:
        port = int(plan.get("diffusers_port") or 8090)
        cfg_json = json.dumps(plan, ensure_ascii=False)
        return textwrap.dedent(f"""\
            import contextlib, json, os, shutil, subprocess, sys, time, urllib.parse, urllib.request
            from pathlib import Path

            CFG = json.loads({cfg_json!r})
            WORK_DIR = Path("/content/colab_image_studio")
            WORK_DIR.mkdir(parents=True, exist_ok=True)
            STATUS_FILE = WORK_DIR / "deploy_status.json"
            MODEL_DIR = WORK_DIR / "models"
            MODEL_DIR.mkdir(exist_ok=True)
            SERVER_SCRIPT = WORK_DIR / "diffusers_server.py"
            LOG_FILE = WORK_DIR / "diffusers_server.log"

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

            try:
                write_status("downloading_engine", "免编译模式：正在安装轻量 diffusers / accelerate 依赖（复用 Colab 原生 PyTorch+CUDA，约 20~40 秒）...", 20)
                subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-q", "diffusers>=0.31.0", "transformers", "accelerate", "safetensors", "pillow", "fastapi", "uvicorn", "huggingface_hub"],
                    check=True,
                )

                spec = CFG.get("model_spec") or {{}}
                hf_token = str(CFG.get("hf_token") or "").strip()
                civitai_key = str(CFG.get("civitai_api_key") or "").strip()
                if hf_token:
                    os.environ["HF_TOKEN"] = hf_token

                model_path = ""
                model_repo = ""
                if spec.get("mode") == "checkpoint":
                    write_status("downloading_model", "正在下载单文件 Checkpoint 权重（免编译直接加载）...", 45)
                    url = str(spec.get("checkpoint_url") or "").strip()
                    repo = str(spec.get("checkpoint_repo") or "").strip()
                    fname = str(spec.get("checkpoint_file") or "").strip()
                    if url:
                        out_name = url.split("?")[0].rstrip("/").split("/")[-1] or "model.safetensors"
                        if not out_name.endswith((".safetensors", ".ckpt")):
                            out_name += ".safetensors"
                        dst = MODEL_DIR / out_name
                        if not dst.is_file() or dst.stat().st_size < 1024 * 1024:
                            dl_url = url
                            if "civitai.com" in dl_url and civitai_key and "token=" not in dl_url:
                                dl_url += ("&" if "?" in dl_url else "?") + "token=" + urllib.parse.quote(civitai_key)
                            req = urllib.request.Request(dl_url, headers={{"User-Agent": "ColabImageStudio/1.0"}})
                            tmp = dst.with_suffix(".part")
                            with urllib.request.urlopen(req, timeout=600) as resp, open(tmp, "wb") as fh:
                                shutil.copyfileobj(resp, fh, 1024 * 1024)
                            os.replace(tmp, dst)
                        model_path = str(dst)
                    elif repo and fname:
                        from huggingface_hub import hf_hub_download
                        model_path = str(hf_hub_download(repo_id=repo, filename=fname, local_dir=str(MODEL_DIR), token=hf_token or None))
                else:
                    model_repo = str(spec.get("diffusers_repo") or spec.get("diffusion_repo") or "").strip()
                    if not model_repo:
                        raise RuntimeError("当前场景使用 GGUF 专用权重，建议切换「极速预编译」或「最新源码编译」以获得最佳 T4 显存体验")

                write_status("starting_server", "正在生成本地无头 Diffusers 推理服务（127.0.0.1:{port}，零公网隧道）...", 72)
                SERVER_SCRIPT.write_text({_DIFFUSERS_SERVER_SOURCE!r}, encoding="utf-8")
                for pat in ("sd-server", "diffusers_server:app", "ComfyUI/main.py"):
                    subprocess.run(["pkill", "-f", pat], check=False)
                time.sleep(0.5)
                env = os.environ.copy()
                env["CIS_MODEL_PATH"] = model_path
                env["CIS_MODEL_REPO"] = model_repo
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
                auth_f = WORK_DIR / ".drive_auth.json"
                if auth_f.is_file():
                    try:
                        auth_f.unlink()
                    except OSError:
                        pass
        """)

    def build_generate_code(self, req: GenerateRequest, plan: Dict[str, Any], remote_out_path: str) -> str:
        port = int(plan.get("diffusers_port") or 8090)
        body_json = json.dumps({
            "prompt": req.prompt,
            "negative_prompt": req.negative_prompt,
            "width": int(req.width),
            "height": int(req.height),
            "steps": int(req.steps),
            "cfg_scale": float(req.cfg_scale),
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

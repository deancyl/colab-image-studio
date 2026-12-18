"""Secondary Extensible Engine Adapter: Headless ComfyUI API (no public tunnel) + Diffusers hook."""

from __future__ import annotations

import json
import textwrap
from typing import Any, Dict

try:
    from .engine_base import GenerateRequest, ImageEngineAdapter
except (ImportError, ValueError):
    from core.engine_base import GenerateRequest, ImageEngineAdapter  # type: ignore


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

                subprocess.run(["pkill", "-f", "ComfyUI/main.py"], check=False)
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
        return textwrap.dedent(f"""\
            import json, urllib.request
            from pathlib import Path

            status_path = Path("/content/colab_image_studio/deploy_status.json")
            status = json.loads(status_path.read_text(encoding="utf-8")) if status_path.is_file() else {{"stage": "unknown"}}
            ok = False
            try:
                with urllib.request.urlopen("http://127.0.0.1:{port}/system_stats", timeout=2.0) as r:
                    ok = (r.status == 200)
            except Exception:
                ok = False
            print("TELEMETRY_JSON:" + json.dumps({{"status": status, "server_ok": ok, "gpu": {{}}, "ram": {{}}, "disk": {{}}}}, ensure_ascii=False))
        """)


def get_engine_adapter(engine_id: str) -> ImageEngineAdapter:
    key = str(engine_id or "sd-cpp").strip().lower()
    if key == "comfyui":
        return ComfyHeadlessEngine()
    from .engine_sdcpp import StableDiffusionCppEngine
    return StableDiffusionCppEngine()

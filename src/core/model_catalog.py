"""Model catalog, hardware VRAM budget calculation (true binary GiB), and scenario presets."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# Hardware VRAM budgets in true binary GiB (nvidia-smi MiB / 1024), subtracting ~0.75 GiB CUDA driver overhead.
GPU_VRAM_SPECS: Dict[str, Dict[str, float]] = {
    "T4": {"raw_mib": 15360.0, "total_gib": 15.00, "overhead_gib": 0.75, "usable_gib": 14.25},
    "L4": {"raw_mib": 23034.0, "total_gib": 22.49, "overhead_gib": 0.85, "usable_gib": 21.64},
    "G4": {"raw_mib": 24576.0, "total_gib": 24.00, "overhead_gib": 0.85, "usable_gib": 23.15},
    "A100": {"raw_mib": 40960.0, "total_gib": 40.00, "overhead_gib": 1.00, "usable_gib": 39.00},
    "H100": {"raw_mib": 81920.0, "total_gib": 80.00, "overhead_gib": 1.20, "usable_gib": 78.80},
}

SINGLE_SHAPE_GPUS = frozenset({"L4", "G4", "H100"})
FREE_ALLOWED_GPUS = ("T4",)
PRO_ALLOWED_GPUS = ("L4", "T4", "G4", "A100", "H100")

_SAFE_URL_RE = re.compile(r"^https://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+$")
_HF_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def mib_to_gib(mib: float) -> float:
    """Convert MiB to true binary GiB (divide by 1024, never 1000)."""
    return round(float(mib) / 1024.0, 2)


def get_gpu_budget(gpu: str) -> Dict[str, float]:
    key = str(gpu or "T4").strip().upper()
    return dict(GPU_VRAM_SPECS.get(key, GPU_VRAM_SPECS["T4"]))


SCENARIO_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "moss-image-sft-turbo",
        "title": "极速中文通用 · MOSS-Image Turbo（免 Key）",
        "subtitle": "MOSS-Image-SFT-Turbo 5B (Q4_K_M · 3.35 GiB · 8步 · 免 Key 直连)",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": True,
        "uncensored": True,
        "badges": ["8步极速", "原生中文长句", "免 Key 直连", "全显存高速"],
        "estimated_vram_gib": 9.5,
        "t4_eta_text": "实测 ~21–23s / 张 (768×1024 · 真8步 · 常驻显存 8.0 GiB)",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_flow_shift": 5.0,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "lock_steps_hint": "官方最优 8 步，盲目加步不仅慢 2.5× 还易导致海报文字错乱",
        "recommended_max_steps": 12,
        "best_for": "动物/风光/美食/极简中文海报/多约束长句",
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "molbal/MOSS-Image-GGUF",
            "diffusion_file": "moss_image_sft_turbo-Q4_K_M.gguf",
            "vae_repo": "Comfy-Org/MOSS-Image",
            "vae_file": "vae/flux2-vae.safetensors",
            "llm_repo": "unsloth/Qwen3.5-9B-GGUF",
            "llm_file": "Qwen3.5-9B-IQ4_XS.gguf",
            "tokenizer_repo": "OpenMOSS-Team/MOSS-Image-Base",
            "tokenizer_file": "tokenizer/tokenizer.json",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "qwen-image-21-turbo-uncensored",
        "title": "极速无审查全能 · Qwen-Image-2.1 Turbo（免 Key）",
        "subtitle": "Qwen-Image-2.1 Turbo (AD-Q4_K) + 无审查 Qwen3-VL-8B (10.55 GiB · 免 Key)",
        "family": "qwen-image-2.1",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": True,
        "uncensored": True,
        "badges": ["Qwen 2.1 新架构", "无审查 NSFW", "文生图+改图", "免 Key 直连"],
        "estimated_vram_gib": 11.2,
        "t4_eta_text": "实测 ~32s 文生图 / ~49s 改图 (真8步 · 常驻 9.66 GiB)",
        "best_for": "中文/英文写实与动漫、文字招牌、多图参考改图（T4 全显存稳跑）",
        "lock_steps_hint": "Turbo 推荐 8 步 / CFG 1.0（负向词在 CFG 1.0 下自动忽略）",
        "recommended_max_steps": 12,
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_flow_shift": 0.0,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "AtomicChat/Qwen-Image-2.1-Turbo-GGUF",
            "diffusion_file": "Qwen-Image-2.1-Turbo-AD-Q4_K.gguf",
            "vae_repo": "Comfy-Org/Qwen-Image-2.1",
            "vae_file": "vae/qwen_image_2.1_vae_bf16.safetensors",
            "llm_repo": "AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF",
            "llm_file": "Qwen-Image-2.1-Turbo-Uncensored-AD-Q4_K.gguf",
            "llm_vision_repo": "AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF",
            "llm_vision_file": "mmproj-Qwen-Image-2.1-Turbo-Uncensored-F16.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": True},
    },
    {
        "id": "noctq-v4-qwen-image-21",
        "title": "写实成人 / 招牌 / 改图 · NoctQ V4 (Qwen 2.1)",
        "subtitle": "NoctQ V4 INT8 ConvRot (6.76 GiB · 免 LoRA 直融 · T4 需 CPU 卸载)",
        "family": "qwen-image-2.1",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": False,
        "uncensored": True,
        "badges": ["免 LoRA 写实成人", "招牌文字清晰", "支持改图", "T4 需卸载"],
        "estimated_vram_gib": 16.1,
        "t4_eta_text": "实测 ~174s 文生图 / ~185s 改图 (25步 · CFG 3.0 · 需 CPU 卸载)",
        "best_for": "成人写实摄影、双人场景、招牌文字与改图（仅限非商业用途）",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 25,
        "default_cfg": 3.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_flow_shift": 0.0,
        "offload_to_cpu": True,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "Noctaluna/Noct-Q-Uncensored-Qwen-Image-2.1",
            "diffusion_file": "NoctQ_V4_int8_convrot.safetensors",
            "vae_repo": "Comfy-Org/Qwen-Image-2.1",
            "vae_file": "vae/qwen_image_2.1_vae_bf16.safetensors",
            "llm_repo": "Comfy-Org/Qwen-Image-2.1",
            "llm_file": "text_encoders/qwen3vl_8b_int8_convrot.safetensors",
        },
        "default_negative": "低画质，模糊，塑料皮肤，肢体畸形，多余手指，水印，乱码文字",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": True},
    },
    {
        "id": "pornmaster-moss-turbo-v3",
        "title": "极速中文 NSFW · PornMaster Moss Turbo V3",
        "subtitle": "PornMaster MIX Turbo V3 (8步 · CFG 1.0 · 专修解剖 · 需免费 Civitai Key)",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": True,
        "recommended": True,
        "uncensored": True,
        "badges": ["8步极速", "专修 NSFW 解剖", "原生中文长句", "需 Civitai Key"],
        "estimated_vram_gib": 10.6,
        "t4_eta_text": "预计 ~25–35s / 张 (768×1024 · 8步 CFG 1.0)",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_flow_shift": 5.0,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_url": "https://civitai.com/api/download/models/3515737?fileId=3432588",
            "diffusion_filename": "PornMaster_Moss_MIX_Turbo_V3_int8_convrot.safetensors",
            "vae_repo": "Comfy-Org/MOSS-Image",
            "vae_file": "vae/flux2-vae.safetensors",
            "llm_repo": "unsloth/Qwen3.5-9B-GGUF",
            "llm_file": "Qwen3.5-9B-IQ4_XS.gguf",
            "tokenizer_repo": "OpenMOSS-Team/MOSS-Image-Base",
            "tokenizer_file": "tokenizer/tokenizer.json",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "moss-image-sft",
        "title": "中文长句全能 / 高自由度无审查",
        "subtitle": "MOSS-Image SFT 5B + Qwen3.5-9B (8.24 GiB · 免 Key 稳跑)",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": True,
        "uncensored": True,
        "badges": ["原生中文长句", "无审查 NSFW", "写实+动漫通吃", "免编译免 Key"],
        "estimated_vram_gib": 9.8,
        "t4_eta_text": "实测 896×1152 ~148s · 默认 768×1024+缓存 预计 ~55–85s",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 20,
        "default_cfg": 3.0,
        "default_sampler": "euler",
        "default_scheduler": "discrete",
        "default_flow_shift": 5.0,
        "cache_mode": "easycache",
        "cache_option": "threshold=0.2",
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "leejet/MOSS-Image-SFT-GGUF",
            "diffusion_file": "MOSS-Image-SFT-Q4_K.gguf",
            "vae_repo": "Comfy-Org/MOSS-Image",
            "vae_file": "vae/flux2-vae.safetensors",
            "llm_repo": "unsloth/Qwen3.5-9B-GGUF",
            "llm_file": "Qwen3.5-9B-IQ4_XS.gguf",
            "tokenizer_repo": "OpenMOSS-Team/MOSS-Image-Base",
            "tokenizer_file": "tokenizer/tokenizer.json",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "moss-image-edit",
        "title": "MOSS 全能文生图 + 中文一句话改图",
        "subtitle": "MOSS-Image SFT + Qwen3.5 视觉投影 + HQ 改图 LoRA (9.56 GiB)",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": True,
        "badges": ["中文一句话改图", "原生中文长句", "无审查 NSFW", "内存压线"],
        "estimated_vram_gib": 11.2,
        "t4_eta_text": "默认 768×1024+缓存 预计 ~65–95s · 无缓存 896×1152 ~155s",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 20,
        "default_cfg": 3.0,
        "default_sampler": "euler",
        "default_scheduler": "discrete",
        "default_flow_shift": 5.0,
        "cache_mode": "",
        "cache_option": "",
        "offload_to_cpu": True,
        "diffusion_fa": True,
        "best_for": "中文一句话改图/局部重绘（已默认禁用 EasyCache 防噪点）",
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "leejet/MOSS-Image-SFT-GGUF",
            "diffusion_file": "MOSS-Image-SFT-Q4_K.gguf",
            "vae_repo": "Comfy-Org/MOSS-Image",
            "vae_file": "vae/flux2-vae.safetensors",
            "llm_repo": "unsloth/Qwen3.5-9B-GGUF",
            "llm_file": "Qwen3.5-9B-IQ4_XS.gguf",
            "tokenizer_repo": "OpenMOSS-Team/MOSS-Image-Base",
            "tokenizer_file": "tokenizer/tokenizer.json",
            "llm_vision_repo": "unsloth/Qwen3.5-9B-GGUF",
            "llm_vision_file": "mmproj-BF16.gguf",
            "edit_lora_repo": "akhaliq/MOSS-Image-Edit-HQ",
            "edit_lora_file": "armV5-moss-edit-lora.safetensors",
            "edit_lora_name": "armV5-moss-edit-lora",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": True},
    },
    {
        "id": "z-image-turbo",
        "title": "极速通用 + 中英海报",
        "subtitle": "Z-Image-Turbo 6B (GGUF Q4_K_M)",
        "family": "z-image",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": True,
        "uncensored": False,
        "badges": ["极速 8步", "中英文文字", "T4 稳跑", "Apache 2.0"],
        "estimated_vram_gib": 7.8,
        "t4_eta_text": "预计 ~12–20s / 张 (1024²)",
        "default_width": 1024,
        "default_height": 1024,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "leejet/Z-Image-Turbo-GGUF",
            "diffusion_file": "z_image_turbo-Q4_K_M.gguf",
            "vae_repo": "black-forest-labs/FLUX.1-schnell",
            "vae_file": "ae.safetensors",
            "llm_repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
            "llm_file": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "flux2-klein-photo",
        "title": "写实摄影 / 人体写真",
        "subtitle": "FLUX.2 Klein 4B (GGUF Q4_K_M，可选 9B / LoRA)",
        "family": "flux",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": True,
        "badges": ["照片写实", "支持 LoRA", "无审查透传", "T4 稳跑"],
        "estimated_vram_gib": 6.8,
        "t4_eta_text": "预计 ~14–25s / 张 (1024²)",
        "default_width": 896,
        "default_height": 1152,
        "default_steps": 12,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "unsloth/FLUX.2-klein-4B-GGUF",
            "diffusion_file": "flux-2-klein-4b-Q4_K_M.gguf",
            "vae_repo": "black-forest-labs/FLUX.1-schnell",
            "vae_file": "ae.safetensors",
            "llm_repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
            "llm_file": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "qwen-image-edit",
        "title": "指令修图 / 图生图",
        "subtitle": "Qwen-Image-Edit (GGUF Q4_K_M)",
        "family": "qwen-image",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": False,
        "badges": ["中文指令改图", "海报排版", "局部重绘", "需 CPU 卸载"],
        "estimated_vram_gib": 11.6,
        "t4_eta_text": "预计 ~25–45s / 张 (1024²)",
        "default_width": 1024,
        "default_height": 1024,
        "default_steps": 16,
        "default_cfg": 2.5,
        "default_sampler": "euler",
        "offload_to_cpu": True,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "unsloth/Qwen-Image-Edit-GGUF",
            "diffusion_file": "qwen-image-edit-Q4_K_M.gguf",
            "vae_repo": "Qwen/Qwen-Image",
            "vae_file": "vae/diffusion_pytorch_model.safetensors",
            "llm_repo": "unsloth/Qwen2.5-VL-7B-Instruct-GGUF",
            "llm_file": "Qwen2.5-VL-7B-Instruct-Q4_K_M.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": True},
    },
    {
        "id": "cyberrealistic-xl-nsfw",
        "title": "真人写实 Cosplay / 成人写真（免编译）",
        "subtitle": "CyberRealistic XL Play v10.0 (FP16 无审查摄影 + 人像皮肤)",
        "family": "sdxl",
        "engine": "diffusers",
        "prompt_lang": "english_clip",
        "recommended": False,
        "uncensored": True,
        "badges": ["真人写实", "无审查 NSFW", "免编译秒启", "Cosplay/人像"],
        "estimated_vram_gib": 7.2,
        "peak_vram_gib": 12.35,
        "t4_eta_text": "实测 ~26–28s / 张 (896×1152 · 28步 · 峰值 12.35 GiB)",
        "best_for": "单人近景写实人像/自然肤质（>=1024px 自动开 VAE 分块防爆显存）",
        "default_width": 896,
        "default_height": 1152,
        "default_steps": 28,
        "default_cfg": 5.5,
        "default_sampler": "dpm++2m",
        "clip_skip": 1,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "checkpoint",
            "checkpoint_repo": "cyberdelia/CyberRealisticXL",
            "checkpoint_file": "CyberRealisticXLPlay_V10.0_FP16.safetensors",
            "checkpoint_url": "",
        },
        "default_negative": "anime, cartoon, 3d render, illustration, cgi, doll, plastic skin, lowres, bad anatomy, bad hands, deformed, extra fingers, fewer digits, watermark, text, blurry",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "illustrious-xl-uncensored",
        "title": "二次元 / 成人向自由创作",
        "subtitle": "WAI-NSFW-Illustrious-SDXL v16.0 (FP16 无审查精调成品)",
        "family": "sdxl",
        "engine": "sd-cpp",
        "prompt_lang": "english_clip",
        "recommended": False,
        "uncensored": True,
        "badges": ["二次元/动漫", "无审查 NSFW", "精调成品", "免编译可用"],
        "estimated_vram_gib": 7.2,
        "t4_eta_text": "预计 ~12–18s / 张 (896×1152)",
        "default_width": 896,
        "default_height": 1152,
        "default_steps": 24,
        "default_cfg": 6.0,
        "default_sampler": "euler_a",
        "clip_skip": 2,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "checkpoint",
            "checkpoint_repo": "IbarakiDouji/WAI-NSFW-illustrious-SDXL",
            "checkpoint_file": "waiIllustriousSDXL_v160.safetensors",
            "checkpoint_url": "",
        },
        "default_negative": "worst quality, low quality, normal quality, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, blurry, watermark, text, signature, jpeg artifacts",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
]


def list_scenarios() -> List[Dict[str, Any]]:
    return [dict(item) for item in SCENARIO_PRESETS]


def get_scenario(scenario_id: str) -> Dict[str, Any]:
    target = str(scenario_id or "").strip()
    for item in SCENARIO_PRESETS:
        if item["id"] == target:
            return dict(item)
    return dict(SCENARIO_PRESETS[0])


def resolve_auto_offload(scenario: Dict[str, Any], gpu: str, requested_mode: str = "auto") -> bool:
    """Resolve whether to pass `--offload-to-cpu` based on user policy and binary GiB VRAM headroom."""
    policy = str(requested_mode or "auto").strip().lower()
    if policy == "gpu":
        return False
    if policy == "cpu_offload":
        return True
    est = float(scenario.get("estimated_vram_gib") or 9.0)
    fit = assess_vram_fit(est, gpu)
    if fit["headroom_gib"] < 2.0:
        return True
    if bool(scenario.get("offload_to_cpu", False)) and fit["headroom_gib"] < 4.0:
        return True
    return False


def assess_vram_fit(estimated_gib: float, gpu: str) -> Dict[str, Any]:
    budget = get_gpu_budget(gpu)
    usable = budget["usable_gib"]
    headroom = round(usable - float(estimated_gib), 2)
    if headroom >= 2.0:
        level = "comfortable"
        label = f"充裕（剩余 ~{headroom:.2f} GiB）"
        recommended_offload = False
        offload_label = "全显存驻留（高速）"
    elif headroom >= 0.0:
        level = "tight"
        label = f"压线可用（剩余 ~{headroom:.2f} GiB，建议开启 CPU 卸载）"
        recommended_offload = True
        offload_label = "CPU 卸载（省显存）"
    else:
        level = "overflow"
        label = f"超出净显存 {abs(headroom):.2f} GiB（需开启 CPU 卸载或切换 Pro 显卡）"
        recommended_offload = True
        offload_label = "CPU 卸载（防爆显存）"
    return {
        "gpu": str(gpu or "T4").upper(),
        "total_gib": budget["total_gib"],
        "usable_gib": usable,
        "estimated_gib": round(float(estimated_gib), 2),
        "headroom_gib": headroom,
        "level": level,
        "label": label,
        "recommended_offload": recommended_offload,
        "offload_label": offload_label,
    }


def validate_custom_model_source(url_or_repo: str) -> Dict[str, Any]:
    raw = str(url_or_repo or "").strip()
    if not raw:
        return {"ok": True, "kind": "none", "value": ""}
    if raw.startswith("https://"):
        if not _SAFE_URL_RE.match(raw):
            raise ValueError("自定义模型链接包含非法字符，仅允许标准 https:// 链接")
        return {"ok": True, "kind": "url", "value": raw}
    if _HF_REPO_RE.match(raw):
        return {"ok": True, "kind": "hf_repo", "value": raw}
    raise ValueError("自定义权重仅支持 HuggingFace Repo (owner/repo) 或 https:// 直链")

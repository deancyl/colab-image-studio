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
        "tier": "primary",
        "title": "MOSS-Image Turbo",
        "subtitle": "2.5D 文生图天花板 · 改图请切换 Qwen 2.1 / MommyMia",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": False,
        "uncensored": True,
        "badges": ["2.5D 文生图首选", "8/10/12步极速", "无审查 NSFW", "支持图生图/重绘 · 非指令改图", "免 Key"],
        "estimated_vram_gib": 8.1,
        "t4_eta_text": "实测冷启 ~68s / 热机 ~40s / inpaint ~54s (768×1280 · 10步) · 常驻 ~8.1 GiB",
        "default_width": 768,
        "default_height": 1280,
        "default_steps": 10,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "sgm_uniform",
        "default_flow_shift": 3.5,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "lock_steps_hint": "草稿 8 步 / 均衡 10 步 / 精绘 12 步（实测 8步 7.4/10、12步 7.8/10 收敛干净）· CFG 1.0 / sgm_uniform / flow_shift 3.5",
        "recommended_min_steps": 8,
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
        "tier": "primary",
        "title": "Qwen-Image-2.1 Turbo",
        "subtitle": "原位换装/换背景首选 + 45s 极速真图生图改姿",
        "family": "qwen-image-2.1",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": True,
        "uncensored": True,
        "badges": ["原位换装首选", "45s 真 i2i 改姿", "无审查 NSFW", "免 Key"],
        "estimated_vram_gib": 9.5,
        "t4_eta_text": "实测 edit 冷启 ~69–73s / 热机 ~30–31s (576×1024 · 8步) / i2i 热 ~29s · 常驻 ~9.5 GiB",
        "best_for": "中文/英文写实与动漫、文字招牌、多图参考改图（T4 全显存稳跑）",
        "lock_steps_hint": "官方 9 值 sigmas 锁死 8 步 / CFG 1.0 / simple（请求非 8 步亦按 8 步运行）",
        "recommended_min_steps": 8,
        "recommended_max_steps": 8,
        "default_width": 768,
        "default_height": 1280,
        "default_steps": 8,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_sigmas": "qwen-image-2.1-turbo",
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
        "tier": "legacy",
        "title": "NoctQ V4 (Qwen 2.1)",
        "subtitle": "暗调电影级 2.5D 成人 CG 冠军（9.4/10）· 免 LoRA · T4 较慢",
        "family": "qwen-image-2.1",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": False,
        "uncensored": True,
        "badges": ["暗调 2.5D 9.4", "免 LoRA 成人", "T4 需卸载", "非商业"],
        "estimated_vram_gib": 16.1,
        "t4_eta_text": "实测 ~178s 文生图 (768×1024 · 25步 · CPU 卸载，慢但暗调画质顶)",
        "best_for": "成人写实摄影、双人场景、招牌文字与改图（仅限非商业用途）",
        "lock_steps_hint": "推荐 20–25 步 / CFG 3.0 / euler + simple（可留空或极简负向）",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 25,
        "recommended_min_steps": 20,
        "recommended_max_steps": 32,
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
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": True},
    },
    {
        "id": "pornmaster-moss-turbo-v3",
        "tier": "legacy",
        "title": "PornMaster Moss V3",
        "subtitle": "8步专修 NSFW 私处解剖 · 原生中文长句",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": True,
        "recommended": False,
        "uncensored": True,
        "badges": ["8步极速", "NSFW 解剖", "原生中文", "需 Civitai Key"],
        "estimated_vram_gib": 10.6,
        "t4_eta_text": "预计热机 ~25–35s / 首张更慢 (768×1024 · 8步 · 未实测)",
        "lock_steps_hint": "推荐 8 步 / CFG 1.0 / simple / flow_shift 5.0 / 负向留空",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 8,
        "recommended_min_steps": 8,
        "recommended_max_steps": 10,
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
        "tier": "legacy",
        "title": "MOSS-Image SFT (慢档)",
        "subtitle": "20步非蒸馏可吃负向词 · 慢且不推荐改图",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": True,
        "badges": ["原生中文", "支持图生图/重绘 · 非指令改图", "Spectrum加速", "免 Key"],
        "estimated_vram_gib": 9.8,
        "t4_eta_text": "实测 768×1024 约 67–103s（均 ~80s）/ 896×1152 约 149–177s / edit ~151–159s (20步)",
        "lock_steps_hint": "非蒸馏 20 步 / CFG 2.5–3.0 / sgm_uniform / flow_shift 4.0（上游常用 5.0），可配极简负向",
        "default_width": 768,
        "default_height": 1280,
        "default_steps": 20,
        "recommended_min_steps": 18,
        "recommended_max_steps": 28,
        "default_cfg": 2.5,
        "default_sampler": "euler",
        "default_scheduler": "sgm_uniform",
        "default_flow_shift": 4.0,
        "cache_mode": "spectrum",
        "cache_option": "warmup=4,stop=0.9",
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
        "tier": "retired",
        "title": "MOSS-Image Edit (已退役)",
        "subtitle": "旧版 HQ 改图 LoRA · T4 过慢不推荐（改用 Qwen 2.1）",
        "family": "moss",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": True,
        "badges": ["旧版改图", "无审查 NSFW", "T4 极慢"],
        "estimated_vram_gib": 11.2,
        "t4_eta_text": "实测 >5m / 张（CPU 卸载）· 改图请用 Qwen-Image-2.1 Turbo（热机 ~30–31s）",
        "default_width": 768,
        "default_height": 1024,
        "default_steps": 20,
        "recommended_min_steps": 16,
        "recommended_max_steps": 24,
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
        "tier": "primary",
        "title": "Z-Image-Turbo 6B",
        "subtitle": "中英海报与字体渲染标杆 · 8步极速（非 NSFW）",
        "family": "z-image",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": False,
        "badges": ["中英海报/文字标杆", "8步极速", "非 NSFW", "免 Key"],
        "estimated_vram_gib": 6.6,
        "t4_eta_text": "实测 ~62s / 张 (1024² · 8步 · 中文标题精准) · 常驻 ~6.6 GiB",
        "lock_steps_hint": "官方 AuraFlow 推荐 8 步 (8–9) / CFG 1.0 / simple / flow_shift 3.0；海报文字请加引号",
        "default_width": 1024,
        "default_height": 1024,
        "default_steps": 8,
        "recommended_min_steps": 8,
        "recommended_max_steps": 9,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_flow_shift": 3.0,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "leejet/Z-Image-Turbo-GGUF",
            "diffusion_file": "z_image_turbo-Q4_K.gguf",
            "vae_repo": "Comfy-Org/z_image_turbo",
            "vae_file": "split_files/vae/ae.safetensors",
            "llm_repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
            "llm_file": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "flux2-klein-photo",
        "tier": "legacy",
        "title": "FLUX.2 Klein 4B",
        "subtitle": "4B 写实自然光街拍冠军（9.7/10）· 锁主体换景（跨色温需补光）",
        "family": "flux",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": True,
        "badges": ["写实街拍 9.7", "零 AI 磨皮感", "锁主体换景", "免 Key"],
        "estimated_vram_gib": 6.8,
        "t4_eta_text": "实测 ~54s 街拍 / ~91s 换景 (896×1152 · 历史 12步；8步更快)",
        "lock_steps_hint": "蒸馏 4B 官方最优 4–8 步 / CFG 1.0 / simple / flow_shift 3.0 / 负向留空（跨色温换景需补光）",
        "default_width": 896,
        "default_height": 1152,
        "default_steps": 8,
        "recommended_min_steps": 4,
        "recommended_max_steps": 12,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "simple",
        "default_flow_shift": 3.0,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "unsloth/FLUX.2-klein-4B-GGUF",
            "diffusion_file": "flux-2-klein-4b-Q4_K_M.gguf",
            "vae_repo": "Comfy-Org/MOSS-Image",
            "vae_file": "vae/flux2-vae.safetensors",
            "llm_repo": "unsloth/Qwen3-4B-Instruct-2507-GGUF",
            "llm_file": "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": True},
    },
    {
        "id": "qwen-image-edit",
        "tier": "retired",
        "title": "Qwen-Image-Edit (已退役)",
        "subtitle": "过慢·已替代（改用 Qwen-Image-2.1 Turbo）",
        "family": "qwen-image",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "recommended": False,
        "uncensored": False,
        "badges": ["过慢·已替代", "中文改图", "T4 需卸载", "旧版"],
        "estimated_vram_gib": 11.6,
        "t4_eta_text": "预计 ~25–45s / 张 (1024² · 未实测) · 已由 Qwen-Image-2.1 Turbo 替代",
        "default_width": 1024,
        "default_height": 1024,
        "default_steps": 16,
        "recommended_min_steps": 12,
        "recommended_max_steps": 20,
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
        "tier": "primary",
        "title": "CyberRealistic XL",
        "subtitle": "欧美真人写实 / 局部换色专用 · 不适合二次元/2.5D",
        "family": "sdxl",
        "engine": "diffusers",
        "prompt_lang": "english_clip",
        "recommended": False,
        "uncensored": True,
        "badges": ["欧美真人写实", "局部换色 9.0", "不适合二次元", "免编译"],
        "estimated_vram_gib": 7.2,
        "peak_vram_gib": 12.35,
        "t4_eta_text": "实测 ~33–36s / 张 (832×1216 · 32步) / 换色 ~20s · 峰值 12.35 GiB",
        "best_for": "单人近景写实人像/自然肤质（>=1024px 自动开 VAE 分块防爆显存）",
        "lock_steps_hint": "欧美写实推荐 25–35 步 / CFG 5–7 / dpm++2m + karras / clip_skip 2（禁用 anime/cartoon）",
        "default_width": 832,
        "default_height": 1216,
        "default_steps": 32,
        "recommended_min_steps": 24,
        "recommended_max_steps": 40,
        "default_cfg": 5.0,
        "default_sampler": "dpm++2m",
        "default_scheduler": "karras",
        "clip_skip": 2,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "checkpoint",
            "checkpoint_repo": "cyberdelia/CyberRealisticXL",
            "checkpoint_file": "CyberRealisticXLPlay_V10.0_FP16.safetensors",
            "checkpoint_url": "",
        },
        "default_negative": "anime, cartoon, 3d render, illustration, cgi, doll, plastic skin, airbrushed, waxy skin, deformed nipples, malformed areola, asymmetrical breasts, crossed hands, lowres, bad anatomy, bad hands, missing fingers, deformed, extra fingers, fewer digits, fused fingers, watermark, text, blurry",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "illustrious-xl-uncensored",
        "tier": "primary",
        "title": "Illustrious XL v16",
        "subtitle": "纯 2D 动漫 / 强动作 LoRA 首选（支持图生图/重绘 · 非指令改图）",
        "family": "sdxl",
        "engine": "sd-cpp",
        "prompt_lang": "english_clip",
        "recommended": False,
        "uncensored": True,
        "badges": ["纯 2D 动漫首选", "支持 LoRA", "仅图生图/重绘", "无审查 NSFW"],
        "estimated_vram_gib": 7.2,
        "t4_eta_text": "实测 diffusers 冷启 ~54s / 热机 ~23–32s（均 ~28s, 896×1152 · 24步）/ sd-cpp ~45–54s",
        "lock_steps_hint": "推荐 25–30 步 / CFG 4.5–6.0 / euler_a + beta / clip_skip 2（纯 2D 标签风）",
        "default_width": 832,
        "default_height": 1216,
        "default_steps": 28,
        "recommended_min_steps": 22,
        "recommended_max_steps": 36,
        "default_cfg": 4.5,
        "default_sampler": "euler_a",
        "default_scheduler": "beta",
        "clip_skip": 2,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "checkpoint",
            "checkpoint_repo": "IbarakiDouji/WAI-NSFW-illustrious-SDXL",
            "checkpoint_file": "waiIllustriousSDXL_v160.safetensors",
            "checkpoint_url": "",
        },
        "default_negative": "worst quality, low quality, normal quality, lowres, bad anatomy, bad hands, missing fingers, extra digits, fewer digits, fused fingers, cropped hand, bent wrist, extra limbs, comic panel, 4koma, blurry, watermark, text, signature, jpeg artifacts",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "semireal-illustrious-25d",
        "tier": "primary",
        "title": "MommyMia 2.5D (SemiReal)",
        "subtitle": "2.5D 半写实图生图/局部重绘首选 · 非指令改图 · 兼容 Illustrious LoRA",
        "family": "sdxl",
        "engine": "sd-cpp",
        "prompt_lang": "english_clip",
        "requires_civitai_key": False,
        "recommended": False,
        "uncensored": True,
        "badges": ["2.5D 图生图/重绘首选", "仅图生图/重绘", "支持 LoRA", "无审查 NSFW", "免 Key"],
        "estimated_vram_gib": 7.2,
        "t4_eta_text": "实测 ~96s 改图 (832×1472 · 32步 dpm++2m) / ~18s 局部重绘",
        "best_for": "2.5D 半写实人物改姿、表情局部重绘与 SFW/NSFW 插画创作（全显存免卸载）",
        "lock_steps_hint": "推荐 28–32 步 / CFG 5.0–5.5 / dpm++2m + karras / clip_skip 2（2.5D 改图全能）",
        "default_width": 832,
        "default_height": 1472,
        "default_steps": 32,
        "recommended_min_steps": 24,
        "recommended_max_steps": 40,
        "default_cfg": 5.5,
        "default_sampler": "dpm++2m",
        "default_scheduler": "karras",
        "clip_skip": 2,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "checkpoint",
            "checkpoint_repo": "75dhsx7/mommymia",
            "checkpoint_file": "semiRealIllustrious_v20.safetensors",
            "checkpoint_url": "",
        },
        "default_negative": "worst quality, low quality, bad anatomy, bad hands, extra digits, fewer digits, blurry, flat shading, watermark, text, hair ornament, cross, flower hair ornament, hairclip, censored, mosaic censoring, bar censor, pixelated, blurry genitals, jpeg artifacts",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "rouwei-08-epsilon",
        "tier": "legacy",
        "title": "RouWei 0.8 Epsilon",
        "subtitle": "2.5D 细腻插画 · 零水印 · 无审查 NSFW",
        "family": "sdxl",
        "engine": "sd-cpp",
        "prompt_lang": "english_clip",
        "recommended": False,
        "uncensored": True,
        "badges": ["2.5D 细腻", "无审查 NSFW", "零水印", "免 Key"],
        "estimated_vram_gib": 7.2,
        "t4_eta_text": "实测 ~68–97s (832×1472 · 32步 dpm++2m) · 7.2 GiB",
        "lock_steps_hint": "推荐 25–32 步 / CFG 3.5–5.0 / dpm++2m + karras / clip_skip 2",
        "default_width": 832,
        "default_height": 1472,
        "default_steps": 32,
        "recommended_min_steps": 24,
        "recommended_max_steps": 40,
        "default_cfg": 4.5,
        "default_sampler": "dpm++2m",
        "default_scheduler": "karras",
        "clip_skip": 2,
        "offload_to_cpu": False,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "checkpoint",
            "checkpoint_repo": "Minthy/RouWei-0.8",
            "checkpoint_file": "rouwei_080_epsilon_fp16.safetensors",
            "checkpoint_url": "",
        },
        "default_negative": "bad anatomy, bad hands, extra digits, blurry, flat color, flat shading, plastic skin, watermark, text, monochrome, hair ornament, cross, flower hair ornament, hairclip, censored, mosaic censoring, bar censor, pixelated, blurry genitals, jpeg artifacts",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": False, "lora": True},
    },
    {
        "id": "flux3-image-klein",
        "tier": "legacy",
        "title": "FLUX.3 Image Klein (5.6B)",
        "subtitle": "实验接入 · sd-cpp 4aaf34b 原生支持 FLUX.3（文生图 + 多图参考改图）",
        "family": "flux",
        "engine": "sd-cpp",
        "prompt_lang": "bilingual_llm",
        "requires_civitai_key": False,
        "recommended": False,
        "uncensored": False,
        "badges": ["实测验证中", "5.6B 改图+文生图", "16步 CFG1", "免 Key"],
        "estimated_vram_gib": 8.9,
        "t4_eta_text": "实测验证中（权重 ~5.91 GiB：DiT 3.27 + Qwen3-VL-4B 2.33 + VAE 0.31 · T4 建议 CPU 卸载防爆显存）",
        "lock_steps_hint": "上游 flux3.md 推荐 16 步 / CFG 1.0 / euler / discrete / flow_shift 6.93",
        "best_for": "中英文指令改图与多图参考（最多 10 张参考图，待 Free T4 实测验收）",
        "default_width": 1024,
        "default_height": 1024,
        "default_steps": 16,
        "recommended_min_steps": 8,
        "recommended_max_steps": 24,
        "default_cfg": 1.0,
        "default_sampler": "euler",
        "default_scheduler": "discrete",
        "default_flow_shift": 6.93,
        "offload_to_cpu": True,
        "diffusion_fa": True,
        "model_spec": {
            "mode": "diffusion_model",
            "diffusion_repo": "leejet/flux-3-image-klein-GGUF",
            "diffusion_file": "flux3-image-klein-Q4_K.gguf",
            "vae_repo": "Comfy-Org/MOSS-Image",
            "vae_file": "vae/flux2-vae.safetensors",
            "llm_repo": "unsloth/Qwen3-VL-4B-Instruct-GGUF",
            "llm_file": "Qwen3-VL-4B-Instruct-Q4_K_M.gguf",
        },
        "default_negative": "",
        "capabilities": {"txt2img": True, "img2img": True, "inpaint": True, "edit": True, "lora": False},
    },
]


CURATED_LORAS: List[Dict[str, Any]] = [
    {
        "name": "tentacle_pit_restrained_v2_Illustrious",
        "title": "触手坑紧缚 v2 (Illustrious / RouWei)",
        "family": "sdxl",
        "families": ["sdxl", "illustrious"],
        "weight": 0.68,
        "url": "https://huggingface.co/nashikone/iroiroLoRA/resolve/main/Illustrious-XL-v0.1/T/tentacle_pit_restrained_v2_Illustrious.safetensors",
        "trigger_tags": "uncensored, tentacles, tentacle pit, restrained, bondage",
        "recommended_negative": "hair ornament, cross, flower hair ornament, hairclip, censored, mosaic censoring, bar censor, pixelated, blurry genitals",
    },
    {
        "name": "breast_squeeze_tentacles_v2_Illustrious",
        "title": "触手挤压胸部 v2 (Illustrious / RouWei)",
        "family": "sdxl",
        "families": ["sdxl", "illustrious"],
        "weight": 0.60,
        "url": "https://huggingface.co/nashikone/iroiroLoRA/resolve/main/Illustrious-XL-v0.1/B/breast_squeeze_tentacles_v2_Illustrious.safetensors",
        "trigger_tags": "uncensored, tentacles, breast squeeze",
        "recommended_negative": "censored, mosaic censoring, bar censor, pixelated, blurry genitals",
    },
    {
        "name": "female_orgasm_outstretched_legs_v1_Illustrious",
        "title": "高潮伸腿姿态 v1 (Illustrious / RouWei)",
        "family": "sdxl",
        "families": ["sdxl", "illustrious"],
        "weight": 0.65,
        "url": "https://huggingface.co/nashikone/iroiroLoRA/resolve/main/Illustrious-XL-v0.1/F/female_orgasm_outstretched_legs_v1_Illustrious.safetensors",
        "trigger_tags": "uncensored, orgasm, outstretched legs, trembling",
        "recommended_negative": "censored, mosaic censoring, bar censor, pixelated, blurry genitals",
    },
    {
        "name": "MOSS-Image-NSFW-Uncensored-LoRA-Alternative-1750-F16.gguf",
        "title": "MOSS NSFW 成人摄影 LoRA (1750步 默认 · 免 Key GGUF)",
        "family": "moss",
        "families": ["moss"],
        "format": "gguf",
        "requires_key": False,
        "size_bytes": 74365536,
        "size_mib": 70.9,
        "weight": 0.80,
        "url": "https://huggingface.co/axiomofmind/Moss-image-nsfw-uncensored-lora-GGUF/resolve/main/MOSS-Image-NSFW-Uncensored-LoRA-Alternative-1750-F16.gguf",
        "trigger_tags": "moss_xvstyle",
        "recommended_negative": "",
    },
    {
        "name": "MOSS-Image-NSFW-Uncensored-LoRA-F16.gguf",
        "title": "MOSS NSFW 成人摄影 LoRA (2000步 原版 · 免 Key GGUF)",
        "family": "moss",
        "families": ["moss"],
        "format": "gguf",
        "requires_key": False,
        "size_bytes": 74365536,
        "size_mib": 70.9,
        "weight": 0.70,
        "url": "https://huggingface.co/axiomofmind/Moss-image-nsfw-uncensored-lora-GGUF/resolve/main/MOSS-Image-NSFW-Uncensored-LoRA-F16.gguf",
        "trigger_tags": "moss_xvstyle",
        "recommended_negative": "",
    },
]


def list_curated_loras() -> List[Dict[str, Any]]:
    return [dict(item) for item in CURATED_LORAS]


DEFAULT_SCENARIO_ID = "qwen-image-21-turbo-uncensored"


def get_default_scenario_id() -> str:
    """Single source of truth for the recommended default scenario (keeps SCENARIO_PRESETS[0] unchanged)."""
    return DEFAULT_SCENARIO_ID


def list_scenarios(*, include_retired: bool = True) -> List[Dict[str, Any]]:
    if include_retired:
        return [dict(item) for item in SCENARIO_PRESETS]
    return [dict(item) for item in SCENARIO_PRESETS if item.get("tier") != "retired"]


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

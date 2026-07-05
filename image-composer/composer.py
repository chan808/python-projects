from __future__ import annotations

import base64
import io
import logging
from pathlib import Path

import cv2
import numpy as np
import requests
from PIL import Image, ImageFilter

logger = logging.getLogger(__name__)

_TARGET_AI_SIZE = 1024


def get_all_products(brand_dir: Path) -> dict[str, list[Path]]:
    """브랜드 폴더에서 상품 코드별 누끼 PNG 목록 반환. {reference: [Path, ...]}"""
    products: dict[str, list[Path]] = {}
    for ref_dir in sorted(brand_dir.iterdir()):
        if not ref_dir.is_dir():
            continue
        pngs = sorted(ref_dir.glob("*.png"))
        if pngs:
            products[ref_dir.name] = pngs
    return products


def compose(
    product_path: Path,
    bg_path: Path,
    output_path: Path,
    product_scale: float = 0.70,
    shadow_opacity: int = 65,
    shadow_blur: int = 20,
    api_key: str = "",
    ai_strength: float = 0.20,
) -> Path:
    product = Image.open(product_path).convert("RGBA")
    background = Image.open(bg_path).convert("RGBA")
    bg_w, bg_h = background.size

    product = _clean_edges(product)

    max_size = int(min(bg_w, bg_h) * product_scale)
    product.thumbnail((max_size, max_size), Image.LANCZOS)

    pos_x = (bg_w - product.width) // 2
    pos_y = int(bg_h * 0.52) - product.height // 2
    pos_y = max(int(bg_h * 0.03), min(pos_y, bg_h - product.height - int(bg_h * 0.03)))

    shadow = _make_shadow(product, blur=shadow_blur, opacity=shadow_opacity)

    result = background.copy()
    result.paste(shadow, (pos_x - shadow_blur + 15, pos_y - shadow_blur + 20), shadow)
    result.paste(product, (pos_x, pos_y), product)

    output_path.parent.mkdir(parents=True, exist_ok=True)

    if api_key:
        ai_result = _apply_ai(result, api_key, ai_strength)
        if ai_result:
            output_path.write_bytes(ai_result)
            return output_path

    result.convert("RGB").save(output_path, "JPEG", quality=95)
    return output_path


def _clean_edges(img: Image.Image) -> Image.Image:
    """누끼 테두리 색번짐 제거: alpha 채널 침식 후 부드럽게"""
    r, g, b, a = img.split()
    a_np = np.array(a)
    kernel = np.ones((3, 3), np.uint8)
    a_np = cv2.erode(a_np, kernel, iterations=1)
    a_np = cv2.GaussianBlur(a_np, (3, 3), 0)
    img.putalpha(Image.fromarray(a_np))
    return img


def _make_shadow(product: Image.Image, blur: int = 20, opacity: int = 65) -> Image.Image:
    """드롭 섀도 생성. 반환 캔버스 크기 = 상품 + blur 여백(사방)"""
    _, _, _, alpha = product.split()
    shadow_alpha = alpha.point(lambda p: opacity if p > 10 else 0)
    shadow = Image.new("RGBA", product.size, (20, 20, 20, 0))
    shadow.putalpha(shadow_alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(blur))

    pad = blur * 2
    canvas = Image.new("RGBA", (product.width + pad, product.height + pad), (0, 0, 0, 0))
    canvas.paste(shadow, (blur, blur))
    return canvas


def _apply_ai(composite: Image.Image, api_key: str, strength: float) -> bytes | None:
    """Stability AI img2img로 합성 이미지 조명·색감 보정"""
    try:
        img = composite.convert("RGB")
        img.thumbnail((_TARGET_AI_SIZE, _TARGET_AI_SIZE), Image.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=95)
        buf.seek(0)

        resp = requests.post(
            "https://api.stability.ai/v1/generation/stable-diffusion-xl-1024-v1-0/image-to-image",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"init_image": ("img.jpg", buf, "image/jpeg")},
            data={
                "text_prompts[0][text]": "luxury product photography, seamless lighting, professional, high quality",
                "text_prompts[0][weight]": "1",
                "text_prompts[1][text]": "composite, unnatural lighting, bad quality",
                "text_prompts[1][weight]": "-1",
                "init_image_strength": str(round(1.0 - strength, 2)),
                "steps": "20",
                "cfg_scale": "7",
                "samples": "1",
            },
            timeout=60,
        )
        if resp.status_code == 200:
            return base64.b64decode(resp.json()["artifacts"][0]["base64"])
        logger.warning("Stability AI 오류: %s — %s", resp.status_code, resp.text[:200])
        return None
    except Exception:
        logger.exception("AI 보정 실패")
        return None

"""Background removal + 1000×1000 resize pipeline for downloaded product images."""
from __future__ import annotations

import io
import logging
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from rembg import new_session, remove

logger = logging.getLogger(__name__)

TARGET_SIZE = 1000
MARGIN_RATIO = 0.04           # 캔버스 대비 상하좌우 여백
# isnet-general-use는 3~10배 느린데 상품 사진에서 품질 이득이 없었다 (손잡이 안쪽을
# 전경으로 잡는 등 오히려 나쁜 경우도 있음). 필요하면 REMBG_MODEL로 교체 가능.
MODEL_NAME = os.environ.get("REMBG_MODEL", "u2net")
FALLBACK_MODEL = "u2net"      # 모델 다운로드 실패(오프라인 등) 시

# 모델 마스크를 전경으로 볼 임계값
_MASK_FG = 200
# 배경색과의 차이가 이하면 배경, 이상이면 상품. 사이 값(그림자·경계 혼합)은 모델 판단을 따른다.
_BG_TOLERANCE, _FG_TOLERANCE = 8, 30
# 배경색 추정을 신뢰할 링 픽셀 수와 색 일치 비율
_BG_RING_MIN_PIXELS, _BG_UNIFORM_RATIO = 500, 0.9
# 색으로 재판정할 경계 밴드 반경 (모델 마스크 픽셀 단위)
_BAND_MASK_PIXELS = 4
# 가장 큰 전경 덩어리 대비 이 비율 미만인 조각은 노이즈로 제거
_MIN_BLOB_RATIO = 0.002
# 전경 안쪽에 남은 배경색 영역을 구멍으로 판정할 최소 면적(전체 대비)과 최대 분산.
# 스튜디오 배경은 완전히 평평하고, 같은 색 상품 표면은 결·음영 때문에 분산이 크다.
_BG_HOLE_RATIO, _BG_HOLE_VARIANCE = 0.002, 2.25
# 원본 알파를 그대로 쓸 최소 투명 픽셀 비율
_SOURCE_ALPHA_MIN_RATIO = 0.02
_SUPPORTED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}

_session = None


def _get_session():
    """모델 파일이 수백 MB라 이미지마다 새로 올리면 안 된다 — 프로세스당 한 번만 생성."""
    global _session
    if _session is None:
        try:
            _session = new_session(MODEL_NAME)
        except Exception:
            logger.warning("rembg model %s unavailable — falling back to %s", MODEL_NAME, FALLBACK_MODEL)
            _session = new_session(FALLBACK_MODEL)
    return _session


def _drop_small_blobs(alpha: np.ndarray) -> np.ndarray:
    """본체 대비 지나치게 작은 조각(배경 얼룩·그림자 잔여물)을 지운다."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats((alpha > 0).astype(np.uint8), 8)
    if count <= 2:
        return alpha
    areas = stats[1:, cv2.CC_STAT_AREA]
    keep = np.flatnonzero(areas >= areas.max() * _MIN_BLOB_RATIO) + 1
    return np.where(np.isin(labels, keep), alpha, 0).astype(np.uint8)


def _background_difference(rgb: np.ndarray, ring: np.ndarray) -> np.ndarray | None:
    """상품을 둘러싼 링에서 스튜디오 배경색을 추정해 픽셀별 색 차이를 돌려준다.
    Gucci는 회색(231), LV 일부 이미지는 검은 레터박스가 있어 흰색이나 이미지 테두리를
    배경으로 가정할 수 없다. 배경이 균일하지 않으면(연출컷 등) None."""
    if ring.sum() < _BG_RING_MIN_PIXELS:
        return None
    samples = rgb[ring].astype(np.int16)
    color = np.median(samples, axis=0)
    if (np.abs(samples - color).max(axis=1) <= _BG_TOLERANCE).mean() < _BG_UNIFORM_RATIO:
        return None
    return np.abs(rgb.astype(np.int16) - color).max(axis=2)


def _boundary_band(alpha: np.ndarray) -> np.ndarray:
    """마스크 경계 주변 밴드. 모델은 320px로 예측하므로 실제 윤곽은 이 안에 있다.
    밴드 밖까지는 색 판정을 쓰지 않아 워터마크·반사 같은 원거리 요소에 영향받지 않는다."""
    radius = max(4, round(max(alpha.shape) / 320 * _BAND_MASK_PIXELS))
    kernel = np.ones((radius * 2 + 1, radius * 2 + 1), np.uint8)
    return cv2.dilate(alpha, kernel) != cv2.erode(alpha, kernel)


def _punch_background_holes(gray: np.ndarray, background: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    """손잡이 안쪽처럼 상품에 둘러싸인 배경은 모델이 전경으로 잡는다.
    평평한 배경색 덩어리는 배경으로 되돌린다 (같은 색 상품 표면은 결이 있어 분산으로 구분)."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(background.astype(np.uint8), 4)
    if count <= 1:
        return alpha

    flat_labels = labels.ravel()
    areas = np.bincount(flat_labels, minlength=count).astype(np.float64)
    sums = np.bincount(flat_labels, weights=gray.ravel(), minlength=count)
    squares = np.bincount(flat_labels, weights=np.square(gray).ravel(), minlength=count)
    means = sums / np.maximum(areas, 1)
    variances = squares / np.maximum(areas, 1) - np.square(means)

    is_hole = (areas >= gray.size * _BG_HOLE_RATIO) & (variances < _BG_HOLE_VARIANCE)
    is_hole[0] = False  # 라벨 0 = 배경색이 아닌 영역
    if not is_hole.any():
        return alpha
    alpha[is_hole[labels]] = 0
    return alpha


def _refine_alpha(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """모델 마스크는 320px 예측을 확대한 것이라 윤곽이 계단처럼 뭉개진다.
    경계 밴드 안에서만 원본 색으로 다시 판정해 실제 윤곽을 되살린다."""
    alpha = _drop_small_blobs(np.where(mask >= _MASK_FG, 255, 0).astype(np.uint8))
    band = _boundary_band(alpha)

    difference = _background_difference(rgb, band & (alpha == 0))
    if difference is not None:
        # 배경색과의 거리로 알파를 직접 계산 — 경계의 반투명 픽셀까지 원본 그대로 살아난다
        coverage = (difference - _BG_TOLERANCE) * (255 / (_FG_TOLERANCE - _BG_TOLERANCE))
        alpha[band] = np.clip(coverage, 0, 255).astype(np.uint8)[band]
        alpha = _punch_background_holes(rgb.mean(axis=2), difference <= _BG_TOLERANCE, alpha)

    return cv2.GaussianBlur(alpha, (3, 3), 0)


def _source_alpha(image: Image.Image) -> np.ndarray | None:
    """LV는 이미 누끼가 된 WebP(RGBA)를 내려준다 — 모델을 다시 돌리면 경계만 나빠진다."""
    if image.mode not in ("RGBA", "LA", "P"):
        return None
    alpha = np.array(image.convert("RGBA"))[..., 3]
    return alpha if (alpha < 250).mean() > _SOURCE_ALPHA_MIN_RATIO else None


def _process_bytes(image_bytes: bytes, target_size: int) -> bytes | None:
    try:
        image = Image.open(io.BytesIO(image_bytes))
        alpha = _source_alpha(image)
        rgb = np.array(image.convert("RGB"))
        if alpha is None:
            mask = remove(Image.fromarray(rgb), session=_get_session(), only_mask=True, post_process_mask=True)
            alpha = _refine_alpha(rgb, np.array(mask))

        cutout = Image.fromarray(np.dstack([rgb, alpha]))
        # 원본 여백(LV 1200×630 배너 등)을 그대로 두면 상품이 작고 치우쳐 보인다 → 상품에 맞춰 자름
        bbox = Image.fromarray((alpha > 8).astype(np.uint8) * 255).getbbox()
        if bbox is None:
            logger.warning("Background removal produced an empty mask")
            return None
        cutout = cutout.crop(bbox)

        box = target_size - 2 * round(target_size * MARGIN_RATIO)
        scale = min(box / cutout.width, box / cutout.height)
        cutout = cutout.resize(
            (max(1, round(cutout.width * scale)), max(1, round(cutout.height * scale))),
            Image.LANCZOS,
        )

        canvas = Image.new("RGBA", (target_size, target_size), (0, 0, 0, 0))
        canvas.paste(cutout, ((target_size - cutout.width) // 2, (target_size - cutout.height) // 2))
        buf = io.BytesIO()
        canvas.save(buf, "PNG")
        return buf.getvalue()
    except Exception:
        logger.exception("Image processing failed")
        return None


def process_downloaded_images(local_paths: list[str], target_size: int = TARGET_SIZE) -> list[str]:
    """배경 제거 + 리사이즈 처리. original/ 폴더 안 원본을 처리해 상품 루트 폴더에 투명 PNG로 저장.
    Returns list of processed file paths."""
    if not local_paths:
        return []

    processed: list[str] = []
    for path_str in local_paths:
        src = Path(path_str)
        if not src.exists() or src.suffix.lower() not in _SUPPORTED_SUFFIXES:
            continue

        # 원본은 original/ 안에 있으므로 한 단계 위(상품 루트)에 저장
        dest_dir = src.parent.parent
        dest = dest_dir / src.with_suffix(".png").name

        if dest.exists():
            processed.append(str(dest))
            continue

        result_bytes = _process_bytes(src.read_bytes(), target_size)
        if result_bytes:
            dest.write_bytes(result_bytes)
            processed.append(str(dest))
            logger.info("Processed → %s", dest)

    return processed

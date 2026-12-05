import base64
import hashlib
from pathlib import Path
import re
from urllib.parse import urlparse

import requests

from utils.excel_helper import get_desktop_path


IMAGE_OUTPUT_FOLDER_NAME = "Brand_Product_Images"
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def _safe_path_component(value: object, *, fallback: str) -> str:
    raw = str(value or "").strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw).strip(" .")
    if cleaned.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    if not cleaned:
        cleaned = fallback

    changed = cleaned != raw or len(cleaned) > 80
    if changed:
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
        suffix = f"-{digest}"
        cleaned = f"{cleaned[: 80 - len(suffix)].rstrip(' .')}{suffix}"
    return cleaned


def get_image_output_dir(brand_id: str, reference: str, desktop_dir: Path = None) -> Path:
    desktop = desktop_dir or get_desktop_path()
    output_root = (desktop / IMAGE_OUTPUT_FOLDER_NAME).resolve()
    destination = (
        output_root
        / _safe_path_component(brand_id, fallback="brand")
        / _safe_path_component(reference, fallback="product")
    ).resolve()
    if output_root != destination and output_root not in destination.parents:
        raise ValueError("이미지 출력 경로가 허용된 폴더를 벗어났습니다.")
    return destination


def _download_via_browser(driver, url: str, dest_file: Path) -> bool:
    """브라우저의 fetch API로 이미지를 다운로드합니다 (CDN 인증 우회용)."""
    try:
        script = """
        var callback = arguments[arguments.length - 1];
        fetch(arguments[0], {credentials: 'include'})
            .then(function(r) { return r.blob(); })
            .then(function(blob) {
                var reader = new FileReader();
                reader.onloadend = function() { callback(reader.result); };
                reader.readAsDataURL(blob);
            })
            .catch(function() { callback(null); });
        """
        result = driver.execute_async_script(script, url)
        if not result or not isinstance(result, str) or not result.startswith("data:"):
            return False
        _, encoded = result.split(",", 1)
        image_bytes = base64.b64decode(encoded)
        if image_bytes:
            dest_file.write_bytes(image_bytes)
            return True
    except Exception:
        pass
    return False


def download_product_images(
    urls: list[str],
    dest_dir: Path,
    driver=None,
    timeout: int = 10,
) -> list[str]:
    """
    이미지 URL 목록을 dest_dir에 다운로드합니다.
    requests 실패 시 Selenium fetch API로 재시도합니다.
    반환: 저장된 로컬 파일 경로 목록
    """
    if not urls:
        return []

    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
        "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
    })

    if driver:
        for cookie in driver.get_cookies():
            session.cookies.set(cookie["name"], cookie["value"])
        current_url = driver.current_url
        if current_url:
            parsed = urlparse(current_url)
            session.headers["Referer"] = f"{parsed.scheme}://{parsed.netloc}/"

    dest_dir.mkdir(parents=True, exist_ok=True)

    local_paths: list[str] = []
    for i, url in enumerate(urls, start=1):
        ext = Path(url.split("?")[0]).suffix.lower() or ".jpg"
        if not re.fullmatch(r"\.(?:jpe?g|png|webp|gif|avif)", ext):
            ext = ".jpg"
        dest_file = dest_dir / f"{i:02d}{ext}"

        if dest_file.exists():
            local_paths.append(str(dest_file))
            continue

        downloaded = False
        try:
            resp = session.get(url, timeout=timeout)
            if resp.status_code == 200 and resp.content:
                dest_file.write_bytes(resp.content)
                local_paths.append(str(dest_file))
                downloaded = True
        except Exception:
            pass

        if not downloaded and driver:
            if _download_via_browser(driver, url, dest_file):
                local_paths.append(str(dest_file))

    return local_paths

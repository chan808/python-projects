import random
import time
from pathlib import Path
from typing import Optional

import streamlit as st
import undetected_chromedriver as uc
from webdriver_manager.chrome import ChromeDriverManager

from scrapers.registry import get_scraper_class
from utils.config_loader import ConfigError, discover_brand_configs, load_brand_config
from utils.excel_helper import (
    EXCEL_OUTPUT_FOLDER_NAME,
    append_products_to_excel_sheet,
    get_excel_output_path,
    get_or_create_excel_workbook,
    get_or_create_excel_worksheet,
    save_excel_workbook,
)
from utils.gsheet_helper import (
    WRITE_MODE_APPEND,
    WRITE_MODE_OVERWRITE,
    append_products_to_sheet,
    get_or_create_worksheet,
    get_spreadsheet,
)


PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_DIR = PROJECT_ROOT / "config"
STORAGE_TARGET_GOOGLE_SHEETS = "google_sheets"
STORAGE_TARGET_EXCEL = "excel"

# 재고 확인 API가 구현된 브랜드 목록 — 새 브랜드 추가 시 여기에 등록
STOCK_CHECK_SUPPORTED_BRANDS = {"lv", "dior"}


# ── 상품 수집 ────────────────────────────────────────────────────────────────

def _load_existing_details(excel_path: Path, category_name: str) -> dict[str, dict]:
    """메인 엑셀 category 시트에서 이미 상세정보(설명 또는 소재)가 있는 상품 데이터를 반환.
    반환: {레퍼런스: {colors, material, sizes, description}} — 재시작 시 재수집 건너뛰기용."""
    if not excel_path or not excel_path.exists():
        return {}
    from openpyxl import load_workbook
    wb = load_workbook(excel_path, read_only=True)
    result: dict[str, dict] = {}
    if category_name not in wb.sheetnames:
        wb.close()
        return result
    for row in wb[category_name].iter_rows(min_row=2, values_only=True):
        ref = str(row[2] or "").strip()       # C: 레퍼런스
        material = str(row[4] or "").strip()  # E: 소재
        description = str(row[8] or "").strip()  # I: 설명
        if ref and (material or description):
            result[ref] = {
                "colors": str(row[3] or "").strip(),
                "material": material,
                "sizes": str(row[7] or "").strip(),
                "description": description,
            }
    wb.close()
    return result


def build_driver(config: dict) -> uc.Chrome:
    chrome_options = uc.ChromeOptions()
    scraping_settings = config.get("scraping_settings", {})

    if scraping_settings.get("headless", False):
        chrome_options.add_argument("--headless")

    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--lang=ko-KR")
    chrome_options.add_argument("--start-maximized")

    # webdriver_manager로 Chrome 버전에 맞는 드라이버를 자동 설치
    # undetected_chromedriver가 드라이버를 패치해 Akamai 봇 탐지를 우회
    driver_path = ChromeDriverManager().install()
    driver = uc.Chrome(
        options=chrome_options,
        driver_executable_path=driver_path,
        use_subprocess=True,
    )

    driver.set_window_size(1920, 1080)
    time.sleep(random.uniform(1, 2))

    return driver


def save_products(
    storage_target: str,
    brand_name: str,
    category_name: str,
    write_mode: str,
    spreadsheet,
    workbook,
    excel_path: Optional[Path],
    products: list[dict],
) -> tuple[int, str]:
    if storage_target == STORAGE_TARGET_GOOGLE_SHEETS:
        sheet_name = f"{brand_name} : {category_name}"
        worksheet, created = get_or_create_worksheet(spreadsheet, sheet_name)
        saved_count = append_products_to_sheet(worksheet, products, write_mode=write_mode)

        if created:
            detail_message = "새 구글 시트 생성"
        elif write_mode == WRITE_MODE_OVERWRITE:
            detail_message = "기존 구글 시트 덮어쓰기"
        else:
            detail_message = "기존 구글 시트 이어쓰기"

        return saved_count, detail_message

    worksheet, created = get_or_create_excel_worksheet(workbook, category_name)
    saved_count = append_products_to_excel_sheet(worksheet, products, write_mode=write_mode)
    save_excel_workbook(workbook, excel_path)

    if created:
        detail_message = "새 엑셀 시트 생성"
    elif write_mode == WRITE_MODE_OVERWRITE:
        detail_message = "기존 엑셀 시트 덮어쓰기"
    else:
        detail_message = "기존 엑셀 시트 이어쓰기"

    return saved_count, detail_message


def run_scraping(
    brand_name: str,
    scraper_key: str,
    config: dict,
    write_mode: str,
    selected_categories: list[str],
    storage_target: str,
) -> None:
    driver = None
    spreadsheet = None
    workbook = None
    excel_path = None

    try:
        config["project_root"] = str(PROJECT_ROOT)
        scraper_cls = get_scraper_class(scraper_key)
        if getattr(scraper_cls, "requires_driver", True):
            driver = build_driver(config)

        scraper = scraper_cls(driver, config)

        if storage_target == STORAGE_TARGET_GOOGLE_SHEETS:
            google_sheets_config = config["google_sheets"]
            spreadsheet = get_spreadsheet(
                google_sheets_config["service_account_file"],
                google_sheets_config["spreadsheet_name"],
            )
        else:
            excel_path = get_excel_output_path(brand_name)
            workbook = get_or_create_excel_workbook(excel_path)

        categories_to_process = [
            (category_name, url)
            for category_name, url in config["categories"].items()
            if category_name in selected_categories
        ]

        progress_bar = st.progress(0.0, text="크롤링 준비 중")
        status_container = st.container()
        result_container = st.container()
        category_results = []
        inter_category_delay_sec = float(config.get("scraping_settings", {}).get("inter_category_delay_sec", 0))

        for index, (category_name, url) in enumerate(categories_to_process, start=1):
            progress_ratio = index / len(categories_to_process)
            progress_bar.progress(
                progress_ratio,
                text=f"{index}/{len(categories_to_process)} {category_name} 처리 중",
            )

            try:
                with status_container:
                    st.info(f"{category_name} 수집 중")

                products = scraper.parse_category(category_name, url)

                saved_count, detail_message = save_products(
                    storage_target=storage_target,
                    brand_name=brand_name,
                    category_name=category_name,
                    write_mode=write_mode,
                    spreadsheet=spreadsheet,
                    workbook=workbook,
                    excel_path=excel_path,
                    products=products,
                )

                scraping_settings = config.get("scraping_settings", {})
                if scraping_settings.get("fetch_detail", False) and products:
                    detail_status = status_container.empty()
                    checkpoint_warnings: list[str] = []

                    # APPEND 모드: 이전 실행에서 이미 상세정보가 있는 상품은 기존 데이터를
                    # 복원 후 건너뜀. OVERWRITE 모드는 항상 전체 재수집.
                    if write_mode == WRITE_MODE_APPEND and storage_target == STORAGE_TARGET_EXCEL:
                        existing = _load_existing_details(excel_path, category_name)
                        if existing:
                            for p in products:
                                if p.get("reference") in existing:
                                    p.update(existing[p["reference"]])
                                    p["_detail_done"] = True
                            skip_count = sum(1 for p in products if p.get("_detail_done"))
                            if skip_count:
                                detail_status.caption(f"이미 수집된 {skip_count}건 건너뜁니다...")

                    def _on_detail_progress(current: int, total: int, name: str) -> None:
                        detail_status.caption(f"상세정보 수집 중: {current}/{total} — {name[:40]}")

                    def _on_checkpoint(current_products: list[dict]) -> None:
                        try:
                            save_products(
                                storage_target=storage_target,
                                brand_name=brand_name,
                                category_name=category_name,
                                write_mode=WRITE_MODE_OVERWRITE,
                                spreadsheet=spreadsheet,
                                workbook=workbook,
                                excel_path=excel_path,
                                products=current_products,
                            )
                        except PermissionError as exc:
                            checkpoint_warnings.append(str(exc))

                    products, enrich_fail = scraper.enrich_with_details(
                        products,
                        on_progress=_on_detail_progress,
                        on_checkpoint=_on_checkpoint,
                    )
                    detail_status.empty()

                    saved_count, detail_message = save_products(
                        storage_target=storage_target,
                        brand_name=brand_name,
                        category_name=category_name,
                        write_mode=WRITE_MODE_OVERWRITE,
                        spreadsheet=spreadsheet,
                        workbook=workbook,
                        excel_path=excel_path,
                        products=products,
                    )
                    if enrich_fail > 0:
                        detail_message += f" (상세정보 실패 {enrich_fail}건 — tmp_debug 폴더 확인)"
                    for warning in checkpoint_warnings:
                        with result_container:
                            st.warning(warning)

                category_results.append(
                    {
                        "category": category_name,
                        "status": "success",
                        "saved_count": saved_count,
                        "detail": detail_message,
                    }
                )
            except Exception as exc:
                category_results.append(
                    {
                        "category": category_name,
                        "status": "error",
                        "saved_count": 0,
                        "detail": str(exc),
                    }
                )

            if inter_category_delay_sec > 0 and index < len(categories_to_process):
                actual_delay = inter_category_delay_sec * random.uniform(0.8, 1.5)
                with status_container:
                    st.caption(f"다음 카테고리를 위해 {actual_delay:.1f}초간 대기 중...")
                time.sleep(actual_delay)

        progress_bar.progress(1.0, text="크롤링 완료")

        success_count = sum(1 for result in category_results if result["status"] == "success")
        error_count = len(category_results) - success_count

        with result_container:
            if error_count == 0:
                st.success(f"{brand_name} 전체 카테고리 수집이 끝났습니다. 성공 {success_count}건")
            else:
                st.warning(
                    f"{brand_name} 수집이 완료되었습니다. 성공 {success_count}건, 실패 {error_count}건"
                )

            for result in category_results:
                if result["status"] == "success":
                    st.success(
                        f"{result['category']} 완료: {result['saved_count']}건 저장 ({result['detail']})"
                    )
                else:
                    st.error(f"{result['category']} 실패: {result['detail']}")

            if storage_target == STORAGE_TARGET_EXCEL and excel_path is not None:
                st.info(f"엑셀 저장 위치: {excel_path} ({EXCEL_OUTPUT_FOLDER_NAME} 폴더)")

    finally:
        if driver is not None:
            driver.quit()


# ── 재고 매장 확인 ───────────────────────────────────────────────────────────

def run_inventory_check(
    excel_path: Path,
    selected_sheets: list[str],
    delay_sec: float,
    config: dict,
    brand_id: str,
) -> None:
    from utils.stock_excel import get_stock_excel_path, load_skus_from_main_excel, load_processed_skus, save_stock_results

    if brand_id == "lv":
        from utils.lv_stock_api import fetch_stores_with_stock_via_driver
        needs_browser = True
        preflight_hint = (
            "LV는 Akamai 우회를 위해 브라우저 쿠키(_abck)가 필요합니다.\n"
            "브라우저 창에 CAPTCHA가 표시됐다면 해결 후 재시도하세요."
        )
    elif brand_id == "dior":
        from utils.dior_stock_api import fetch_stores_with_stock_via_driver
        needs_browser = False
        preflight_hint = "네트워크 연결과 Dior API 엔드포인트 상태를 확인하세요."
    else:
        st.error(f"재고 확인이 지원되지 않는 브랜드입니다: {brand_id}")
        return

    try:
        tasks = load_skus_from_main_excel(excel_path, selected_sheets)
    except PermissionError:
        st.error(f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {excel_path.name}")
        return

    if not tasks:
        st.warning("선택한 시트에 레퍼런스가 있는 상품이 없습니다.")
        return

    stock_path = get_stock_excel_path(excel_path)
    checkpoint_interval = int(config.get("scraping_settings", {}).get("detail_checkpoint_interval", 10))

    # 이미 처리된 SKU는 건너뜀 (IP 밴·오류 후 재시작 시 이어서 진행)
    processed_skus = load_processed_skus(stock_path)
    if processed_skus:
        original_count = len(tasks)
        tasks = [t for t in tasks if t["reference"] not in processed_skus]
        skipped = original_count - len(tasks)
        if skipped:
            st.info(f"이미 처리된 {skipped}건을 건너뜁니다. 남은 작업: {len(tasks)}건")

    if not tasks:
        st.success("모든 상품의 재고 정보가 이미 수집됐습니다.")
        return

    total = len(tasks)
    progress_bar = st.progress(0.0, text="초기화 중...")
    status = st.empty()

    driver = None
    results: list[dict] = []
    success_count = 0
    fail_count = 0

    try:
        if needs_browser:
            from selenium.webdriver.support.ui import WebDriverWait
            from selenium.webdriver.common.by import By

            progress_bar.progress(0.0, text="브라우저 세션 초기화 중...")
            driver = build_driver(config)
            driver.set_script_timeout(30)

            # 홈이 아닌 실제 상품 페이지 방문 — Akamai _abck 쿠키가 상품 페이지 수준으로 세팅돼야 API 통과
            warmup_url = tasks[0].get("url") or "https://kr.louisvuitton.com/kor-kr/homepage"
            driver.get(warmup_url)
            try:
                WebDriverWait(driver, 20).until(
                    lambda d: (
                        d.find_elements(By.CSS_SELECTOR, "script#__NEXT_DATA__")
                        or d.find_elements(By.CSS_SELECTOR, "p.lv-product__description, header")
                    )
                )
            except Exception:
                pass
            time.sleep(random.uniform(6, 9))

        # ── Pre-flight: 첫 SKU로 API 연결 확인 — 실패 시 즉시 중단 ───────────
        first = tasks[0]
        progress_bar.progress(0.0, text="API 연결 확인 중...")
        status.caption(f"API 사전 확인: {first['reference']} (전체 {total}건)")

        try:
            stores = fetch_stores_with_stock_via_driver(driver, first["reference"])
        except Exception as exc:
            st.error(
                f"**API 연결 실패 — 전체 {total}건 작업을 중단합니다.**\n\n"
                f"오류:\n```\n{exc}\n```\n\n"
                f"힌트: {preflight_hint}"
            )
            return

        results.append({**first, "stores": stores})
        success_count += 1
        progress_bar.progress(1 / total, text=f"1/{total} 처리 중")

        # ── 본 루프 (tasks[1:] — pre-flight에서 tasks[0] 처리 완료) ──────────
        for i, item in enumerate(tasks[1:], start=1):
            time.sleep(delay_sec)
            status.caption(f"{item['category']} — {item['reference']} ({i + 1}/{total})")

            try:
                stores = fetch_stores_with_stock_via_driver(driver, item["reference"])
                results.append({**item, "stores": stores})
                success_count += 1
            except Exception as exc:
                results.append({**item, "stores": [], "error": str(exc)})
                fail_count += 1

            progress_bar.progress((i + 1) / total, text=f"{i + 1}/{total} 처리 중")

            if (i + 1) % checkpoint_interval == 0:
                try:
                    save_stock_results(stock_path, results)
                except PermissionError:
                    pass

    finally:
        if driver:
            driver.quit()

    try:
        save_stock_results(stock_path, results)
    except PermissionError as exc:
        st.error(str(exc))
        return

    progress_bar.progress(1.0, text="완료")
    status.empty()

    if fail_count == 0:
        st.success(f"완료: {success_count}개 처리. 저장 위치: {stock_path}")
    else:
        sample_errors = [r["error"] for r in results if r.get("error")][:3]
        error_preview = "\n".join(f"• {e}" for e in sample_errors)
        st.warning(
            f"완료: 성공 {success_count}개, 실패 {fail_count}개. 저장 위치: {stock_path}\n\n"
            f"오류 샘플 (최대 3건):\n{error_preview}"
        )


# ── UI ───────────────────────────────────────────────────────────────────────

def _scraping_mode_ui(brand_summaries: list) -> None:
    brand_by_id = {brand.brand_id: brand for brand in brand_summaries}
    selected_brand_id = st.radio(
        "브랜드 선택",
        [brand.brand_id for brand in brand_summaries],
        format_func=lambda brand_id: brand_by_id[brand_id].display_name,
        horizontal=True,
    )
    selected_brand = brand_by_id[selected_brand_id]

    storage_target = st.radio(
        "저장 대상",
        [STORAGE_TARGET_GOOGLE_SHEETS, STORAGE_TARGET_EXCEL],
        format_func=lambda target: "Google Sheets" if target == STORAGE_TARGET_GOOGLE_SHEETS else "Excel",
        horizontal=True,
    )
    write_mode = st.radio(
        "저장 방식",
        [WRITE_MODE_OVERWRITE, WRITE_MODE_APPEND],
        format_func=lambda mode: "덮어쓰기" if mode == WRITE_MODE_OVERWRITE else "이어쓰기",
        horizontal=True,
    )

    try:
        config = load_brand_config(
            selected_brand.config_path,
            project_root=PROJECT_ROOT,
            validate_credentials=(storage_target == STORAGE_TARGET_GOOGLE_SHEETS),
        )
    except ConfigError as exc:
        st.error(f"설정 파일을 불러오지 못했습니다: {exc}")
        st.stop()

    category_names = list(config["categories"].keys())
    selected_categories = st.multiselect(
        "수집할 카테고리",
        category_names,
        default=category_names,
        help="선택한 카테고리만 실행합니다.",
    )

    if storage_target == STORAGE_TARGET_EXCEL:
        excel_path = get_excel_output_path(selected_brand.display_name)
        st.caption(f"엑셀 파일: {excel_path}")

    # 세부 옵션: config를 직접 수정하지 않고 실행 시점에 오버라이드 (기본값 모두 켜짐).
    # 이미지 다운로드는 상세조회에, 이미지 처리는 다운로드에 의존한다.
    with st.expander("세부 옵션", expanded=False):
        fetch_detail = st.checkbox(
            "상세 정보 조회 (색상·소재·사이즈·설명·이미지)",
            value=True,
            help="상품 상세 페이지를 방문해 추가 정보를 수집합니다. 끄면 목록 정보만 저장합니다.",
        )
        download_images = st.checkbox(
            "이미지 다운로드",
            value=True,
            disabled=not fetch_detail,
            help="상세 조회에서 수집한 이미지를 로컬에 저장합니다.",
        )
        process_images = st.checkbox(
            "이미지 처리 (배경 제거·리사이즈)",
            value=True,
            disabled=not (fetch_detail and download_images),
            help="다운로드한 이미지를 AI로 재생성/처리합니다.",
        )

    if not selected_categories:
        st.warning("최소 1개 이상의 카테고리를 선택해야 합니다.")

    if st.button("크롤링 시작", type="primary"):
        if not selected_categories:
            st.stop()
        # 비활성(disabled) 체크박스는 기본값 True를 반환하므로 의존관계를 AND로 반영
        config["scraping_settings"]["fetch_detail"] = fetch_detail
        config["scraping_settings"]["download_images"] = fetch_detail and download_images
        config["scraping_settings"]["process_images"] = fetch_detail and download_images and process_images
        st.info(f"{selected_brand.display_name} 수집을 시작합니다.")
        try:
            run_scraping(
                brand_name=selected_brand.display_name,
                scraper_key=selected_brand.scraper_key,
                config=config,
                write_mode=write_mode,
                selected_categories=selected_categories,
                storage_target=storage_target,
            )
        except Exception as exc:
            st.exception(exc)


def _inventory_mode_ui(brand_summaries: list) -> None:
    from openpyxl import load_workbook

    eligible_brands = [b for b in brand_summaries if b.scraper_key in STOCK_CHECK_SUPPORTED_BRANDS]

    if not eligible_brands:
        st.info("현재 재고 확인을 지원하는 브랜드가 없습니다.")
        return

    brand_by_id = {b.brand_id: b for b in eligible_brands}
    selected_id = st.radio(
        "브랜드 선택",
        [b.brand_id for b in eligible_brands],
        format_func=lambda bid: brand_by_id[bid].display_name,
        horizontal=True,
    )
    selected_brand = brand_by_id[selected_id]
    excel_path = get_excel_output_path(selected_brand.display_name)

    if not excel_path.exists():
        st.warning("엑셀 파일이 없습니다. 먼저 '상품 정보 수집'을 실행하세요.")
        st.caption(f"예상 경로: {excel_path}")
        return

    wb = load_workbook(excel_path, read_only=True)
    sheet_names = wb.sheetnames
    wb.close()

    from utils.stock_excel import get_stock_excel_path
    stock_path = get_stock_excel_path(excel_path)
    st.caption(f"상품 파일: {excel_path}")
    if stock_path.exists():
        st.caption(f"재고 저장: {stock_path}  (기존 파일에 업데이트)")
    else:
        st.caption(f"재고 저장: {stock_path}  (파일 없음 — 실행 시 자동 생성)")

    selected_sheets = st.multiselect(
        "확인할 카테고리 (시트)",
        sheet_names,
        default=list(sheet_names),
    )
    delay_sec = st.slider(
        "요청 간격 (초)",
        min_value=0.5, max_value=5.0, value=1.0, step=0.5,
        help="간격이 짧을수록 빠르지만 API 차단 위험이 있습니다.",
    )

    if not selected_sheets:
        st.warning("최소 1개 이상의 카테고리를 선택해야 합니다.")

    try:
        config = load_brand_config(selected_brand.config_path, project_root=PROJECT_ROOT, validate_credentials=False)
    except ConfigError as exc:
        st.error(f"설정 파일을 불러오지 못했습니다: {exc}")
        return

    if st.button("재고 확인 시작", type="primary", disabled=not selected_sheets):
        run_inventory_check(excel_path, selected_sheets, delay_sec, config, selected_brand.scraper_key)


def main() -> None:
    st.title("멀티 브랜드 상품 크롤러")

    try:
        brand_summaries = discover_brand_configs(CONFIG_DIR, PROJECT_ROOT)
    except ConfigError as exc:
        st.error(f"브랜드 설정을 불러오지 못했습니다: {exc}")
        st.stop()

    mode = st.radio(
        "실행 모드",
        ["상품 정보 수집", "재고 매장 확인"],
        horizontal=True,
    )
    st.divider()

    if mode == "재고 매장 확인":
        _inventory_mode_ui(brand_summaries)
    else:
        _scraping_mode_ui(brand_summaries)


if __name__ == "__main__":
    main()

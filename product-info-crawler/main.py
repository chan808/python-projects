from __future__ import annotations

import copy
from pathlib import Path

import streamlit as st

from crawler_core import ExcelProductStore, GoogleSheetsProductStore, WriteMode
from crawler_core.capabilities import inventory_brand_ids
from crawler_core.checkpoints import CheckpointStore
from crawler_core.inventory_runner import InventoryRequest, InventoryRunner, load_inventory_tasks
from crawler_core.logging_utils import configure_logging
from crawler_core.run_types import CrawlEvent, CrawlRequest, EventKind
from crawler_core.runner import CrawlRunner
from crawler_core.store_adapters import CategoryPrefixStore
from crawler_core.storage import sanitize_excel_sheet_name
from utils.config_loader import (
    ConfigError,
    discover_brand_configs_with_errors,
    load_brand_config,
)
from utils.excel_helper import get_excel_output_path
from utils.lv_catalog import official_store_url


PROJECT_ROOT = Path(__file__).resolve().parent
CONFIG_DIR = PROJECT_ROOT / "config"
STATE_ROOT = PROJECT_ROOT / ".crawler_state"
CHECKPOINT_ROOT = STATE_ROOT / "checkpoints"
STORAGE_TARGET_EXCEL = "excel"
STORAGE_TARGET_GOOGLE_SHEETS = "google_sheets"


WRITE_MODE_LABELS = {
    WriteMode.UPSERT: "안전 업데이트 (추천)",
    WriteMode.OVERWRITE: "현재 수집 결과로 완전 교체",
    WriteMode.APPEND: "기존 행 아래에 그대로 추가",
}


def _select_all_categories(state_key: str, category_names: list[str]) -> None:
    st.session_state[state_key] = list(category_names)


def _clear_all_categories(state_key: str) -> None:
    st.session_state[state_key] = []


def _build_product_store(storage_target: str, brand_name: str, config: dict):
    if storage_target == STORAGE_TARGET_EXCEL:
        return ExcelProductStore(get_excel_output_path(brand_name))

    google_config = config.get("google_sheets") or {}
    service_account = google_config.get("service_account_file")
    spreadsheet_name = google_config.get("spreadsheet_name")
    if not service_account or not spreadsheet_name:
        raise ConfigError("Google Sheets 저장 설정이 없습니다.")
    # Keep Google auth imports out of the Excel-only startup path.
    from utils.gsheet_helper import get_spreadsheet

    spreadsheet = get_spreadsheet(service_account, spreadsheet_name)
    return CategoryPrefixStore(GoogleSheetsProductStore(spreadsheet), brand_name)


def _create_event_handler(selected_categories: list[str], progress_bar, status_line):
    category_position = {name: index for index, name in enumerate(selected_categories)}
    total_categories = max(1, len(selected_categories))

    def handle(event: CrawlEvent) -> None:
        category_index = category_position.get(event.category, 0)
        if event.kind == EventKind.DETAIL_PROGRESS and event.total:
            category_fraction = min(1.0, event.current / event.total)
            progress = (category_index + category_fraction) / total_categories
            suffix = f" — {event.product_name[:45]}" if event.product_name else ""
            status_line.caption(f"{event.category}: {event.message}{suffix}")
        elif event.kind == EventKind.CATEGORY_STARTED:
            progress = category_index / total_categories
            status_line.info(event.message)
        elif event.kind in {
            EventKind.CATEGORY_COMPLETE,
            EventKind.CATEGORY_BLOCKED,
            EventKind.CATEGORY_FAILED,
        }:
            progress = (category_index + 1) / total_categories
            status_line.caption(event.message)
        else:
            progress = None
            if event.kind not in {EventKind.CHECKPOINT_SAVED, EventKind.RUN_COMPLETE}:
                status_line.caption(event.message)

        if progress is not None:
            progress_bar.progress(max(0.0, min(1.0, progress)))

    return handle


def _render_crawl_summary(summary) -> None:
    if summary.fatal_error:
        st.error(f"실행을 시작하지 못했습니다: {summary.fatal_error}")
        if summary.event_errors:
            st.caption("화면 업데이트 오류: " + " · ".join(summary.event_errors))
        return

    with st.container(horizontal=True, gap="medium"):
        st.metric("성공 카테고리", summary.success_count, width="content")
        st.metric("부분 완료", summary.partial_count, width="content")
        st.metric("보호 차단", summary.blocked_count, width="content")
        st.metric("실패", summary.failure_count, width="content")
        st.metric("이번 반영 상품", summary.saved_count, width="content")

    rows = []
    for result in summary.categories:
        status = {
            "success": "완료",
            "partial": "부분 완료",
            "blocked": "보호 차단",
            "error": "실패",
            "not_run": "미실행",
        }.get(
            result.status, result.status
        )
        notes = result.message
        if result.incomplete_detail_count:
            notes += f" · 상세 미완료 {result.incomplete_detail_count}건"
        if result.restored_from_checkpoint:
            notes += f" · 체크포인트 복구 {result.restored_from_checkpoint}건"
        if result.reused_from_export:
            notes += f" · 기존 상세 재사용 {result.reused_from_export}건"
        rows.append(
            {
                "카테고리": result.category,
                "상태": status,
                "목록": result.parsed_count,
                "반영": result.saved_count,
                "설명": notes,
            }
        )
    if rows:
        st.dataframe(rows, width="stretch", hide_index=True)

    protected = [result for result in summary.categories if result.status == "blocked"]
    if protected:
        st.warning(
            "기존 정상 데이터를 보호하기 위해 일부 완전 교체를 중단했습니다. "
            "스크롤·상세 수집 미완료 또는 이전 대비 상품 수 급감 원인을 확인하세요."
        )

    details = [
        (result.category, result.quality_messages + result.warnings + result.errors)
        for result in summary.categories
        if result.quality_messages or result.warnings or result.errors
    ]
    if details:
        with st.expander("경고와 진단 상세"):
            for category, messages in details:
                st.markdown(f"**{category}**")
                for message in dict.fromkeys(message for message in messages if message):
                    st.write(f"- {message}")

    if summary.event_errors:
        st.warning(
            "수집·저장은 계속됐지만 일부 화면 업데이트가 실패했습니다. "
            "필요하면 앱을 새로고침해 결과 파일을 확인하세요."
        )
        with st.expander("화면 업데이트 오류"):
            for message in summary.event_errors:
                st.write(f"- {message}")

    detail_failure_count = sum(
        result.incomplete_detail_count for result in summary.categories
    )
    if (
        summary.failure_count == 0
        and summary.blocked_count == 0
        and summary.partial_count == 0
        and detail_failure_count == 0
    ):
        st.success(f"수집과 안전 저장이 완료되었습니다: {summary.output_location}")
    elif summary.success_count or summary.partial_count:
        st.warning(f"일부 작업만 완료되었습니다: {summary.output_location}")


def _render_download(path: Path, *, label: str, key: str) -> None:
    if not path.exists():
        return
    try:
        data = path.read_bytes()
    except OSError:
        return
    st.download_button(
        label,
        data=data,
        file_name=path.name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key=key,
    )


def _crawl_progress_fraction(summary) -> float:
    """Return outcome progress, not merely the fraction of attempted categories."""
    categories = list(summary.categories)
    if not categories:
        return 0.0
    completed = sum(
        result.status in {"success", "partial"} for result in categories
    )
    fraction = completed / len(categories)
    if summary.fatal_error:
        return min(0.99, fraction)
    return fraction


def _crawl_wrote_output(summary) -> bool:
    return any(
        result.status in {"success", "partial"} and result.saved_count > 0
        for result in summary.categories
    )


def _finalize_crawl_ui(
    summary,
    progress_bar,
    status_line,
    *,
    storage_target: str,
    selected_brand_id: str,
) -> None:
    progress_bar.progress(_crawl_progress_fraction(summary))
    status_line.empty()
    _render_crawl_summary(summary)

    if storage_target != STORAGE_TARGET_EXCEL or not _crawl_wrote_output(summary):
        return
    complete = (
        not summary.fatal_error
        and summary.blocked_count == 0
        and summary.failure_count == 0
        and summary.partial_count == 0
    )
    _render_download(
        Path(summary.output_location),
        label=(
            "완성된 Excel 다운로드"
            if complete
            else "이번 실행에서 부분 저장된 Excel 다운로드"
        ),
        key=f"download_crawl_{selected_brand_id}",
    )


def _inventory_progress_fraction(summary) -> float:
    remaining_count = max(0, summary.total_count - summary.skipped_count)
    if remaining_count == 0:
        return 0.0 if summary.fatal_error else 1.0
    # A saved error row is useful for retry, but is not a successful inventory
    # lookup. Also do not count successful lookups that never reached disk.
    completed_success_count = min(summary.success_count, summary.persisted_count)
    fraction = min(1.0, completed_success_count / remaining_count)
    if summary.fatal_error:
        return min(0.99, fraction)
    return fraction


def _finalize_inventory_ui(summary, progress_bar, status_line, *, selected_id: str) -> None:
    progress_bar.progress(_inventory_progress_fraction(summary))
    status_line.empty()

    if summary.fatal_error:
        st.error(f"작업이 완전히 끝나지 않았습니다: {summary.fatal_error}")
    with st.container(horizontal=True, gap="medium"):
        st.metric("대상", summary.total_count, width="content")
        st.metric("기존 완료 건너뜀", summary.skipped_count, width="content")
        st.metric("조회 성공", summary.success_count, width="content")
        st.metric("조회 실패", summary.failure_count, width="content")
        st.metric("파일 반영", summary.persisted_count, width="content")
    if summary.failure_count:
        st.warning("오류 상품은 다음 '이어서' 실행에서 자동으로 재시도됩니다.")
        with st.expander("오류 예시"):
            for error in summary.sample_errors:
                st.write(f"- {error}")
    elif not summary.fatal_error:
        st.success(f"재고 확인이 완료되었습니다: {summary.output_path}")

    # persisted_count is advanced only after a successful save in this run.
    # An older file at the same path must not be offered as the new result.
    if summary.persisted_count > 0:
        remaining_count = max(0, summary.total_count - summary.skipped_count)
        complete = (
            not summary.fatal_error
            and summary.failure_count == 0
            and summary.persisted_count >= remaining_count
        )
        _render_download(
            summary.output_path,
            label=(
                "이번 실행 재고 Excel 다운로드"
                if complete
                else "이번 실행에서 부분 저장된 재고 Excel 다운로드"
            ),
            key=f"download_stock_{selected_id}",
        )
    if summary.event_errors:
        st.caption("화면 업데이트 오류: " + " · ".join(summary.event_errors))


def _import_lv_pages(config, selected_categories, output_path):
    from crawler_core.lv_catalog_import import read_selected_catalogs

    with st.expander("저장한 루이비통 카테고리 페이지로 재고 조사 준비"):
        st.write("선택한 카테고리에서 필요한 상품을 화면에 불러온 뒤 Ctrl+S로 저장한 파일을 선택하세요. "
                 "파일의 원본 주소를 확인하고, 페이지에 담긴 상품만 재고 조사 대상으로 준비합니다.")
        uploads = st.file_uploader("카테고리 페이지", type=["html", "htm", "mhtml", "mht"],
                                   accept_multiple_files=True, key="lv_saved_catalogs")
        if not st.button("상품 Excel에 반영", disabled=not (uploads and selected_categories)):
            return
        batch = {}
        st.session_state["lv_inventory_batch"] = batch
        try:
            grouped = read_selected_catalogs(((f.name, f.getvalue()) for f in uploads),
                                             selected_categories, config)
            store = ExcelProductStore(output_path)
            for name, rows in grouped.items():
                store.save_category(name, rows, WriteMode.UPSERT)
                references = {row["reference"] for row in rows if row["reference"]}
                batch[sanitize_excel_sheet_name(name)] = references
                st.write(f"{name} · 읽은 상품 {len(rows)}개 · 조회할 품번 {len(references)}개")
        except Exception as exc:
            st.error(f"페이지 반영을 중단했습니다. {exc}")
            return
        missing = [name for name in selected_categories if name not in grouped]
        if missing:
            st.caption("입력 파일이 없는 카테고리 · " + ", ".join(missing))
        st.success("상품 Excel에 반영했습니다. ‘매장 재고 확인’에서 루이비통과 ‘방금 수집한 상품’을 선택하세요.")
        _render_download(output_path, label="상품 Excel 다운로드", key="download_lv_import")


def _scraping_mode_ui(brand_summaries: list) -> None:
    st.subheader("상품 정보 수집")
    st.caption("목록과 상세정보를 수집하고, 선택한 저장소의 기존 데이터를 안전하게 갱신합니다.")

    brand_by_id = {brand.brand_id: brand for brand in brand_summaries}
    top_left, top_right = st.columns(2)
    with top_left:
        selected_brand_id = st.selectbox(
            "브랜드",
            list(brand_by_id),
            format_func=lambda brand_id: brand_by_id[brand_id].display_name,
        )
    with top_right:
        storage_target = st.radio(
            "저장 위치",
            [STORAGE_TARGET_EXCEL, STORAGE_TARGET_GOOGLE_SHEETS],
            format_func=lambda target: "Excel" if target == STORAGE_TARGET_EXCEL else "Google Sheets",
            horizontal=True,
        )

    selected_brand = brand_by_id[selected_brand_id]
    try:
        config = load_brand_config(
            selected_brand.config_path,
            project_root=PROJECT_ROOT,
            validate_credentials=(storage_target == STORAGE_TARGET_GOOGLE_SHEETS),
        )
    except ConfigError as exc:
        st.error(f"브랜드 설정을 사용할 수 없습니다: {exc}")
        return

    config["project_root"] = str(PROJECT_ROOT)
    category_names = list(config["categories"])
    output_path = (
        get_excel_output_path(selected_brand.display_name)
        if storage_target == STORAGE_TARGET_EXCEL
        else None
    )

    summary_columns = st.columns(3)
    summary_columns[0].metric("카테고리", len(category_names))
    summary_columns[1].metric(
        "기본 상세 수집",
        "사용" if (config.get("scraping_settings") or {}).get("fetch_detail", True) else "미사용",
    )
    summary_columns[2].metric("중단 복구", "자동")

    if storage_target == STORAGE_TARGET_EXCEL:
        st.caption(f"저장 파일: {output_path}")
    else:
        spreadsheet_name = (config.get("google_sheets") or {}).get("spreadsheet_name")
        if spreadsheet_name:
            st.caption(f"저장 문서: {spreadsheet_name}")
        st.warning(
            "Google Sheets는 원격 서비스 특성상 Excel처럼 원자적으로 교체하거나 "
            "로컬 백업을 남길 수 없습니다. 평소에는 '안전 업데이트'를 사용하세요."
        )

    write_mode = st.selectbox(
        "저장 방식",
        [WriteMode.UPSERT, WriteMode.OVERWRITE, WriteMode.APPEND],
        format_func=lambda mode: WRITE_MODE_LABELS[mode],
        help=(
            "안전 업데이트는 레퍼런스(없으면 URL)가 같은 행을 갱신하고, 이번 수집에서 "
            "보이지 않은 기존 상품은 보존합니다."
        ),
    )
    if write_mode == WriteMode.UPSERT:
        st.info("기존 상품은 갱신하고 누락된 기존 행은 보존합니다. 일상적인 실행에 권장합니다.")
    elif write_mode == WriteMode.OVERWRITE:
        st.warning(
            "완전 교체는 이번에 수집되지 않은 기존 상품을 삭제합니다. 상품 수 급감, "
            "구성 급변 또는 스크롤 미완료가 감지되면 기본적으로 저장을 차단합니다."
        )
    else:
        st.warning("같은 상품도 새 행으로 추가됩니다. 중복 행이 필요한 경우에만 사용하세요.")

    allow_unsafe_overwrite = False
    if write_mode == WriteMode.OVERWRITE:
        allow_unsafe_overwrite = st.checkbox(
            "상품 급감·구성 급변·스크롤 경고가 있어도 완전 교체 허용",
            value=False,
            key=f"allow_unsafe_overwrite_{storage_target}_{selected_brand_id}",
            help=(
                "빈 결과·필수값 오류·중복 상품·상세 수집 미완료는 해제할 수 없습니다. "
                + (
                    "Excel은 교체 전 백업을 남깁니다."
                    if storage_target == STORAGE_TARGET_EXCEL
                    else "Google Sheets는 로컬 백업을 남기지 않습니다."
                )
            ),
        )

    state_key = f"crawl_categories_{selected_brand_id}"
    current_selection = st.session_state.get(state_key)
    if current_selection is None or any(name not in category_names for name in current_selection):
        st.session_state[state_key] = list(category_names)

    with st.container(horizontal=True, vertical_alignment="center"):
        st.markdown("**수집할 카테고리**", width="content")
        st.button(
            "전체",
            key=f"select_all_{selected_brand_id}",
            on_click=_select_all_categories,
            args=(state_key, category_names),
        )
        st.button(
            "해제",
            key=f"clear_all_{selected_brand_id}",
            on_click=_clear_all_categories,
            args=(state_key,),
        )
    selected_categories = st.multiselect(
        "카테고리 선택",
        category_names,
        key=state_key,
        label_visibility="collapsed",
    )
    if selected_brand_id == "lv" and storage_target == STORAGE_TARGET_EXCEL:
        _import_lv_pages(config, selected_categories, output_path)

    scraping_settings = config.get("scraping_settings") or {}
    with st.expander("상세 수집과 이미지 옵션", expanded=False):
        fetch_detail = st.checkbox(
            "상세정보 수집",
            value=bool(scraping_settings.get("fetch_detail", True)),
            key=f"fetch_detail_{selected_brand_id}",
            help="색상·소재·사이즈·설명과 이미지 URL을 상세 페이지에서 보완합니다.",
        )
        option_left, option_right = st.columns(2)
        with option_left:
            resume_details = st.checkbox(
                "중단된 상세 수집 이어서",
                value=True,
                key=f"resume_details_{selected_brand_id}",
                disabled=not fetch_detail,
            )
            reuse_exported_details = st.checkbox(
                "기존 저장 데이터의 상세정보 재사용",
                value=True,
                key=f"reuse_exported_details_{storage_target}_{selected_brand_id}",
                disabled=not fetch_detail,
                help=(
                    "현재 선택한 Excel 또는 Google Sheets에 이미 설명·소재·사이즈가 있는 "
                    "동일 상품은 다시 방문하지 않습니다."
                ),
            )
        with option_right:
            download_images = st.checkbox(
                "상품 이미지 다운로드",
                value=False,
                key=f"download_images_{selected_brand_id}",
                disabled=not fetch_detail,
            )
            process_images = st.checkbox(
                "배경 제거 및 1000×1000 처리",
                value=False,
                key=f"process_images_{selected_brand_id}",
                disabled=not (fetch_detail and download_images),
            )
        if download_images:
            image_root = get_excel_output_path("_").parent.parent / "Brand_Product_Images"
            st.caption(
                "이미지는 상품 수에 따라 실행 시간과 디스크 사용량이 크게 늘어납니다. "
                f"저장 위치: {image_root}"
            )

    checkpoints = [
        checkpoint
        for checkpoint in CheckpointStore(CHECKPOINT_ROOT).list_checkpoints()
        if checkpoint.brand_id == selected_brand_id
        and checkpoint.category_name in selected_categories
    ]
    if checkpoints and fetch_detail and resume_details:
        st.info(f"선택한 범위에서 중단 복구 지점 {len(checkpoints)}개를 발견했습니다.")

    if not selected_categories:
        st.warning("수집할 카테고리를 하나 이상 선택하세요.")

    start = st.button(
        "안전하게 크롤링 시작",
        type="primary",
        disabled=not selected_categories,
    )
    if not start:
        return

    run_config = copy.deepcopy(config)
    run_settings = run_config.setdefault("scraping_settings", {})
    run_settings["fetch_detail"] = bool(fetch_detail)
    run_settings["download_images"] = bool(fetch_detail and download_images)
    run_settings["process_images"] = bool(fetch_detail and download_images and process_images)

    try:
        product_store = _build_product_store(
            storage_target,
            selected_brand.display_name,
            run_config,
        )
    except Exception as exc:
        st.error(f"저장 위치를 준비하지 못했습니다: {exc}")
        return

    progress_bar = st.progress(0.0)
    status_line = st.empty()
    runner = CrawlRunner(CheckpointStore(CHECKPOINT_ROOT))
    request = CrawlRequest(
        brand_id=selected_brand.brand_id,
        brand_name=selected_brand.display_name,
        scraper_key=selected_brand.scraper_key,
        config=run_config,
        selected_categories=list(selected_categories),
        write_mode=write_mode.value,
        resume_details=bool(fetch_detail and resume_details),
        reuse_exported_details=bool(fetch_detail and reuse_exported_details),
        allow_unsafe_overwrite=allow_unsafe_overwrite,
    )
    summary = runner.run(
        request,
        product_store,
        _create_event_handler(selected_categories, progress_bar, status_line),
    )
    if selected_brand_id == "lv" and storage_target == STORAGE_TARGET_EXCEL:
        st.session_state["lv_inventory_batch"] = {
            sanitize_excel_sheet_name(result.category): set(result.collected_references)
            for result in summary.categories if result.saved_successfully
        }
    _finalize_crawl_ui(
        summary,
        progress_bar,
        status_line,
        storage_target=storage_target,
        selected_brand_id=selected_brand_id,
    )


def _inventory_mode_ui(brand_summaries: list) -> None:
    st.subheader("매장 재고 확인")

    eligible = [brand for brand in brand_summaries if brand.brand_id in inventory_brand_ids()]
    if not eligible:
        st.info("현재 재고 확인을 지원하는 브랜드가 없습니다.")
        return

    brand_by_id = {brand.brand_id: brand for brand in eligible}
    selected_id = st.selectbox(
        "브랜드",
        list(brand_by_id),
        format_func=lambda brand_id: brand_by_id[brand_id].display_name,
        index=list(brand_by_id).index("lv") if "lv_inventory_batch" in st.session_state and "lv" in brand_by_id else 0,
        key="inventory_brand",
    )
    brand = brand_by_id[selected_id]
    excel_path = get_excel_output_path(brand.display_name)
    if not excel_path.exists():
        st.warning("상품 Excel이 없습니다. 먼저 상품 정보 수집을 실행하세요.")
        if selected_id == "lv":
            st.caption("‘상품 정보 수집’에서 루이비통과 카테고리를 고르세요. 저장한 카테고리 페이지도 불러올 수 있습니다.")
        st.caption(f"예상 파일: {excel_path}")
        return

    from openpyxl import load_workbook

    try:
        workbook = load_workbook(excel_path, read_only=True)
        sheet_names = list(workbook.sheetnames)
        workbook.close()
    except Exception as exc:
        st.error(f"상품 Excel을 열지 못했습니다: {exc}")
        return

    references = None
    sheet_key = f"inventory_sheets_{selected_id}"
    if selected_id == "lv" and "lv_inventory_batch" in st.session_state:
        scope = st.radio("조회할 상품", ["방금 수집한 상품", "상품 Excel 전체"], horizontal=True)
        if scope == "방금 수집한 상품":
            references = st.session_state["lv_inventory_batch"]
            sheet_names = [sheet for sheet in sheet_names if sheet in references]
            sheet_key += "_batch"
    selected_sheets = st.multiselect(
        "확인할 카테고리",
        sheet_names,
        default=sheet_names,
        key=sheet_key,
    )
    if selected_id == "lv":
        st.caption("공식 상품 페이지에서 매장별 재고를 확인하고 조사표에 기록하세요.")
        if not st.button("조회 대상 미리보기", disabled=not selected_sheets):
            return
        try:
            tasks = load_inventory_tasks(excel_path, selected_sheets, selected_id, references)
        except Exception as exc:
            st.error(f"조회 대상을 읽지 못했습니다. {exc}")
            return
        st.caption(f"선택한 카테고리의 조사 대상 {len(tasks)}개")
        if tasks:
            st.dataframe([{"카테고리": task["category"], "품번": task["reference"], "상품명": task["name"],
                           "공식 상품 페이지": official_store_url(task["url"])} for task in tasks], hide_index=True,
                         column_config={"공식 상품 페이지": st.column_config.LinkColumn(display_text="상품 보기")})
            from utils.stock_excel import lv_inventory_checklist
            st.download_button("수동 재고 조사표 다운로드", lv_inventory_checklist(tasks),
                               file_name="루이비통_매장재고_조사표.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               on_click="ignore")
        return
    st.caption("재고는 계속 변하므로 기본값은 전체 새로 확인입니다. 오류 항목은 이어서 실행할 때 재시도합니다.")
    force_refresh = st.radio(
        "확인 방식",
        [True, False],
        format_func=lambda refresh: "전체 상품 새로 확인 (추천)" if refresh else "완료된 상품은 건너뛰고 이어서",
        horizontal=True,
    )
    delay_sec = st.slider(
        "상품 간 요청 간격",
        min_value=0.5,
        max_value=5.0,
        value=1.0,
        step=0.5,
        help="짧을수록 빠르지만 브랜드 API의 제한에 걸릴 가능성이 커집니다.",
    )
    st.caption(f"상품 파일: {excel_path}")

    if not selected_sheets:
        st.warning("카테고리를 하나 이상 선택하세요.")
    if not st.button(
        "재고 확인 시작",
        type="primary",
        disabled=not selected_sheets,
    ):
        return

    try:
        config = load_brand_config(brand.config_path, PROJECT_ROOT, validate_credentials=False)
    except ConfigError as exc:
        st.error(f"브랜드 설정을 불러오지 못했습니다: {exc}")
        return

    progress_bar = st.progress(0.0)
    status_line = st.empty()

    def handle_inventory_event(event: CrawlEvent) -> None:
        if event.total:
            progress_bar.progress(min(1.0, event.current / event.total))
        if event.kind != EventKind.CHECKPOINT_SAVED:
            status_line.caption(event.message)

    request = InventoryRequest(
        brand_id=selected_id,
        config=config,
        main_excel_path=excel_path,
        selected_sheets=list(selected_sheets),
        selected_references=references,
        delay_sec=delay_sec,
        force_refresh=force_refresh,
        checkpoint_interval=int((config.get("scraping_settings") or {}).get("detail_checkpoint_interval", 10)),
    )
    summary = InventoryRunner().run(request, handle_inventory_event)
    _finalize_inventory_ui(
        summary,
        progress_bar,
        status_line,
        selected_id=selected_id,
    )


def main() -> None:
    st.set_page_config(page_title="상품 정보 크롤러", page_icon="🧭", layout="centered")
    configure_logging(STATE_ROOT)

    st.title("상품 정보 크롤러")
    st.caption("브랜드별 수집 규칙을 이용해 상품 정보를 안전하게 갱신합니다.")

    brand_summaries, discovery_errors = discover_brand_configs_with_errors(CONFIG_DIR, PROJECT_ROOT)
    if not brand_summaries:
        st.error("사용할 수 있는 브랜드 설정이 없습니다.")
        if discovery_errors:
            for error in discovery_errors:
                st.write(f"- {error}")
        st.stop()

    checkpoint_count = len(CheckpointStore(CHECKPOINT_ROOT).list_checkpoints())
    overview = st.columns(3)
    overview[0].metric("사용 가능 브랜드", len(brand_summaries))
    overview[1].metric("중단 복구 지점", checkpoint_count)
    overview[2].metric("설정 오류", len(discovery_errors))

    if discovery_errors:
        with st.expander(f"사용하지 못한 브랜드 설정 {len(discovery_errors)}개"):
            for error in discovery_errors:
                st.write(f"- {error}")

    page = st.sidebar.radio("작업 선택", ["상품 정보 수집", "매장 재고 확인"])
    st.sidebar.caption(
        "Excel 기본 폴더\n\n"
        f"{get_excel_output_path('_').parent}"
    )

    if page == "매장 재고 확인":
        _inventory_mode_ui(brand_summaries)
    else:
        _scraping_mode_ui(brand_summaries)


if __name__ == "__main__":
    main()

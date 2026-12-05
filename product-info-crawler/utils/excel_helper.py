import ctypes
import os
import re
import tempfile
from pathlib import Path
from typing import Optional

from crawler_core.schema import SHEET_HEADERS, product_to_row, validate_headers

EXCEL_OUTPUT_FOLDER_NAME = "Brand_Product_Data"
WRITE_MODE_APPEND = "append"
WRITE_MODE_OVERWRITE = "overwrite"
INVALID_FILE_NAME_CHARS = r'[<>:"/\\|?*]'
WINDOWS_RESERVED_FILE_STEMS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def sanitize_excel_file_name(name: str) -> str:
    sanitized_name = re.sub(
        rf"{INVALID_FILE_NAME_CHARS}|[\x00-\x1f]",
        "_",
        str(name),
    ).strip().strip(".")
    sanitized_name = sanitized_name[:120].rstrip(" .") or "brand"
    if sanitized_name.split(".", 1)[0].upper() in WINDOWS_RESERVED_FILE_STEMS:
        sanitized_name = f"_{sanitized_name}"
    return sanitized_name


def sanitize_excel_sheet_name(name: str) -> str:
    sanitized_name = re.sub(r"[:\\/?*\[\]]", "_", name).strip()
    return sanitized_name[:31] or "Sheet1"


def _get_windows_known_folder_desktop() -> Optional[Path]:
    """Return Windows' redirected Desktop known folder when available."""

    if os.name != "nt":
        return None

    class _Guid(ctypes.Structure):
        _fields_ = (
            ("data1", ctypes.c_ulong),
            ("data2", ctypes.c_ushort),
            ("data3", ctypes.c_ushort),
            ("data4", ctypes.c_ubyte * 8),
        )

    folder_id_desktop = _Guid(
        0xB4BFCC3A,
        0xDB2C,
        0x424C,
        (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9, 0x9A, 0x87, 0xC6, 0x41),
    )
    desktop_pointer = ctypes.c_wchar_p()
    try:
        get_known_folder = ctypes.windll.shell32.SHGetKnownFolderPath
        get_known_folder.argtypes = (
            ctypes.POINTER(_Guid),
            ctypes.c_ulong,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_wchar_p),
        )
        get_known_folder.restype = ctypes.c_long
        result = get_known_folder(
            ctypes.byref(folder_id_desktop),
            0,
            None,
            ctypes.byref(desktop_pointer),
        )
        if result == 0 and desktop_pointer.value:
            return Path(desktop_pointer.value)
    except (AttributeError, OSError, ValueError):
        return None
    finally:
        if desktop_pointer:
            try:
                ctypes.windll.ole32.CoTaskMemFree(
                    ctypes.cast(desktop_pointer, ctypes.c_void_p)
                )
            except (AttributeError, OSError, ValueError):
                pass
    return None


def get_desktop_path() -> Path:
    """Resolve the user's actual Desktop, including OneDrive redirection."""

    return _get_windows_known_folder_desktop() or (Path.home() / "Desktop")


def get_excel_output_path(brand_name: str, desktop_dir: Optional[Path] = None) -> Path:
    desktop_path = desktop_dir or get_desktop_path()
    output_dir = desktop_path / EXCEL_OUTPUT_FOLDER_NAME
    safe_brand_name = sanitize_excel_file_name(brand_name)
    return output_dir / f"{safe_brand_name}.xlsx"


def get_or_create_excel_workbook(file_path: Path):
    from openpyxl import Workbook, load_workbook

    if file_path.exists():
        return load_workbook(file_path)

    return Workbook()


def _is_empty_default_sheet(workbook) -> bool:
    if len(workbook.sheetnames) != 1:
        return False

    worksheet = workbook.active
    return worksheet.title == "Sheet" and worksheet.max_row == 1 and worksheet["A1"].value is None


def get_or_create_excel_worksheet(workbook, sheet_name: str):
    sanitized_name = sanitize_excel_sheet_name(sheet_name)

    if sanitized_name in workbook.sheetnames:
        return workbook[sanitized_name], False

    if _is_empty_default_sheet(workbook):
        worksheet = workbook.active
        worksheet.title = sanitized_name
        return worksheet, True

    return workbook.create_sheet(title=sanitized_name), True


def ensure_excel_headers(worksheet) -> None:
    header_row = [cell.value for cell in worksheet[1]]
    if not any(value not in (None, "") for value in header_row):
        for column, header in enumerate(SHEET_HEADERS, start=1):
            worksheet.cell(1, column).value = header
        return
    validate_headers(header_row, location=worksheet.title)


def clear_excel_worksheet(worksheet) -> None:
    worksheet.delete_rows(1, worksheet.max_row)
    worksheet.append(list(SHEET_HEADERS))


def append_products_to_excel_sheet(
    worksheet,
    products: list[dict],
    write_mode: str = WRITE_MODE_APPEND,
) -> int:
    if write_mode == WRITE_MODE_OVERWRITE:
        clear_excel_worksheet(worksheet)
    else:
        ensure_excel_headers(worksheet)

    if not products:
        return 0

    start_row = worksheet.max_row if write_mode == WRITE_MODE_APPEND else 1
    for idx, product in enumerate(products, start=start_row):
        worksheet.append(product_to_row(product, idx))

    return len(products)


def save_excel_workbook(workbook, file_path: Path) -> None:
    file_path = Path(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    office_locks = (
        file_path.parent / f"~${file_path.name}",
        file_path.parent / f".~${file_path.name}",
    )
    if any(path.exists() for path in office_locks):
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {file_path.name}"
        )

    descriptor, raw_temp_path = tempfile.mkstemp(
        prefix=f".{file_path.stem}.",
        suffix=".tmp.xlsx",
        dir=file_path.parent,
    )
    os.close(descriptor)
    temp_path = Path(raw_temp_path)
    try:
        workbook.save(temp_path)
        with temp_path.open("r+b") as saved_file:
            os.fsync(saved_file.fileno())
        os.replace(temp_path, file_path)
    except PermissionError as exc:
        raise PermissionError(
            f"엑셀 파일이 열려 있습니다. 닫은 후 다시 시도하세요: {file_path.name}"
        ) from exc
    finally:
        temp_path.unlink(missing_ok=True)

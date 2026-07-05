#!/usr/bin/env python3
"""
AI 상품 이미지 합성기
- bg/ 폴더에 배경 이미지 저장 (bag.png, shoes.png 등)
- 소스 폴더 안의 모든 하위 폴더를 방문해 01.png를 00.png로 합성 저장
"""
import io
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import requests
from PIL import Image

PROJECT_ROOT = Path(__file__).parent
BG_DIR = PROJECT_ROOT / "bg"
KEY_FILE = PROJECT_ROOT / ".api_key"


# ── 이미지 처리 ────────────────────────────────────────────────────────────────

def find_targets(root: Path) -> list[Path]:
    """소스 폴더 안의 모든 01.png 탐색"""
    return sorted(root.rglob("01.png"))


def call_photoroom(product_path: Path, bg_path: Path, api_key: str) -> Image.Image:
    """Photoroom API — 배치·크기·그림자·조명을 AI가 자동 처리"""
    with open(product_path, "rb") as pf, open(bg_path, "rb") as bf:
        resp = requests.post(
            "https://image-api.photoroom.com/v2/edit",
            headers={"x-api-key": api_key},
            files={
                "imageFile": (product_path.name, pf, "image/png"),
                "background.imageFile": (bg_path.name, bf, "image/png"),
            },
            data={
                "padding": "0.08",
                "shadow.mode": "ai.soft",
                "background.scaling": "fill",
                "outputSize": "1024x1024",
            },
            timeout=60,
        )
    if resp.status_code != 200:
        raise RuntimeError(f"Photoroom API {resp.status_code}: {resp.text[:300]}")
    return Image.open(io.BytesIO(resp.content))


def run_batch(directory: str, bg_path: str, api_key: str,
              on_progress, on_status, on_done):
    try:
        targets = find_targets(Path(directory))
        total = len(targets)
        errors: list[str] = []

        if total == 0:
            on_done(0, [])
            return

        on_status(f"0 / {total}")

        for i, target in enumerate(targets):
            rel = str(target.relative_to(Path(directory)))
            on_status(f"{i + 1} / {total}  —  {rel}")
            on_progress(i / total)

            try:
                result = call_photoroom(target, Path(bg_path), api_key)
                result.save(target.parent / "00.png")
            except Exception as exc:
                errors.append(f"{rel}: {exc}")

        on_progress(1.0)
        on_done(total, errors)

    except Exception as exc:
        on_done(0, [f"치명적 오류: {exc}"])


# ── GUI ───────────────────────────────────────────────────────────────────────

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("AI 상품 이미지 합성기")
        self.resizable(False, False)
        BG_DIR.mkdir(exist_ok=True)
        self._build()

    def _build(self):
        f = ttk.Frame(self, padding=24)
        f.pack()

        # 소스 폴더
        ttk.Label(f, text="소스 폴더").grid(row=0, column=0, sticky="w", pady=6)
        self.dir_var = tk.StringVar()
        ttk.Entry(f, textvariable=self.dir_var, width=40).grid(row=0, column=1, padx=8, pady=6)
        ttk.Button(f, text="찾아보기", command=self._browse).grid(row=0, column=2, pady=6)

        # 배경 이미지
        ttk.Label(f, text="배경 이미지").grid(row=1, column=0, sticky="w", pady=6)
        self.bg_var = tk.StringVar()
        self.bg_combo = ttk.Combobox(f, textvariable=self.bg_var, state="readonly", width=28)
        self.bg_combo.grid(row=1, column=1, sticky="w", padx=8, pady=6)
        ttk.Button(f, text="새로고침", command=self._refresh_bg).grid(row=1, column=2, pady=6)
        self._refresh_bg()

        # API Key
        ttk.Label(f, text="Photoroom API Key").grid(row=2, column=0, sticky="w", pady=6)
        self.key_var = tk.StringVar(value=self._load_key())
        ttk.Entry(f, textvariable=self.key_var, show="*", width=40).grid(row=2, column=1, padx=8, pady=6)

        # 진행 표시
        self.prog_var = tk.DoubleVar()
        ttk.Progressbar(f, variable=self.prog_var, length=460).grid(
            row=3, column=0, columnspan=3, pady=(18, 4), sticky="ew")
        self.status_var = tk.StringVar(value="대기 중")
        ttk.Label(f, textvariable=self.status_var, foreground="gray").grid(
            row=4, column=0, columnspan=3, sticky="w")

        # 실행 버튼
        self.btn = ttk.Button(f, text="합성 시작", command=self._run)
        self.btn.grid(row=5, column=0, columnspan=3, pady=(18, 0))

    def _refresh_bg(self):
        names = [
            p.name for p in sorted(BG_DIR.iterdir())
            if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
        ]
        self.bg_combo["values"] = names
        if names and not self.bg_var.get():
            self.bg_combo.current(0)

    def _browse(self):
        d = filedialog.askdirectory(title="소스 폴더 선택")
        if d:
            self.dir_var.set(d)

    def _load_key(self) -> str:
        return KEY_FILE.read_text(encoding="utf-8").strip() if KEY_FILE.exists() else ""

    def _save_key(self, key: str):
        if key:
            KEY_FILE.write_text(key, encoding="utf-8")

    def _run(self):
        directory = self.dir_var.get().strip()
        bg_name = self.bg_var.get().strip()
        api_key = self.key_var.get().strip()

        if not directory or not Path(directory).is_dir():
            messagebox.showerror("오류", "유효한 소스 폴더를 선택해주세요.")
            return
        if not bg_name:
            messagebox.showerror("오류", f"bg/ 폴더에 배경 이미지를 추가해주세요.\n{BG_DIR}")
            return
        if not api_key:
            messagebox.showerror("오류", "Photoroom API Key를 입력해주세요.\n발급: https://www.photoroom.com/api")
            return

        self._save_key(api_key)
        self.btn.config(state="disabled")
        self.prog_var.set(0)

        def on_progress(v):
            self.after(0, lambda: self.prog_var.set(v * 100))

        def on_status(msg):
            self.after(0, lambda: self.status_var.set(msg))

        def on_done(total, errors):
            self.after(0, lambda: self._on_done(total, errors))

        threading.Thread(
            target=run_batch,
            args=(directory, str(BG_DIR / bg_name), api_key, on_progress, on_status, on_done),
            daemon=True,
        ).start()

    def _on_done(self, total: int, errors: list[str]):
        self.btn.config(state="normal")
        self.prog_var.set(100)

        lines = [f"총 {total}개 처리 완료"]
        if errors:
            lines += ["", f"실패 {len(errors)}건:"] + [f"  • {e}" for e in errors[:8]]
            if len(errors) > 8:
                lines.append(f"  ... 외 {len(errors) - 8}건")
        messagebox.showinfo("결과", "\n".join(lines))
        self.status_var.set(f"완료: {total - len(errors)} / {total}")


if __name__ == "__main__":
    App().mainloop()

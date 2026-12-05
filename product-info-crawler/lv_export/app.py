import os
import sys
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from tkinter import filedialog, messagebox, ttk

from lv_export.catalog import HANDBAGS, AccessDenied, PageError, merge
from lv_export.files import read_page_file, read_url, write_excel


TITLE = "루이비통 상품 엑셀 추출"
PAGE_TYPES = [("저장한 웹페이지", "*.html *.htm *.mhtml *.mht")]


class ExportWindow:
    def __init__(self, root):
        self.root = root
        self.products = []
        self.busy = False
        self.events = Queue()
        self.exported = None
        self.status = tk.StringVar(value="페이지를 선택하면 저장할 상품이 여기에 표시됩니다.")
        self.address = tk.StringVar()
        root.title(TITLE)
        root.geometry("860x570")
        root.minsize(690, 520)
        root.option_add("*Font", ("맑은 고딕", 10))
        style = ttk.Style()
        style.configure("Heading.TLabel", font=("맑은 고딕", 19, "bold"))
        style.configure("Treeview", rowheight=29)
        frame = ttk.Frame(root, padding=(24, 17))
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(3, weight=1)
        ttk.Label(frame, text=TITLE, style="Heading.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 12))

        self.tabs = ttk.Notebook(frame)
        self.tabs.grid(row=1, column=0, sticky="ew")
        local = ttk.Frame(self.tabs, padding=12)
        online = ttk.Frame(self.tabs, padding=12)
        self.tabs.add(local, text="저장한 웹페이지")
        self.tabs.add(online, text="웹 주소")
        ttk.Label(local, text="브라우저에서 원하는 상품을 화면에 표시한 뒤 Ctrl+S로 웹페이지를 저장하세요.\n"
                              "저장한 목록이나 상품 상세 페이지를 여러 개 함께 선택할 수 있습니다.").pack(anchor="w")
        actions = ttk.Frame(local)
        actions.pack(anchor="w", pady=(7, 0))
        ttk.Button(actions, text="공식 사이트 열기", command=lambda: webbrowser.open(HANDBAGS)).pack(side="left")
        self.choose = ttk.Button(actions, text="페이지 파일 선택…", command=self.pick_files)
        self.choose.pack(side="left", padx=6)
        ttk.Label(online, text="루이비통 한국 공식 사이트의 상품 또는 카테고리 주소를 붙여 넣으세요.").pack(anchor="w")
        url_row = ttk.Frame(online)
        url_row.pack(fill="x", pady=(7, 0))
        address_entry = ttk.Entry(url_row, textvariable=self.address)
        address_entry.pack(side="left", fill="x", expand=True)
        address_entry.bind("<Return>", lambda _: self.open_url())
        self.fetch = ttk.Button(url_row, text="상품 불러오기", command=self.open_url)
        self.fetch.pack(side="left", padx=(6, 0))

        ttk.Label(frame, textvariable=self.status, wraplength=645).grid(row=2, column=0, sticky="w", pady=(12, 6))
        preview = ttk.Frame(frame)
        preview.grid(row=3, column=0, sticky="nsew")
        self.table = ttk.Treeview(preview, columns=("name", "sku", "price"), show="headings", selectmode="browse")
        for key, title, width, anchor in (("name", "상품명", 350, "w"), ("sku", "품번", 120, "w"),
                                          ("price", "가격(원)", 130, "e")):
            self.table.heading(key, text=title, anchor=anchor)
            self.table.column(key, width=width, anchor=anchor)
        scroll = ttk.Scrollbar(preview, command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(fill="both", expand=True)
        bottom = ttk.Frame(frame)
        bottom.grid(row=4, column=0, sticky="ew", pady=(12, 0))
        self.opened = ttk.Button(bottom, text="저장한 엑셀 열기", command=self.open_export, state="disabled")
        self.opened.pack(side="left")
        self.save = ttk.Button(bottom, text="엑셀로 저장…", command=self.save_file, state="disabled")
        self.save.pack(side="right")
        root.bind("<Control-o>", lambda _: self.pick_files())
        root.bind("<Control-s>", lambda _: self.save_file())

    def pick_files(self):
        if self.busy:
            return
        paths = filedialog.askopenfilenames(parent=self.root, title="저장한 웹페이지 선택", filetypes=PAGE_TYPES)
        if paths:
            self.load(list(map(Path, paths)), online=False)

    def open_url(self):
        if self.busy:
            return
        if not self.address.get().strip():
            self.status.set("불러올 상품 또는 카테고리의 웹 주소를 입력해 주세요.")
            return
        self.load([self.address.get().strip()], online=True)

    def load(self, sources, *, online):
        if self.busy or not sources:
            return
        self.busy = True
        self.products = []
        self.exported = None
        self.table.delete(*self.table.get_children())
        for button in (self.choose, self.fetch, self.save, self.opened):
            button.state(["disabled"])
        self.status.set("상품을 읽는 중입니다…")

        def read():
            rows, errors = [], []
            denied = False
            for source in sources:
                try:
                    rows.extend(read_url(source) if online else read_page_file(source))
                except (PageError, OSError) as exc:
                    errors.append(f"{source if online else source.name}\n{exc}")
                    denied = denied or isinstance(exc, AccessDenied)
                except Exception as exc:
                    errors.append(f"{source}\n페이지 형식을 읽지 못했습니다 ({type(exc).__name__}).")
            self.events.put((merge(rows), errors, denied))

        Thread(target=read, daemon=True).start()
        self.root.after(80, self.finish_read)

    def finish_read(self):
        try:
            self.products, errors, denied = self.events.get_nowait()
        except Empty:
            self.root.after(80, self.finish_read)
            return
        self.busy = False
        self.choose.state(["!disabled"])
        self.fetch.state(["!disabled"])
        for row in self.products:
            price = "" if row.price is None else f"{row.price:,}"
            self.table.insert("", "end", values=(row.name, row.sku, price))
        if self.products:
            self.save.state(["!disabled"])
            status = f"불러온 상품 {len(self.products):,}개 · 같은 상품은 한 행으로 합쳤습니다."
        else:
            status = "저장할 상품이 없습니다."
        if errors:
            status += f" 읽지 못한 페이지 {len(errors)}개."
            if denied:
                self.tabs.select(0)
                status += " 상품이 보이는 페이지를 파일로 저장해 선택하세요."
            self.status.set(status)
            messagebox.showwarning("페이지 확인", "\n\n".join(errors[:6]), parent=self.root)
        else:
            self.status.set(status)

    def save_file(self):
        if self.busy or not self.products:
            return
        now = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = filedialog.asksaveasfilename(parent=self.root, title="상품 엑셀 저장", defaultextension=".xlsx",
                                           initialfile=f"루이비통_상품_{now}.xlsx", filetypes=[("Excel 통합 문서", "*.xlsx")])
        if not path:
            return
        try:
            write_excel(path, self.products)
        except PermissionError:
            messagebox.showerror("저장 실패", "파일이 열려 있거나 폴더에 쓸 수 없습니다. 다른 이름이나 위치를 선택해 주세요.", parent=self.root)
            return
        except Exception as exc:
            messagebox.showerror("저장 실패", str(exc), parent=self.root)
            return
        self.exported = path
        self.opened.state(["!disabled"])
        self.status.set(f"상품 {len(self.products):,}개 저장 완료 · {path}")

    def open_export(self):
        if self.exported:
            try:
                os.startfile(self.exported)
            except OSError as exc:
                messagebox.showerror("엑셀 열기", str(exc), parent=self.root)


if __name__ == "__main__":
    root = tk.Tk()
    window = ExportWindow(root)
    if sys.argv[1:]:
        root.after(100, lambda: window.load([Path(arg) for arg in sys.argv[1:]], online=False))
    root.mainloop()

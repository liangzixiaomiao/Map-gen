"""tkinter 界面：知识池管理、索引文件选择。"""

import html
import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import store


def launch_pool_gui() -> None:
    conn = store.connect()
    root = tk.Tk()
    root.title("Map-gen · 知识池")
    root.geometry("720x500")
    root.minsize(560, 380)

    search = tk.StringVar()
    status = tk.StringVar(value="")

    top = ttk.Frame(root, padding=(12, 12, 12, 6))
    top.pack(fill="x")
    ttk.Label(top, text="搜索").pack(side="left")
    ttk.Entry(top, textvariable=search, width=28).pack(side="left", padx=(8, 0))

    table = ttk.Treeview(root, columns=("name", "source", "created"), show="headings", selectmode="extended")
    for column, title, width in (
        ("name", "知识点", 300),
        ("source", "来源", 180),
        ("created", "加入时间", 150),
    ):
        table.heading(column, text=title)
        table.column(column, width=width, anchor="w")
    table.pack(fill="both", expand=True, padx=12, pady=(0, 8))

    def refresh(*_args) -> None:
        keyword = search.get().strip().casefold()
        table.delete(*table.get_children())
        items = store.list_pool(conn)
        for item in items:
            if keyword and keyword not in item["name"].casefold():
                continue
            table.insert("", "end", values=(item["name"], item["source"] or "-", item["created_at"]))
        status.set(f"共 {len(items)} 条" + ("（已过滤）" if keyword else ""))

    def selected_names() -> list[str]:
        return [table.item(item, "values")[0] for item in table.selection()]

    def add_item() -> None:
        name = simpledialog.askstring("添加知识点", "知识点名称：", parent=root)
        if not name:
            return
        if store.add_to_pool(conn, name, source="GUI"):
            refresh()
        else:
            messagebox.showinfo("提示", "这个知识点已经在知识池里了。", parent=root)

    def rename_item() -> None:
        names = selected_names()
        if not names:
            messagebox.showinfo("提示", "先在列表里选中一条。", parent=root)
            return
        old = names[0]
        new = simpledialog.askstring("重命名", "新的名称：", initialvalue=old, parent=root)
        if not new or new.strip() == old:
            return
        if store.rename_in_pool(conn, old, new):
            refresh()
        else:
            messagebox.showwarning("失败", "重命名失败，可能新名称已存在。", parent=root)

    def delete_items() -> None:
        names = selected_names()
        if not names:
            messagebox.showinfo("提示", "先在列表里选中要删除的条目。", parent=root)
            return
        if not messagebox.askyesno("确认", f"从知识池删除这 {len(names)} 条？", parent=root):
            return
        for name in names:
            store.remove_from_pool(conn, name)
        refresh()

    table.bind("<Double-1>", lambda _event: rename_item())
    search.trace_add("write", lambda *_: refresh())

    bottom = ttk.Frame(root, padding=(12, 0, 12, 12))
    bottom.pack(fill="x")
    ttk.Button(bottom, text="添加", command=add_item).pack(side="left")
    ttk.Button(bottom, text="重命名", command=rename_item).pack(side="left", padx=8)
    ttk.Button(bottom, text="删除", command=delete_items).pack(side="left")
    ttk.Label(bottom, textvariable=status).pack(side="right")

    def on_close() -> None:
        conn.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    refresh()
    root.mainloop()


def _html_title(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    match = re.search(r"<title>(.*?)</title>", text, re.S)
    return html.unescape(match.group(1)).strip() if match else ""


def pick_html_files(start_dir: Path) -> list[Path]:
    """弹窗浏览目录、多选 HTML，返回选中的文件路径（取消则为空列表）。"""
    selected: list[Path] = []
    root = tk.Tk()
    root.title("选择要建立索引的 HTML")
    root.geometry("780x520")
    root.minsize(620, 420)

    folder = tk.StringVar(value=str(start_dir))
    status = tk.StringVar(value="")

    top = ttk.Frame(root, padding=(12, 12, 12, 6))
    top.pack(fill="x")
    ttk.Label(top, text="目录").pack(side="left")
    ttk.Entry(top, textvariable=folder).pack(side="left", fill="x", expand=True, padx=8)

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=folder.get() or str(start_dir), parent=root)
        if chosen:
            folder.set(chosen)
            refresh()

    ttk.Button(top, text="浏览…", command=browse).pack(side="left")
    ttk.Button(top, text="刷新", command=lambda: refresh()).pack(side="left", padx=(8, 0))

    table = ttk.Treeview(root, columns=("title", "path"), show="headings", selectmode="extended")
    table.heading("title", text="页面标题")
    table.heading("path", text="文件路径")
    table.column("title", width=340, anchor="w")
    table.column("path", width=380, anchor="w")
    table.pack(fill="both", expand=True, padx=12)

    def scan(base: Path) -> list[Path]:
        found: list[Path] = []
        try:
            for item in sorted(base.rglob("*.html")):
                parts = item.relative_to(base).parts
                if any(part.startswith(".") or part == "__pycache__" for part in parts):
                    continue
                found.append(item)
        except OSError:
            pass
        return found

    def refresh() -> None:
        table.delete(*table.get_children())
        base = Path(folder.get())
        if not base.is_dir():
            status.set("目录不存在")
            return
        for html_path in scan(base):
            title = _html_title(html_path) or html_path.name
            table.insert("", "end", values=(title, str(html_path)))
        status.set(f"找到 {len(table.get_children())} 个 HTML，按住 Ctrl/Shift 多选")

    def accept() -> None:
        for item in table.selection():
            selected.append(Path(table.item(item, "values")[1]))
        root.destroy()

    bottom = ttk.Frame(root, padding=(12, 8, 12, 12))
    bottom.pack(fill="x")
    ttk.Label(bottom, textvariable=status).pack(side="left")
    ttk.Button(bottom, text="取消", command=root.destroy).pack(side="right")
    ttk.Button(bottom, text="生成索引", command=accept).pack(side="right", padx=8)

    table.bind("<Double-1>", lambda _event: accept())
    table.bind("<Return>", lambda _event: accept())
    refresh()
    root.mainloop()
    return selected

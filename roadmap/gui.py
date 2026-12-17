"""知识池的 tkinter 管理窗口：展示、搜索、添加、重命名、删除。"""

import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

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

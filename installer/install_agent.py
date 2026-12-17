"""Map-gen 安装向导：下载代码、装依赖、写配置、配置 PATH。

打包成 installer.exe 时使用本文件作为入口（见 build_installer.bat）。
"""

import ctypes
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import config

DRY_RUN = os.environ.get("MAPGEN_INSTALLER_DRY_RUN") == "1"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MIN_PYTHON = (3, 10)


# ---------- 基础工具 ----------


def archive_url() -> str:
    override = os.environ.get(config.ARCHIVE_URL_ENV)
    if override:
        return override
    return (
        f"https://codeload.github.com/{config.GITHUB_OWNER}/{config.GITHUB_REPO}"
        f"/zip/refs/heads/{config.BRANCH}"
    )


def default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / config.APP_NAME


def _refresh_env_path() -> None:
    """重新从注册表读取 PATH，让刚安装的 Python 立即可用。"""
    import winreg

    collected: list[str] = []
    sources = (
        (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
        (winreg.HKEY_CURRENT_USER, "Environment"),
    )
    for root, subkey in sources:
        try:
            with winreg.OpenKey(root, subkey) as key:
                value, _kind = winreg.QueryValueEx(key, "Path")
                collected.append(os.path.expandvars(str(value)))
        except OSError:
            continue
    if collected:
        os.environ["PATH"] = ";".join(collected) + ";" + os.environ.get("PATH", "")


def _candidate_pythons() -> list[str]:
    """扫描默认安装位置，兜底 PATH 还没刷新时的情况。"""
    candidates: list[str] = []
    bases = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
    ]
    for base in bases:
        if not base.exists():
            continue
        for folder in sorted(base.glob("Python3*"), reverse=True):
            executable = folder / "python.exe"
            if executable.exists():
                candidates.append(str(executable))
        launcher = base / "Launcher" / "py.exe"
        if launcher.exists():
            candidates.append(str(launcher))
    return candidates


def _probe(prefix: list[str]) -> tuple[str, str] | None:
    try:
        result = subprocess.run(
            prefix + ["-c", "import sys;print('%d.%d' % sys.version_info[:2]);print(sys.executable)"],
            capture_output=True,
            text=True,
            timeout=25,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    version, executable = lines[0], lines[1]
    try:
        major, minor = (int(part) for part in version.split(".")[:2])
    except ValueError:
        return None
    if (major, minor) < MIN_PYTHON:
        return None
    return executable, version


def find_python(refresh_path: bool = False) -> tuple[str, str] | None:
    """返回 (python.exe 路径, 版本号)；优先 py 启动器，其次 python 命令，最后常见安装目录。"""
    if refresh_path:
        _refresh_env_path()
    for prefix in (["py", "-3"], ["python"], ["python3"]):
        found = _probe(prefix)
        if found:
            return found
    for executable in _candidate_pythons():
        found = _probe([executable])
        if found:
            return found
    return None


def download(url: str, dest: Path, log, label: str = "") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as response, open(dest, "wb") as handle:
        total = int(response.headers.get("Content-Length") or 0)
        done = 0
        last_reported = -1
        while True:
            chunk = response.read(65536)
            if not chunk:
                break
            handle.write(chunk)
            done += len(chunk)
            if total:
                percent = done * 100 // total
                if percent >= last_reported + 10:
                    last_reported = percent
                    log(f"  {label}下载中… {percent}%")
    log(f"  {label}下载完成（{dest.stat().st_size / 1048576:.1f} MB）")
    return dest


def extract_archive(zip_path: Path, target: Path) -> None:
    """"解压并去掉压缩包顶层目录（GitHub 的 xxx-main/）。"""
    target = target.resolve()
    with zipfile.ZipFile(zip_path) as archive:
        names = [name for name in archive.namelist() if name]
        tops = {name.split("/")[0] for name in names}
        root = tops.pop() if len(tops) == 1 else ""
        for info in archive.infolist():
            name = info.filename
            if root:
                if not name.startswith(root + "/"):
                    continue
                name = name[len(root) + 1 :]
            if not name or name.endswith("/"):
                continue
            destination = (target / name).resolve()
            if not str(destination).startswith(str(target)):
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, open(destination, "wb") as out:
                shutil.copyfileobj(source, out)


def run_command(command: list[str], cwd: Path | None = None, timeout: int = 900) -> tuple[int, str]:
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode, (result.stdout or "") + (result.stderr or "")
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


# ---------- 安装步骤 ----------


def install_python(log) -> tuple[str, str] | None:
    log("未检测到 Python 3.10+，开始下载官方安装包…")
    target = Path(tempfile.gettempdir()) / "mapgen-python-setup.exe"
    try:
        download(config.PYTHON_INSTALLER_URL, target, log, label="Python 安装包 ")
    except (urllib.error.URLError, OSError) as exc:
        log(f"! 下载 Python 失败：{exc}")
        return None

    log("正在静默安装 Python（可能需要几分钟）…")
    code, output = run_command(
        [
            str(target),
            "/quiet",
            "InstallAllUsers=0",
            "PrependPath=1",
            "Include_test=0",
            "Include_launcher=1",
        ]
    )
    if code != 0:
        log(f"! Python 安装返回 {code}：{output[:300]}")
        return None
    return find_python(refresh_path=True)


def add_to_user_path(directory: Path, log) -> None:
    if DRY_RUN:
        log(f"[dry-run] 跳过 PATH 写入：{directory}")
        return
    import winreg

    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE)
    try:
        try:
            current, _kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current = ""
        parts = [part for part in str(current).split(";") if part.strip()]
        if str(directory).lower() in [part.lower() for part in parts]:
            log("  用户 PATH 已包含安装目录，跳过")
            return
        winreg.SetValueEx(key, "Path", 0, winreg.REG_EXPAND_SZ, ";".join(parts + [str(directory)]))
        log("  已把安装目录加入用户 PATH（新终端生效）")
    finally:
        winreg.CloseKey(key)
    broadcast_environment_change()


def broadcast_environment_change() -> None:
    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    SMTO_ABORTIFHUNG = 0x0002
    result = ctypes.c_ulong()
    try:
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment", SMTO_ABORTIFHUNG, 5000, ctypes.byref(result)
        )
    except OSError:
        pass


def desktop_dir() -> Path | None:
    for candidate in (Path.home() / "Desktop", Path(os.environ.get("USERPROFILE", "")) / "Desktop"):
        if candidate.exists():
            return candidate
    return None


def create_shortcut(directory: Path, log) -> None:
    desktop = desktop_dir()
    if desktop is None:
        log("  未找到桌面目录，跳过快捷方式")
        return
    if DRY_RUN:
        log(f"[dry-run] 跳过快捷方式：{desktop / (config.APP_NAME + '.lnk')}")
        return
    target = directory / "map-gen.bat"
    link = desktop / f"{config.APP_NAME}.lnk"
    script = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
        "$s.TargetPath='%s';$s.WorkingDirectory='%s';$s.Save()"
    ) % (link, target, directory)
    code, output = run_command(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=120)
    if code == 0:
        log(f"  已创建桌面快捷方式：{link}")
    else:
        log(f"! 创建快捷方式失败：{output[:200]}")


def write_env(directory: Path, api_key: str, base_url: str, model: str, log) -> None:
    env_path = directory / ".env"
    if env_path.exists() and env_path.read_text(encoding="utf-8", errors="replace").strip():
        log("  检测到已有 .env，保留原配置不覆盖")
        return
    lines = [
        "# 由 installer 生成，可手动修改",
        f"LLM_API_KEY={api_key}",
        f"LLM_BASE_URL={base_url}",
        f"LLM_MODEL={model}",
    ]
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("  已写入 .env")


def run_install(options: dict, log) -> bool:
    directory = Path(options["install_dir"]).expanduser()
    url = archive_url()
    if "CHANGE_ME" in url:
        log("! 这个 installer 还没配置仓库地址（installer/config.py 里的 GITHUB_OWNER）。")
        return False

    log(f"安装目录：{directory}")
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        log(f"! 无法创建目录：{exc}")
        return False

    # 1. Python
    python = find_python()
    if python is None and options["auto_python"]:
        python = install_python(log)
    if python is None:
        log("! 没有找到 Python 3.10+，请先安装：https://www.python.org/downloads/")
        return False
    python_exe, version = python
    log(f"使用 Python {version}：{python_exe}")

    # 2. 下载代码
    log("开始下载代码…")
    archive = Path(tempfile.gettempdir()) / "mapgen-source.zip"
    try:
        download(url, archive, log, label="代码 ")
    except (urllib.error.URLError, OSError) as exc:
        log(f"! 下载失败：{exc}")
        return False

    # 3. 解压
    try:
        extract_archive(archive, directory)
    except (zipfile.BadZipFile, OSError) as exc:
        log(f"! 解压失败：{exc}")
        return False
    if not (directory / "main.py").exists() or not (directory / "map-gen.bat").exists():
        log("! 解压后没有找到 main.py / map-gen.bat，下载内容可能不对")
        return False
    log("  代码已就位")

    # 4. 依赖
    requirements = directory / "requirements.txt"
    if requirements.exists():
        log("安装依赖（jinja2 / pydantic）…")
        command = [python_exe, "-m", "pip", "install", "--upgrade", "-r", str(requirements)]
        if options["use_mirror"]:
            command += ["-i", config.PYPI_MIRROR]
        code, output = run_command(command)
        if code != 0:
            log(f"! 依赖安装失败：{output[-400:]}")
            log("  可以手动执行：python -m pip install -r requirements.txt")
            return False
        log("  依赖安装完成")
    else:
        log("! 没有找到 requirements.txt，跳过依赖安装")

    # 5. 配置
    write_env(directory, options["api_key"].strip(), options["base_url"].strip(), options["model"].strip(), log)
    if options["add_path"]:
        add_to_user_path(directory, log)
    if options["shortcut"]:
        create_shortcut(directory, log)

    # 6. 自检
    code, output = run_command([python_exe, "main.py", "--help"], cwd=directory, timeout=120)
    if code == 0:
        log("自检通过：main.py 可以正常运行")
    else:
        log(f"! 自检失败：{output[-400:]}")
        return False

    log("")
    log("安装完成。打开新终端后可执行：map-gen")
    return True


# ---------- 界面 ----------


class InstallerApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.messages: queue.Queue[str] = queue.Queue()
        self.installing = False
        self.success = False

        root.title(f"{config.APP_NAME} 安装向导")
        root.geometry("640x520")
        root.minsize(580, 480)

        form = ttk.Frame(root, padding=(16, 14, 16, 6))
        form.pack(fill="x")

        ttk.Label(form, text="安装目录").grid(row=0, column=0, sticky="w")
        self.dir_var = tk.StringVar(value=str(default_install_dir()))
        ttk.Entry(form, textvariable=self.dir_var).grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(form, text="浏览…", command=self.browse).grid(row=0, column=2)

        ttk.Label(form, text="API Key（可稍后填）").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.key_var = tk.StringVar()
        ttk.Entry(form, textvariable=self.key_var, show="*").grid(row=1, column=1, sticky="ew", padx=8, pady=(8, 0))

        ttk.Label(form, text="接口地址").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.base_var = tk.StringVar(value=config.DEFAULT_BASE_URL)
        ttk.Entry(form, textvariable=self.base_var).grid(row=2, column=1, sticky="ew", padx=8, pady=(8, 0))

        ttk.Label(form, text="模型名").grid(row=3, column=0, sticky="w", pady=(8, 0))
        self.model_var = tk.StringVar(value=config.DEFAULT_MODEL)
        ttk.Entry(form, textvariable=self.model_var).grid(row=3, column=1, sticky="ew", padx=8, pady=(8, 0))

        form.columnconfigure(1, weight=1)

        options = ttk.Frame(root, padding=(16, 4))
        options.pack(fill="x")
        self.path_var = tk.BooleanVar(value=True)
        self.python_var = tk.BooleanVar(value=True)
        self.shortcut_var = tk.BooleanVar(value=True)
        self.mirror_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(options, text="把安装目录加入用户 PATH", variable=self.path_var).grid(row=0, column=0, sticky="w")
        ttk.Checkbutton(options, text="缺少 Python 时自动安装", variable=self.python_var).grid(row=0, column=1, sticky="w", padx=16)
        ttk.Checkbutton(options, text="创建桌面快捷方式", variable=self.shortcut_var).grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(options, text="pip 使用清华镜像", variable=self.mirror_var).grid(row=1, column=1, sticky="w", padx=16)

        self.progress = ttk.Progressbar(root, mode="indeterminate")
        self.progress.pack(fill="x", padx=16, pady=(6, 4))

        log_frame = ttk.Frame(root, padding=(16, 0, 16, 8))
        log_frame.pack(fill="both", expand=True)
        self.log_widget = tk.Text(log_frame, height=12, wrap="word", state="disabled", relief="solid", borderwidth=1)
        self.log_widget.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(log_frame, command=self.log_widget.yview)
        scroll.pack(side="right", fill="y")
        self.log_widget.configure(yscrollcommand=scroll.set)

        actions = ttk.Frame(root, padding=(16, 0, 16, 14))
        actions.pack(fill="x")
        self.install_button = ttk.Button(actions, text="开始安装", command=self.start)
        self.install_button.pack(side="left")
        ttk.Button(actions, text="关闭", command=root.destroy).pack(side="right")

        root.after(120, self.drain)
        self.log(f"将从 {archive_url()} 下载代码")
        if DRY_RUN:
            self.log("[dry-run] 不会修改 PATH，也不会创建快捷方式")

    # -- 界面辅助 --

    def browse(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.dir_var.get() or str(default_install_dir()))
        if chosen:
            self.dir_var.set(chosen)

    def log(self, text: str) -> None:
        self.log_widget.configure(state="normal")
        self.log_widget.insert("end", text + "\n")
        self.log_widget.see("end")
        self.log_widget.configure(state="disabled")

    def drain(self) -> None:
        while True:
            try:
                self.log(self.messages.get_nowait())
            except queue.Empty:
                break
        self.root.after(120, self.drain)

    def start(self) -> None:
        if self.installing:
            return
        options = {
            "install_dir": self.dir_var.get().strip(),
            "api_key": self.key_var.get(),
            "base_url": self.base_var.get(),
            "model": self.model_var.get(),
            "add_path": self.path_var.get(),
            "auto_python": self.python_var.get(),
            "shortcut": self.shortcut_var.get(),
            "use_mirror": self.mirror_var.get(),
        }
        if not options["install_dir"]:
            messagebox.showwarning("提示", "请选择安装目录", parent=self.root)
            return

        self.installing = True
        self.install_button.configure(state="disabled")
        self.progress.start(12)
        threading.Thread(target=self.worker, args=(options,), daemon=True).start()

    def worker(self, options: dict) -> None:
        try:
            ok = run_install(options, self.messages.put)
        except Exception as exc:  # 兜底，避免线程异常静默失败
            self.messages.put(f"! 安装过程出错：{exc}")
            ok = False
        self.success = ok
        self.root.after(0, self.finish)

    def finish(self) -> None:
        self.installing = False
        self.progress.stop()
        self.install_button.configure(state="normal", text="重新安装")
        if self.success:
            messagebox.showinfo(
                "完成",
                "安装完成。\n打开新的终端输入 map-gen 即可开始。",
                parent=self.root,
            )
        else:
            messagebox.showerror("失败", "安装未完成，请查看下方日志。", parent=self.root)


def main() -> None:
    root = tk.Tk()
    InstallerApp(root)
    root.mainloop()


if __name__ == "__main__":
    if not sys.platform.startswith("win"):
        raise SystemExit("installer 只支持 Windows")
    main()

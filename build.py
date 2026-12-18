import os
import re
import shutil
import subprocess
import sys

# 兼容 Windows GBK 控制台，避免输出特殊字符时报错
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def _read_app_version(entry_script):
    """从 main.py 读取 APP_VERSION 常量，保持源码与 EXE 元信息版本一致。"""
    try:
        with open(entry_script, "r", encoding="utf-8") as f:
            content = f.read()
        m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', content, re.MULTILINE)
        if m:
            return m.group(1).strip()
    except OSError:
        pass
    return "1.0.1"


def _write_windows_version_file(path, version_str):
    """生成 PyInstaller 可用的 Windows EXE 版本信息临时文件。"""
    parts = [int(x) for x in re.findall(r"\d+", version_str)[:4]]
    while len(parts) < 4:
        parts.append(0)
    ver_tuple = tuple(parts[:4])
    ver_dotted = ".".join(str(x) for x in ver_tuple)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver_tuple},
    prodvers={ver_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '080404B0',
        [
          StringStruct('CompanyName', 'WinTool'),
          StringStruct('FileDescription', 'WinTool - Windows 浏览器分屏与音视频控制悬浮工具栏'),
          StringStruct('FileVersion', '{ver_dotted}'),
          StringStruct('InternalName', 'WinTool'),
          StringStruct('LegalCopyright', 'MIT License'),
          StringStruct('OriginalFilename', 'WinTool.exe'),
          StringStruct('ProductName', 'WinTool'),
          StringStruct('ProductVersion', '{version_str}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [2052, 1200])])
  ]
)
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


def build():
    web_dir = os.path.join(PROJECT_DIR, "web")
    entry_script = os.path.join(PROJECT_DIR, "main.py")
    app_version = _read_app_version(entry_script)
    print(f"=== 开始 WinTool v{app_version} 一键打包程序 ===")

    # 1. 检查关键文件与目录是否存在
    if not os.path.isdir(web_dir):
        print(f"错误: 未找到前端资源目录 {web_dir}。")
        sys.exit(1)
    if not os.path.isfile(entry_script):
        print(f"错误: 未找到入口文件 {entry_script}。")
        sys.exit(1)

    # 2. 检测当前解释器是否已安装 PyInstaller
    try:
        import PyInstaller  # noqa: F401
        print(f"[1/4] 检测到当前环境已安装 PyInstaller ({sys.executable})。")
    except ImportError:
        print("[1/4] 未检测到 PyInstaller，正在为您自动安装...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "pyinstaller"]
            )
            print("PyInstaller 安装成功！")
        except Exception as e:
            print(
                "自动安装 PyInstaller 失败，请手动执行 "
                "`python -m pip install -r requirements-dev.txt` 后重试。错误:",
                e,
            )
            sys.exit(1)

    # 3. 构造打包命令（使用当前 sys.executable 避免多 Python 环境错用 PATH）
    # Windows 下 --add-data 分隔符为分号 ";"
    version_file = os.path.join(PROJECT_DIR, "_version_info.tmp")
    _write_windows_version_file(version_file, app_version)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",          # 覆盖已有输出时不交互卡顿
        "--noconsole",          # 隐藏后台控制台黑框
        "--onefile",            # 打包成单文件 exe
        "--name=WinTool",       # 生成的 exe 名称
        f"--version-file={version_file}",
        "--add-data=web;web",   # 将 web 文件夹及其子资源一并打包
        "main.py",
    ]

    print("[2/4] 正在执行 PyInstaller 进行单文件打包...")
    print("执行指令:", " ".join(cmd))

    try:
        subprocess.check_call(cmd, cwd=PROJECT_DIR)
        print("[3/4] 打包程序运行结束。")
    except Exception as e:
        print("打包失败，请检查依赖是否已完整安装。错误:", e)
        if os.path.exists(version_file):
            try:
                os.remove(version_file)
            except OSError:
                pass
        sys.exit(1)

    # 4. 清理临时构建文件，并同步开源协议与第三方声明到 dist/
    print("[4/4] 正在清理临时构建文件并同步发布声明...")

    for tmp_file in (os.path.join(PROJECT_DIR, "WinTool.spec"), version_file):
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except OSError as e:
                print(f"警告: 清理 {tmp_file} 失败: {e}")

    build_dir = os.path.join(PROJECT_DIR, "build")
    if os.path.exists(build_dir):
        try:
            shutil.rmtree(build_dir)
        except OSError as e:
            print(f"警告: 清理 {build_dir} 失败: {e}")

    dist_dir = os.path.join(PROJECT_DIR, "dist")
    for notice_name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        src = os.path.join(PROJECT_DIR, notice_name)
        if os.path.isfile(src) and os.path.isdir(dist_dir):
            try:
                shutil.copy2(src, os.path.join(dist_dir, notice_name))
            except OSError as e:
                print(f"警告: 复制 {notice_name} 失败: {e}")

    exe_path = os.path.join(dist_dir, "WinTool.exe")
    print(f"\n打包完成（v{app_version}）！")
    print(f"独立可执行程序已输出至: {exe_path}")


if __name__ == "__main__":
    build()

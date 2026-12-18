import os
import shutil
import subprocess
import sys

# 兼容 Windows GBK 控制台，避免输出特殊字符时报错
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))


def build():
    print("=== 开始 WinTool 一键打包程序 ===")

    web_dir = os.path.join(PROJECT_DIR, "web")
    entry_script = os.path.join(PROJECT_DIR, "main.py")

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
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",          # 覆盖已有输出时不交互卡顿
        "--noconsole",          # 隐藏后台控制台黑框
        "--onefile",            # 打包成单文件 exe
        "--name=WinTool",       # 生成的 exe 名称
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
        sys.exit(1)

    # 4. 清理临时构建文件，仅保留 dist/WinTool.exe
    print("[4/4] 正在清理临时构建文件...")

    spec_file = os.path.join(PROJECT_DIR, "WinTool.spec")
    if os.path.exists(spec_file):
        try:
            os.remove(spec_file)
        except OSError as e:
            print(f"警告: 清理 {spec_file} 失败: {e}")

    build_dir = os.path.join(PROJECT_DIR, "build")
    if os.path.exists(build_dir):
        try:
            shutil.rmtree(build_dir)
        except OSError as e:
            print(f"警告: 清理 {build_dir} 失败: {e}")

    exe_path = os.path.join(PROJECT_DIR, "dist", "WinTool.exe")
    print("\n打包完成！")
    print(f"独立可执行程序已输出至: {exe_path}")


if __name__ == "__main__":
    build()

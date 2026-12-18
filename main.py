import asyncio
import ctypes
import ctypes.wintypes as wintypes
import datetime
import json
import logging
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager

import comtypes
import comtypes.client
import webview
import win32api
import win32con
import win32event
import win32gui
import win32process
from pycaw.pycaw import (
    AudioSession,
    AudioUtilities,
    IAudioSessionControl2,
    IAudioSessionManager2,
)

# 静音 pywebview 良性 COM 反射警告日志，保持终端清爽
logging.basicConfig(level=logging.WARNING)
logging.getLogger("pywebview").setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

# 保持互斥体句柄的模块级引用，防止 GC 关闭句柄导致单实例锁失效
_single_instance_mutex = None
_CURRENT_PID = os.getpid()

# ============================================================
# 常量配置
# ============================================================
APP_TITLE = "WinTool"
APP_VERSION = "1.0.1"
LOG_FILENAME = "error.log"
SESSION_BACKUP_FILENAME = "session_backup.dat"

# 内存预警阈值
MEMORY_WARN_AVAIL_GB = 2.5
MEMORY_DANGER_AVAIL_GB = 1.5
MEMORY_WARN_PERCENT = 85
MEMORY_DANGER_PERCENT = 92

# UIA 常量（读取浏览器地址栏 URL 与后台媒体按钮控制）
UIA_CONTROL_TYPE_PROPERTY_ID = 30003
UIA_BUTTON_CONTROL_TYPE_ID = 50000
UIA_EDIT_CONTROL_TYPE_ID = 50004
UIA_DOCUMENT_CONTROL_TYPE_ID = 50030
UIA_INVOKE_PATTERN_ID = 10000
UIA_VALUE_PATTERN_ID = 10002
UIA_TOGGLE_PATTERN_ID = 10015
UIA_TREE_SCOPE_DESCENDANTS = 4
UIA_MEDIA_WAKE_WAIT_SEC = 0.45
UIA_MAX_DOCS_PER_WINDOW = 6
UIA_MAX_BUTTONS_PER_DOC = 120

# 浏览器隐私模式启动参数映射
BROWSER_PRIVATE_FLAGS = {
    "msedge.exe": ("--inprivate", "--new-window"),
    "firefox.exe": ("-private-window",),
    "waterfox.exe": ("-private-window",),
    "librewolf.exe": ("-private-window",),
    "floorp.exe": ("-private-window",),
    "zen.exe": ("-private-window",),
}
DEFAULT_PRIVATE_FLAGS = ("--incognito", "--new-window")

CODE_IGNORE_TOKENS = frozenset({
    "win10", "win11", "win32", "win64", "utf8", "utf16", "html5", "css3",
    "http2", "http3", "oauth2", "es2020", "es2022", "es2023", "es2024",
    "es2025", "es2026", "base64", "sha256", "sha512", "mp4", "mp3",
    "h264", "h265", "av1", "vp9", "gpt4", "gpt4o", "gpt5", "web3",
    "vue3", "ng2", "ios17", "ios18", "ipv4", "ipv6", "usb3", "usb4",
})
CODE_IGNORE_PREFIXES = frozenset({
    "RFC", "ISO", "CVE", "ERR", "HTTP", "HTTPS", "PORT", "UTF", "WIN",
    "API", "SDK", "CUDA", "RTX", "GTX", "CPU", "GPU", "DDR", "PCI",
    "USB", "HDMI", "OLED", "QLED", "HDR", "FPS", "AMD", "INTEL", "PAGE",
})

# 单实例锁：命名互斥体（Local 会话级），第二个实例启动时提示并退出
SINGLE_INSTANCE_MUTEX_NAME = r"Local\WinTool_SingleInstance_Mutex"
ERROR_ALREADY_EXISTS = 183
ERROR_ACCESS_DENIED = 5

# 悬浮窗尺寸（展开为左右两栏工作台，收起为紧凑悬浮控制条，均支持拖拽自由缩放）
COLLAPSED_WIDTH = 640
COLLAPSED_HEIGHT = 80
EXPANDED_WIDTH = 780
EXPANDED_HEIGHT = 540
MIN_COLLAPSED_WIDTH = 560
MIN_EXPANDED_WIDTH = 560
MIN_EXPANDED_HEIGHT = 380
MAX_SNAPSHOT_STACK = 10
RESIZE_POLL_INTERVAL_SEC = 0.008
VALID_RESIZE_EDGES = frozenset({"n", "s", "e", "w", "ne", "nw", "se", "sw"})
VALID_LAYOUT_MODES = frozenset({"grid", "master-left", "master-top"})

# 浏览器窗口最小尺寸（保留视频画中画/小弹窗，排除极小辅助浮层）
MIN_WINDOW_WIDTH = 120
MIN_WINDOW_HEIGHT = 80

# 排列参数
DEFAULT_GAP = 8
MAX_DWM_INSET_PX = 24

# Win32 / DWM 常量
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWCP_ROUND = 2
# COLORREF 格式为 0x00BBGGRR，对应清新薄荷浅灰边框 #b8e3dc
DWM_LIGHT_BORDER_COLOR = 0x00DCE3B8
APP_BG_HEX = "#F0FDFA"
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
WM_APPCOMMAND = 0x0319
APPCOMMAND_MEDIA_PLAY = 46
APPCOMMAND_MEDIA_PAUSE = 47
MEDIA_COMMAND_MAP = {
    "play": APPCOMMAND_MEDIA_PLAY,
    "pause": APPCOMMAND_MEDIA_PAUSE,
}
SEND_MESSAGE_TIMEOUT_MS = 300

# 仅管理的浏览器进程白名单（全小写，含主流桌面浏览器与 Chromium/Firefox 衍生版）
BROWSER_PROCESS_NAMES = frozenset({
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "opera_gx.exe",
    "vivaldi.exe",
    "arc.exe",
    "chromium.exe",
    "360chrome.exe",
    "360chromex.exe",
    "360se.exe",
    "qqbrowser.exe",
    "quark.exe",
    "sogouexplorer.exe",
    "ucbrowser.exe",
    "centbrowser.exe",
    "yandex.exe",
    "browser.exe",
    "waterfox.exe",
    "librewolf.exe",
    "floorp.exe",
    "zen.exe",
    "thorium.exe",
})

# 排除浏览器内部消息/提示辅助窗口类名
BROWSER_EXCLUDED_CLASSES = frozenset({
    "Chrome_MessageWindow",
    "Chrome_SystemMessageWindow",
    "MozillaHiddenWindowClass",
    "tooltips_class32",
})

# 浏览器隐私/无痕模式在 Windows GSMTC 中用于隐藏真实标题的占位文案（全小写）
PRIVACY_MEDIA_PLACEHOLDERS = frozenset({
    "a site is playing media",
    "media is playing",
    "incognito",
    "inprivate",
    "private browsing",
    "某个网站正在播放媒体",
    "某个网站正在播放媒体内容",
    "一个网站正在播放媒体",
    "网站正在播放媒体",
    "网站正在播放媒体内容",
    "有網站正在播放媒體",
    "網站正在播放媒體",
    "某個網站正在播放媒體",
    "某個網站正在播放媒體內容",
    "一個網站正在播放媒體",
})
PRIVACY_MEDIA_SUBSTRINGS = (
    "site is playing media",
    "正在播放媒体",
    "正在播放媒體",
)

# 网页播放器 UIA 按钮精准语义词表（仅匹配明确的播放/暂停控件，规避“播放列表/自动播放”等误触）
_UIA_SHORTCUT_SUFFIX_RE = re.compile(r"\s*[\(\[（【][^()\[\]（）【】]{1,12}[\)\]）】]\s*$")
_UIA_MEDIA_PLAY_EXACT = frozenset({"play", "播放"})
_UIA_MEDIA_PLAY_EXTENDED = frozenset({
    "play video",
    "play media",
    "play audio",
    "resume",
    "播放视频",
    "播放影片",
    "播放媒体",
    "播放音频",
    "继续播放",
    "开始播放",
    "点击播放",
})
_UIA_MEDIA_PAUSE_EXACT = frozenset({"pause", "暂停", "暫停"})
_UIA_MEDIA_PAUSE_EXTENDED = frozenset({
    "pause video",
    "pause media",
    "pause audio",
    "暂停视频",
    "暂停影片",
    "暂停媒体",
    "暂停音频",
    "暂停播放",
    "暫停播放",
})
_UIA_MEDIA_EXCLUDE_KEYWORDS = (
    "列表",
    "playlist",
    "自动",
    "auto",
    "循环",
    "loop",
    "小窗",
    "画中画",
    "pip",
    "倍速",
    "speed",
    "下一个",
    "上一个",
    "next",
    "prev",
    "全部",
    "all",
    "投屏",
    "cast",
    "下载",
    "download",
    "静音",
    "mute",
    "设置",
    "setting",
    "弹幕",
    "全屏",
    "fullscreen",
)

# 浏览器进程名 -> Windows GSMTC SourceAppUserModelId 精确匹配标识
BROWSER_AUMID_TOKENS = {
    "chrome.exe": ("chrome",),
    "msedge.exe": ("msedge", "microsoft.microsoftedge"),
    "firefox.exe": ("firefox", "308046b0af4a39cb", "e7cf176e110c211b"),
    "brave.exe": ("brave",),
    "opera.exe": ("opera",),
    "opera_gx.exe": ("opera",),
    "vivaldi.exe": ("vivaldi",),
    "arc.exe": ("arc",),
    "chromium.exe": ("chromium",),
    "360chrome.exe": ("360chrome",),
    "360chromex.exe": ("360chromex", "360chrome"),
    "360se.exe": ("360se",),
    "qqbrowser.exe": ("qqbrowser",),
    "quark.exe": ("quark",),
    "sogouexplorer.exe": ("sogouexplorer",),
    "ucbrowser.exe": ("ucbrowser",),
    "centbrowser.exe": ("centbrowser", "chrome"),
    "yandex.exe": ("yandex",),
    "browser.exe": ("yandex", "browser"),
    "waterfox.exe": ("waterfox",),
    "librewolf.exe": ("librewolf",),
    "floorp.exe": ("floorp",),
    "zen.exe": ("zen",),
    "thorium.exe": ("thorium",),
}

# Win32 ctypes 函数签名初始化
_kernel32 = ctypes.windll.kernel32
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

_user32 = ctypes.windll.user32
_user32.IsZoomed.argtypes = [wintypes.HWND]
_user32.IsZoomed.restype = wintypes.BOOL
_dwmapi = ctypes.windll.dwmapi
_crypt32 = ctypes.windll.crypt32


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _get_app_data_dir():
    """获取 WinTool 本机数据目录（优先 %LOCALAPPDATA%\\WinTool，回退临时目录）。"""
    base_dir = os.environ.get("LOCALAPPDATA")
    if base_dir:
        app_dir = os.path.join(base_dir, APP_TITLE)
        try:
            os.makedirs(app_dir, exist_ok=True)
            return app_dir
        except OSError:
            pass
    return tempfile.gettempdir()


def _get_backup_file_path():
    return os.path.join(_get_app_data_dir(), SESSION_BACKUP_FILENAME)


def _dpapi_encrypt(raw_bytes):
    """使用 Windows DPAPI 绑定当前用户账户加密二进制数据。"""
    if not raw_bytes:
        return b""
    buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    in_blob = _DATA_BLOB(len(raw_bytes), buf)
    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    )
    if not ok:
        raise OSError("DPAPI CryptProtectData 失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def _dpapi_decrypt(enc_bytes):
    """使用 Windows DPAPI 解密当前用户账户的二进制数据。"""
    if not enc_bytes:
        return b""
    buf = ctypes.create_string_buffer(enc_bytes, len(enc_bytes))
    in_blob = _DATA_BLOB(len(enc_bytes), buf)
    out_blob = _DATA_BLOB()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    )
    if not ok:
        raise OSError("DPAPI CryptUnprotectData 失败")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        _kernel32.LocalFree(out_blob.pbData)


def _read_system_memory_status():
    """通过 GlobalMemoryStatusEx 实时读取系统物理内存占用与预警等级。"""
    ms = _MEMORYSTATUSEX()
    ms.dwLength = ctypes.sizeof(ms)
    if not _kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
        return {
            "total_gb": 0.0,
            "avail_gb": 0.0,
            "used_gb": 0.0,
            "used_percent": 0,
            "level": "normal",
        }
    total_gb = round(ms.ullTotalPhys / (1024 ** 3), 2)
    avail_gb = round(ms.ullAvailPhys / (1024 ** 3), 2)
    used_gb = round(max(0.0, total_gb - avail_gb), 2)
    used_percent = int(ms.dwMemoryLoad)

    if avail_gb < MEMORY_DANGER_AVAIL_GB or used_percent >= MEMORY_DANGER_PERCENT:
        level = "danger"
    elif avail_gb < MEMORY_WARN_AVAIL_GB or used_percent >= MEMORY_WARN_PERCENT:
        level = "warn"
    else:
        level = "normal"

    return {
        "total_gb": total_gb,
        "avail_gb": avail_gb,
        "used_gb": used_gb,
        "used_percent": used_percent,
        "level": level,
    }


def _extract_code_from_title(title):
    """从浏览器窗口标题中提取首个字母+数字编号（如 ABC-123 / DEMO PPC 5024763 / MOD2XXX）。"""
    if not title:
        return ""
    for m in re.finditer(
        r"\b(?:\d{2,4})?[A-Za-z]{2,8}\d{0,2}[-_](?:[A-Za-z]{2,6}[-_])?\d{2,8}\b",
        title,
    ):
        token = m.group(0)
        if token.replace("-", "").replace("_", "").lower() not in CODE_IGNORE_TOKENS:
            return token

    m2 = re.search(
        r"\b[A-Za-z]{2,6}\d{1,3}(?:[\s\-_]+[A-Za-z]{2,6})?[\s\-_]+\d{3,8}\b",
        title,
    )
    if m2:
        return re.sub(r"\s+", " ", m2.group(0)).strip()

    for m3 in re.finditer(r"\b([A-Z]{2,8})\s+\d{3,8}\b", title):
        if m3.group(1) not in CODE_IGNORE_PREFIXES:
            return re.sub(r"\s+", " ", m3.group(0)).strip()

    for m4 in re.finditer(r"\b[A-Za-z]{2,6}\d+[A-Za-z0-9]*\b", title):
        token = m4.group(0)
        if len(token) < 5 or token.lower() in CODE_IGNORE_TOKENS:
            continue
        digit_count = sum(1 for c in token if c.isdigit())
        if digit_count >= 2 or re.search(r"\d[A-Za-z]{2,}", token):
            return token

    return ""


def _normalize_browser_url(raw_val):
    """规范化从浏览器地址栏读取到的 URL；过滤非网页文本。"""
    if not raw_val:
        return ""
    val = raw_val.strip()
    if not val or " " in val or "\n" in val or "\r" in val:
        return ""
    lower = val.lower()
    if lower.startswith(("chrome://", "edge://", "about:", "file://", "javascript:", "data:")):
        return ""
    if lower.startswith(("http://", "https://")):
        return val
    # Chrome/Edge 地址栏默认隐藏 https://，要求包含域名点号
    if "." in val and not val.startswith("."):
        return "https://" + val
    return ""


def _extract_browser_url_uia(hwnd, uia, uia_mod, cond_edit):
    """通过 Windows UI Automation 读取单个浏览器窗口地址栏 URL（无地址栏弹窗返回空串）。"""
    try:
        if not win32gui.IsWindow(hwnd):
            return ""
        elem = uia.ElementFromHandle(hwnd)
        if not elem:
            return ""
        edits = elem.FindAll(UIA_TREE_SCOPE_DESCENDANTS, cond_edit)
        if not edits:
            return ""
        for i in range(min(edits.Length, 10)):
            try:
                ed = edits.GetElement(i)
                val_pat = ed.GetCurrentPattern(UIA_VALUE_PATTERN_ID)
                if not val_pat:
                    continue
                vp = val_pat.QueryInterface(uia_mod.IUIAutomationValuePattern)
                url = _normalize_browser_url(vp.CurrentValue)
                if url:
                    return url
            except Exception:
                continue
    except Exception as e:
        logger.debug("UIA 读取窗口 %s URL 失败: %s", hwnd, e)
    return ""


# ============================================================
# 系统基础辅助函数
# ============================================================
def _enable_per_monitor_dpi_awareness():
    """
    启用 Per-Monitor V2 DPI 感知。
    确保 GetWindowRect、SetWindowPos、EnumDisplayMonitors 与 DWMWA_EXTENDED_FRAME_BOUNDS
    在多 DPI 显示器环境下统一使用物理像素坐标系。
    """
    try:
        if _user32.SetProcessDpiAwarenessContext(
            DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        ):
            return
    except Exception:
        pass
    try:
        _user32.SetProcessDPIAware()
    except Exception:
        pass


def _get_log_file_path():
    """获取可写的崩溃日志文件路径（优先 %LOCALAPPDATA%\\WinTool，回退临时目录）。"""
    base_dir = os.environ.get("LOCALAPPDATA")
    if base_dir:
        log_dir = os.path.join(base_dir, APP_TITLE)
        try:
            os.makedirs(log_dir, exist_ok=True)
            return os.path.join(log_dir, LOG_FILENAME)
        except OSError:
            pass
    return os.path.join(tempfile.gettempdir(), f"{APP_TITLE}_{LOG_FILENAME}")


def _write_crash_log(exc):
    """安全追加崩溃日志，避免日志写入失败掩盖原始异常。"""
    try:
        log_path = _get_log_file_path()
        timestamp = datetime.datetime.now().isoformat(timespec="seconds")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{timestamp}] 发生异常: {exc}\n")
            traceback.print_exc(file=f)
    except Exception as log_err:
        logger.error("写入错误日志失败: %s", log_err)


@contextmanager
def _com_initialized():
    """
    在工作线程中初始化并配对释放 COM。
    PyWebView 通过新建子线程执行 js_api，必须先 CoInitialize 才能调用 WASAPI/COM。
    """
    comtypes.CoInitialize()
    try:
        yield
    finally:
        try:
            comtypes.CoUninitialize()
        except Exception:
            pass


def _safe_get_process_path(pid):
    """
    通过 PID 安全获取进程完整可执行路径。
    使用 QueryFullProcessImageNameW + PROCESS_QUERY_LIMITED_INFORMATION，
    兼容跨位数与高权限进程，并在 finally 中确保句柄释放。
    """
    if not pid:
        return None
    handle = None
    try:
        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid
        )
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if _kernel32.QueryFullProcessImageNameW(int(handle), 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    except Exception:
        return None
    finally:
        if handle:
            try:
                win32api.CloseHandle(handle)
            except Exception:
                pass


def _safe_get_process_name(pid):
    """通过 PID 安全获取进程可执行文件名。"""
    exe_path = _safe_get_process_path(pid)
    return os.path.basename(exe_path) if exe_path else None


def acquire_single_instance():
    """
    获取单实例锁。
    已存在运行实例时关闭多余句柄并返回 False；否则由模块级变量持有互斥体直到进程退出。
    """
    global _single_instance_mutex
    try:
        handle = win32event.CreateMutex(None, False, SINGLE_INSTANCE_MUTEX_NAME)
        if win32api.GetLastError() == ERROR_ALREADY_EXISTS:
            if handle:
                try:
                    win32api.CloseHandle(handle)
                except Exception:
                    pass
            return False
        _single_instance_mutex = handle
        return True
    except Exception as e:
        logger.warning("单实例锁创建失败，降级为允许多开: %s", e)
        return True


def _resolve_window_process(hwnd, pid_cache=None):
    """解析窗口句柄对应的 (pid, 进程文件名)。支持可选 PID 缓存减少系统调用。"""
    try:
        if not win32gui.IsWindow(hwnd):
            return None, None
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if not pid:
            return None, None
        if pid_cache is not None:
            if pid not in pid_cache:
                pid_cache[pid] = _safe_get_process_name(pid)
            return pid, pid_cache[pid]
        return pid, _safe_get_process_name(pid)
    except Exception as e:
        logger.debug("解析窗口 %s 的进程失败: %s", hwnd, e)
        return None, None


def _is_window_cloaked(hwnd):
    """
    检测窗口是否被 DWM 隐藏（如位于其他 Windows 虚拟桌面或被系统挂起的隐身窗口）。
    """
    try:
        cloaked = ctypes.c_int(0)
        hr = _dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def _is_window_maximized(hwnd):
    """检测窗口是否处于最大化状态（pywin32 未导出 IsZoomed，改用 user32.IsZoomed）。"""
    try:
        return bool(_user32.IsZoomed(hwnd))
    except Exception:
        return False


def _get_window_dpi(hwnd):
    """获取窗口当前所在显示器的 DPI（失败时返回标准 96）。"""
    try:
        dpi = _user32.GetDpiForWindow(hwnd)
        return int(dpi) if dpi else 96
    except Exception:
        return 96


def _apply_native_window_frame(hwnd):
    """
    为 Windows 11 无边框窗口启用原生浅色模式、硬件抗锯齿圆角与清浅薄荷 1px 细边框，
    彻底消除 WinForms 透明层导致的四边白角问题（Windows 10 下自动静默降级）。
    """
    if not hwnd:
        return
    try:
        hwnd_int = int(hwnd)
        dark_mode = ctypes.c_int(0)
        _dwmapi.DwmSetWindowAttribute(
            hwnd_int,
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(dark_mode),
            ctypes.sizeof(dark_mode),
        )
        corner_pref = ctypes.c_int(DWMWCP_ROUND)
        _dwmapi.DwmSetWindowAttribute(
            hwnd_int,
            DWMWA_WINDOW_CORNER_PREFERENCE,
            ctypes.byref(corner_pref),
            ctypes.sizeof(corner_pref),
        )
        border_color = ctypes.c_uint(DWM_LIGHT_BORDER_COLOR)
        _dwmapi.DwmSetWindowAttribute(
            hwnd_int,
            DWMWA_BORDER_COLOR,
            ctypes.byref(border_color),
            ctypes.sizeof(border_color),
        )
    except Exception as e:
        logger.debug("设置原生 DWM 窗口圆角与边框失败: %s", e)


def _get_dwm_frame_insets(hwnd):
    """
    计算 Windows 10/11 不可见 DWM 阴影边框的内缩像素 (left, top, right, bottom)。
    超出合理范围或调用失败时安全退回 (0, 0, 0, 0)。
    """
    try:
        win_rect = win32gui.GetWindowRect(hwnd)
        ext_rect = wintypes.RECT()
        hr = _dwmapi.DwmGetWindowAttribute(
            hwnd,
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(ext_rect),
            ctypes.sizeof(ext_rect),
        )
        if hr != 0:
            return 0, 0, 0, 0

        in_left = ext_rect.left - win_rect[0]
        in_top = ext_rect.top - win_rect[1]
        in_right = win_rect[2] - ext_rect.right
        in_bottom = win_rect[3] - ext_rect.bottom

        if all(0 <= v <= MAX_DWM_INSET_PX for v in (in_left, in_top, in_right, in_bottom)):
            return in_left, in_top, in_right, in_bottom
    except Exception:
        pass
    return 0, 0, 0, 0


def _get_monitor_layout():
    """
    按 EnumDisplayMonitors 枚举顺序返回：
    - monitor_rects: 所有显示器的完整屏幕矩形列表
    - workspace_offset: 主显示器工作区相对屏幕原点的偏移 (dx, dy)，
      用于将 WINDOWPLACEMENT.rcNormalPosition（工作区坐标）校正为屏幕坐标。
    """
    rects = []
    workspace_offset = (0, 0)
    try:
        for h_monitor, _hdc, rect in win32api.EnumDisplayMonitors():
            rects.append((rect[0], rect[1], rect[2], rect[3]))
            info = win32api.GetMonitorInfo(h_monitor)
            if info["Flags"] & win32con.MONITORINFOF_PRIMARY:
                mon = info["Monitor"]
                work = info["Work"]
                workspace_offset = (work[0] - mon[0], work[1] - mon[1])
    except Exception as e:
        logger.warning("枚举显示器矩形失败: %s", e)
    return rects, workspace_offset


def _monitor_index_for_rect(rect, monitor_rects):
    """
    计算窗口矩形所在的显示器索引。
    优先取与窗口交叠面积最大的显示器；无交叠时取中心点最近的显示器。
    """
    if not monitor_rects:
        return 0

    left, top, right, bottom = rect
    best_index = 0
    best_area = 0
    for idx, (m_left, m_top, m_right, m_bottom) in enumerate(monitor_rects):
        inter_w = max(0, min(right, m_right) - max(left, m_left))
        inter_h = max(0, min(bottom, m_bottom) - max(top, m_top))
        area = inter_w * inter_h
        if area > best_area:
            best_area = area
            best_index = idx

    if best_area > 0:
        return best_index

    center_x = (left + right) / 2
    center_y = (top + bottom) / 2
    best_distance = None
    for idx, (m_left, m_top, m_right, m_bottom) in enumerate(monitor_rects):
        dx = max(m_left - center_x, 0, center_x - m_right)
        dy = max(m_top - center_y, 0, center_y - m_bottom)
        distance = dx * dx + dy * dy
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_index = idx
    return best_index


def _get_minimized_window_screen_rect(hwnd, workspace_offset):
    """获取最小化窗口还原后的屏幕坐标矩形（已校正任务栏位于顶/左侧的偏移）。"""
    placement = win32gui.GetWindowPlacement(hwnd)
    normal = placement[4]  # rcNormalPosition（工作区坐标）
    dx, dy = workspace_offset
    return (normal[0] + dx, normal[1] + dy, normal[2] + dx, normal[3] + dy)


def _aumid_matches_browser(app_id, process_name):
    """严格判断 GSMTC 会话的 SourceAppUserModelId 是否属于指定浏览器进程。"""
    if not app_id or not process_name:
        return False
    app_lower = app_id.lower()
    proc_lower = process_name.lower()
    tokens = BROWSER_AUMID_TOKENS.get(proc_lower, (proc_lower.removesuffix(".exe"),))

    if app_lower == proc_lower or app_lower.endswith("\\" + proc_lower) or app_lower.endswith("/" + proc_lower):
        return True

    # 按分隔符拆分 AUMID 段，避免宽松子串误匹配无关应用
    parts = [p for p in re.split(r"[\\/:!_\-\s]+", app_lower) if p]
    for token in tokens:
        if app_lower == token or app_lower.startswith(token + "."):
            return True
        if token in parts:
            return True
        if any(p == token + ".exe" or p.startswith(token + ".") for p in parts):
            return True
    return False


def _is_privacy_media_placeholder(media_title):
    """判断 GSMTC 媒体标题是否为隐私/无痕模式隐藏真实标题的占位文案。"""
    if not media_title:
        return True
    normalized = media_title.strip().lower().rstrip(".。!！")
    if normalized in PRIVACY_MEDIA_PLACEHOLDERS:
        return True
    return any(sub in normalized for sub in PRIVACY_MEDIA_SUBSTRINGS)


def _classify_media_button_name(raw_name):
    """
    将网页 UIA 按钮名称精准归类为 ('play' | 'pause' | None, score)。
    剔除末尾快捷键提示（如 '暂停 (k)' -> '暂停'），过滤播放列表/自动播放等干扰项。
    """
    if not raw_name:
        return None, 0
    cleaned = _UIA_SHORTCUT_SUFFIX_RE.sub("", str(raw_name)).strip().lower()
    if not cleaned or len(cleaned) > 32:
        return None, 0
    if any(kw in cleaned for kw in _UIA_MEDIA_EXCLUDE_KEYWORDS):
        return None, 0
    if cleaned in _UIA_MEDIA_PLAY_EXACT:
        return "play", 2
    if cleaned in _UIA_MEDIA_PAUSE_EXACT:
        return "pause", 2
    if cleaned in _UIA_MEDIA_PLAY_EXTENDED:
        return "play", 1
    if cleaned in _UIA_MEDIA_PAUSE_EXTENDED:
        return "pause", 1
    return None, 0


def _invoke_uia_button(btn, uia_mod):
    """优先调用 UIA InvokePattern，其次 TogglePattern 触发按钮点击。"""
    try:
        inv_pat = btn.GetCurrentPattern(UIA_INVOKE_PATTERN_ID)
        if inv_pat:
            inv_pat.QueryInterface(uia_mod.IUIAutomationInvokePattern).Invoke()
            return True
    except Exception:
        pass
    try:
        tog_pat = btn.GetCurrentPattern(UIA_TOGGLE_PATTERN_ID)
        if tog_pat:
            tog_pat.QueryInterface(uia_mod.IUIAutomationTogglePattern).Toggle()
            return True
    except Exception:
        pass
    return False


def _select_browser_gsmtc_sessions(session_entries, selected_titles):
    """
    从同浏览器的 GSMTC 会话中精准筛选目标会话，兼容隐私/无痕模式的占位标题。
    session_entries: [(session, media_title_lower), ...]
    selected_titles: [window_title_lower, ...]
    """
    if not session_entries:
        return []
    if len(session_entries) == 1 or not selected_titles:
        return [s for s, _ in session_entries]

    # 统计重复媒体标题，自动识别不同系统语言下的隐私占位文案
    title_freq = {}
    for _, mtitle in session_entries:
        if mtitle:
            title_freq[mtitle] = title_freq.get(mtitle, 0) + 1

    named_entries = []
    placeholder_sessions = []
    for session, mtitle in session_entries:
        is_explicit_placeholder = _is_privacy_media_placeholder(mtitle)
        is_repeated_unmatched = (
            bool(mtitle)
            and title_freq.get(mtitle, 0) >= 2
            and not any(mtitle in wt or wt in mtitle for wt in selected_titles if wt)
        )
        if is_explicit_placeholder or is_repeated_unmatched:
            placeholder_sessions.append(session)
        else:
            named_entries.append((session, mtitle))

    matched_named_sessions = []
    matched_title_indices = set()
    for session, mtitle in named_entries:
        hit_indices = [
            idx
            for idx, wt in enumerate(selected_titles)
            if wt and (mtitle in wt or wt in mtitle)
        ]
        if hit_indices:
            matched_named_sessions.append(session)
            matched_title_indices.update(hit_indices)

    # 若所有选中窗口均已匹配到具名普通会话，则仅控制这些普通会话，不误触隐私窗口
    has_unmatched_windows = len(matched_title_indices) < len(selected_titles)
    if not has_unmatched_windows:
        return matched_named_sessions

    # 若存在未匹配到具名会话的选中窗口（典型为隐私模式窗口），纳入隐私占位会话，
    # 同时不波及未选中的其他具名普通窗口
    result = list(matched_named_sessions)
    if placeholder_sessions:
        result.extend(placeholder_sessions)
    elif not result:
        return [s for s, _ in session_entries]
    return result


def _session_id_matches_process(session_id, target_names):
    """按路径段边界匹配 WASAPI Session Identifier，避免短进程名误伤其他应用。"""
    if not session_id:
        return False
    sid_lower = session_id.lower()
    for name in target_names:
        # 典型 SessionIdentifier 包含 ...\chrome.exe%b... 或 ...\msedge.exe
        if f"\\{name}" in sid_lower or f"/{name}" in sid_lower:
            return True
    return False


def _compute_layout_rects(
    work_rect,
    num_windows,
    rows=0,
    cols=0,
    gap=DEFAULT_GAP,
    layout_mode="grid",
    main_ratio=0.6,
):
    """
    根据排版模式计算每个窗口在工作区内的目标矩形 [(x, y, width, height), ...]。
    支持：
    - grid: 均分网格（支持自定义行列与自动扩行防越界）
    - master-left: 左主右副（第 1 窗占左侧主区，其余纵向堆叠于右侧）
    - master-top: 上主下副（第 1 窗占上方主区，其余横向平铺于下方）
    """
    left, top, right, bottom = work_rect
    work_width = max(1, right - left)
    work_height = max(1, bottom - top)
    gap = max(0, int(gap))
    mode = str(layout_mode or "grid").lower()
    if mode not in VALID_LAYOUT_MODES:
        mode = "grid"
    ratio = min(0.8, max(0.4, float(main_ratio)))

    if num_windows <= 0:
        return []

    if mode in ("master-left", "master-top"):
        if num_windows == 1:
            return [(left, top, work_width, work_height)]

        sub_count = num_windows - 1
        if mode == "master-left":
            avail_w = max(2, work_width - gap)
            main_w = max(1, int(round(avail_w * ratio)))
            side_w = max(1, avail_w - main_w)
            side_h = max(1, (work_height - (sub_count - 1) * gap) // sub_count)
            rects = [(left, top, main_w, work_height)]
            side_x = left + main_w + gap
            for k in range(sub_count):
                # 最后一个副窗吸收整除余数，底边齐平
                y = top + k * (side_h + gap)
                h = (bottom - y) if k == sub_count - 1 else side_h
                rects.append((side_x, y, side_w, max(1, h)))
            return rects

        avail_h = max(2, work_height - gap)
        main_h = max(1, int(round(avail_h * ratio)))
        sub_h = max(1, avail_h - main_h)
        sub_w = max(1, (work_width - (sub_count - 1) * gap) // sub_count)
        rects = [(left, top, work_width, main_h)]
        sub_y = top + main_h + gap
        for k in range(sub_count):
            x = left + k * (sub_w + gap)
            w = (right - x) if k == sub_count - 1 else sub_w
            rects.append((x, sub_y, max(1, w), sub_h))
        return rects

    rows = int(rows)
    cols = int(cols)
    if rows <= 0 and cols <= 0:
        cols = int(math.ceil(math.sqrt(num_windows)))
        rows = int(math.ceil(num_windows / cols))
    elif rows <= 0:
        rows = int(math.ceil(num_windows / cols))
    elif cols <= 0:
        cols = int(math.ceil(num_windows / rows))
    elif rows * cols < num_windows:
        rows = int(math.ceil(num_windows / cols))

    cell_width = max(1, (work_width - (cols - 1) * gap) // cols)
    cell_height = max(1, (work_height - (rows - 1) * gap) // rows)

    rects = []
    for idx in range(num_windows):
        row = idx // cols
        col = idx % cols
        x = left + col * (cell_width + gap)
        y = top + row * (cell_height + gap)
        rects.append((x, y, cell_width, cell_height))
    return rects


def _is_access_denied(exc):
    """判断异常是否为 Windows UIPI / 权限不足（ERROR_ACCESS_DENIED = 5）。"""
    return getattr(exc, "winerror", None) == ERROR_ACCESS_DENIED


# ============================================================
# PyWebView 后端接口
# ============================================================
class Api:
    """PyWebView 暴露给前端的接口类。

    注意：所有实例属性及内部方法均以下划线开头，避免暴露给前端或触发 COM 反射。
    """

    def __init__(self):
        self._window = None
        self._self_hwnd = None
        self._snapshot_stack = []  # 排列前快照栈: [[{"hwnd": int, "placement": tuple}], ...]
        self._resize_lock = threading.Lock()
        self._backup_lock = threading.Lock()
        self._backup_generation = 0  # 清空时自增，防止在途 UIA 后台线程回写已销毁记录

    def _set_window(self, window):
        self._window = window

    def _set_self_hwnd(self, hwnd):
        self._self_hwnd = int(hwnd) if hwnd else None

    # ----------------------------------------------------------
    # 窗口自身控制与配置
    # ----------------------------------------------------------
    def get_ui_config(self):
        """向前端下发统一的窗口尺寸与版本配置，避免前后端硬编码漂移。"""
        return {
            "app_version": APP_VERSION,
            "collapsed_width": COLLAPSED_WIDTH,
            "collapsed_height": COLLAPSED_HEIGHT,
            "expanded_width": EXPANDED_WIDTH,
            "expanded_height": EXPANDED_HEIGHT,
            "min_collapsed_width": MIN_COLLAPSED_WIDTH,
            "min_expanded_width": MIN_EXPANDED_WIDTH,
            "min_expanded_height": MIN_EXPANDED_HEIGHT,
            "default_gap": DEFAULT_GAP,
        }

    def get_memory_status(self):
        """返回系统实时物理内存剩余量、占用率及预警等级（normal/warn/danger）。"""
        return _read_system_memory_status()

    def resize_window(self, width, height):
        """动态调整悬浮窗大小。"""
        if self._window:
            self._window.resize(int(width), int(height))
            return True
        return False

    def start_window_resize(self, edge, is_expanded=True):
        """
        无边框窗口 8 方向原生流畅拖拽缩放（单线程 120Hz 物理像素跟随，零 IPC 洪峰）。
        释放鼠标左键后退出循环并返回最终逻辑宽高供前端记忆。
        """
        edge = str(edge or "").lower()
        if edge not in VALID_RESIZE_EDGES:
            return {"ok": False}

        hwnd = self._self_hwnd
        if not hwnd or not win32gui.IsWindow(hwnd):
            return {"ok": False}

        if not self._resize_lock.acquire(blocking=False):
            return {"ok": False}

        try:
            scale = _get_window_dpi(hwnd) / 96.0
            start_cx, start_cy = win32api.GetCursorPos()
            start_left, start_top, start_right, start_bottom = win32gui.GetWindowRect(hwnd)

            is_expanded = bool(is_expanded)
            min_w = int(round((MIN_EXPANDED_WIDTH if is_expanded else MIN_COLLAPSED_WIDTH) * scale))
            min_h = int(round((MIN_EXPANDED_HEIGHT if is_expanded else COLLAPSED_HEIGHT) * scale))
            locked_h = None if is_expanded else int(round(COLLAPSED_HEIGHT * scale))

            last_cx, last_cy = start_cx, start_cy
            cur_w = start_right - start_left
            cur_h = start_bottom - start_top

            while win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000:
                cx, cy = win32api.GetCursorPos()
                if cx != last_cx or cy != last_cy:
                    last_cx, last_cy = cx, cy
                    dx = cx - start_cx
                    dy = cy - start_cy

                    new_left = start_left
                    new_top = start_top
                    new_right = start_right
                    new_bottom = start_bottom

                    if "w" in edge:
                        new_left = min(start_left + dx, start_right - min_w)
                    if "e" in edge:
                        new_right = max(start_right + dx, start_left + min_w)

                    if locked_h is not None:
                        new_bottom = new_top + locked_h
                    else:
                        if "n" in edge:
                            new_top = min(start_top + dy, start_bottom - min_h)
                        if "s" in edge:
                            new_bottom = max(start_bottom + dy, start_top + min_h)

                    cur_w = max(min_w, new_right - new_left)
                    cur_h = max(min_h, new_bottom - new_top)

                    win32gui.SetWindowPos(
                        hwnd,
                        0,
                        int(new_left),
                        int(new_top),
                        int(cur_w),
                        int(cur_h),
                        win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE,
                    )
                time.sleep(RESIZE_POLL_INTERVAL_SEC)

            final_rect = win32gui.GetWindowRect(hwnd)
            final_scale = _get_window_dpi(hwnd) / 96.0
            return {
                "ok": True,
                "width": int(round((final_rect[2] - final_rect[0]) / final_scale)),
                "height": int(round((final_rect[3] - final_rect[1]) / final_scale)),
            }
        except Exception as e:
            logger.debug("拖拽调整窗口大小失败: %s", e)
            return {"ok": False}
        finally:
            self._resize_lock.release()

    def minimize_app(self):
        """最小化本悬浮工具窗口。"""
        if self._window:
            self._window.minimize()
            return True
        return False

    def close_app(self):
        """彻底退出本悬浮工具程序。"""
        if self._window:
            self._window.destroy()
            return True
        return False

    # ----------------------------------------------------------
    # 显示器与浏览器窗口枚举
    # ----------------------------------------------------------
    def get_monitors(self):
        """获取系统显示器列表及其工作区（避开任务栏）。"""
        monitors = []
        try:
            display_monitors = win32api.EnumDisplayMonitors()
            for idx, (h_monitor, _, _) in enumerate(display_monitors):
                info = win32api.GetMonitorInfo(h_monitor)
                work = info["Work"]  # [left, top, right, bottom]
                is_primary = bool(info["Flags"] & win32con.MONITORINFOF_PRIMARY)
                monitors.append({
                    "index": idx,
                    "name": f"显示器 {idx + 1}" + (" (主)" if is_primary else ""),
                    "short_name": f"显示器 {idx + 1}",
                    "width": work[2] - work[0],
                    "height": work[3] - work[1],
                    "left": work[0],
                    "top": work[1],
                    "is_primary": is_primary,
                })
        except Exception as e:
            logger.error("获取显示器失败: %s", e)
        return monitors

    def get_windows(self):
        """
        枚举当前虚拟桌面下所有可见的浏览器窗口（含浏览器视频弹窗与画中画窗口）。
        自动排除本进程、其他虚拟桌面/隐身窗口及非浏览器应用。
        """
        results = []
        monitor_rects, workspace_offset = _get_monitor_layout()
        pid_name_cache = {}

        def enum_handler(hwnd, _extra):
            try:
                # 1. 窗口必须可见
                if not win32gui.IsWindowVisible(hwnd):
                    return

                # 2. 排除子窗口
                style = win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE)
                if style & win32con.WS_CHILD:
                    return

                # 3. 标题不能为空（同时过滤浏览器下拉菜单/无标题内部浮层）
                title = win32gui.GetWindowText(hwnd)
                if not title or not title.strip():
                    return

                # 4. 排除浏览器内部消息/提示辅助类
                class_name = win32gui.GetClassName(hwnd)
                if class_name in BROWSER_EXCLUDED_CLASSES:
                    return

                # 5. 排除其他虚拟桌面及 DWM 隐身窗口
                if _is_window_cloaked(hwnd):
                    return

                # 6. 按 PID 排除自身并限定为浏览器进程白名单
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if not pid or pid == _CURRENT_PID:
                    return

                if pid not in pid_name_cache:
                    pid_name_cache[pid] = _safe_get_process_name(pid)
                process_name = pid_name_cache[pid]
                if not process_name or process_name.lower() not in BROWSER_PROCESS_NAMES:
                    return

                # 7. 尺寸过滤（仅针对非最小化窗口，保留画中画/小弹窗）并计算显示器索引
                is_minimized = bool(win32gui.IsIconic(hwnd))
                if is_minimized:
                    rect = _get_minimized_window_screen_rect(hwnd, workspace_offset)
                else:
                    rect = win32gui.GetWindowRect(hwnd)
                    width = rect[2] - rect[0]
                    height = rect[3] - rect[1]
                    if width < MIN_WINDOW_WIDTH or height < MIN_WINDOW_HEIGHT:
                        return

                results.append({
                    "hwnd": hwnd,
                    "title": title,
                    "process_name": process_name,
                    "pid": pid,
                    "monitor_index": _monitor_index_for_rect(rect, monitor_rects),
                })
            except Exception as win_ex:
                # 单窗口在枚举中途关闭时仅跳过该窗口，避免中止整体枚举
                logger.debug("跳过枚举异常窗口 %s: %s", hwnd, win_ex)

        try:
            win32gui.EnumWindows(enum_handler, None)
        except Exception as e:
            logger.error("遍历浏览器窗口失败: %s", e)
        return results

    # ----------------------------------------------------------
    # 窗口排列（支持网格平铺 / 左主右副 / 上主下副 + DWM 边框补偿 + 跨 DPI 校准）
    # ----------------------------------------------------------
    def arrange_windows(
        self,
        hwnds,
        monitor_index,
        rows=0,
        cols=0,
        gap=DEFAULT_GAP,
        layout_mode="grid",
        main_ratio=0.6,
        save_backup=False,
    ):
        """
        将选中的浏览器窗口按指定模式排布在目标显示器的工作区中。
        支持网格平铺（自定义行列）、左主右副与上主下副（自定义主窗占比）、
        DWM 不可见边框补偿及跨 DPI 精准定位。
        """
        if not hwnds:
            return {"ok": False, "arranged": 0, "denied": 0, "reason": "empty"}

        valid_hwnds = []
        for h in hwnds:
            try:
                hwnd = int(h)
                if win32gui.IsWindow(hwnd):
                    valid_hwnds.append(hwnd)
            except Exception:
                continue

        if not valid_hwnds:
            return {"ok": False, "arranged": 0, "denied": 0, "reason": "no_valid_windows"}

        try:
            monitors = win32api.EnumDisplayMonitors()
            if not monitors:
                logger.error("排列窗口失败: 未检测到任何显示器")
                return {"ok": False, "arranged": 0, "denied": 0, "reason": "no_monitors"}

            monitor_index = int(monitor_index)
            if monitor_index < 0 or monitor_index >= len(monitors):
                monitor_index = 0

            h_monitor = monitors[monitor_index][0]
            info = win32api.GetMonitorInfo(h_monitor)
            work_rect = info["Work"]

            num_windows = len(valid_hwnds)
            target_rects = _compute_layout_rects(
                work_rect,
                num_windows,
                rows=rows,
                cols=cols,
                gap=gap,
                layout_mode=layout_mode,
                main_ratio=main_ratio,
            )

            # 所有校验通过后再记录排列前快照，防止失败覆盖有效快照
            self._save_snapshot(valid_hwnds)

            arranged_hwnds = []
            denied = 0
            for hwnd, (target_x, target_y, cell_width, cell_height) in zip(
                valid_hwnds, target_rects
            ):
                try:
                    if not win32gui.IsWindow(hwnd):
                        continue

                    # 同时还原最小化与最大化窗口，避免残留最大化状态导致定位错乱
                    if win32gui.IsIconic(hwnd) or _is_window_maximized(hwnd):
                        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

                    dpi_before = _get_window_dpi(hwnd)
                    self._position_window_with_dwm_compensation(
                        hwnd, target_x, target_y, cell_width, cell_height
                    )

                    # 跨不同 DPI 缩放的显示器移动后，Windows 可能通过 WM_DPICHANGED 改写尺寸，二次校准
                    dpi_after = _get_window_dpi(hwnd)
                    if dpi_after != dpi_before:
                        self._position_window_with_dwm_compensation(
                            hwnd, target_x, target_y, cell_width, cell_height
                        )

                    arranged_hwnds.append(hwnd)
                except Exception as win_ex:
                    if _is_access_denied(win_ex):
                        denied += 1
                    logger.warning("排列窗口 %s 失败: %s", hwnd, win_ex)

            # 排列完成后立刻将本批排好窗口提到桌面最前展示，并保持本工具悬浮条位于最顶层
            for hwnd in arranged_hwnds:
                try:
                    if win32gui.IsWindow(hwnd):
                        self._raise_window_to_front(hwnd)
                except Exception as raise_ex:
                    logger.debug("前置展示窗口 %s 失败: %s", hwnd, raise_ex)

            if self._self_hwnd and win32gui.IsWindow(self._self_hwnd):
                try:
                    win32gui.SetWindowPos(
                        self._self_hwnd,
                        win32con.HWND_TOPMOST,
                        0,
                        0,
                        0,
                        0,
                        win32con.SWP_NOMOVE
                        | win32con.SWP_NOSIZE
                        | win32con.SWP_NOACTIVATE,
                    )
                except Exception:
                    pass

            # 若用户开启了崩溃恢复备份，立即落盘标题/编号快照并异步用 UIA 补抓地址栏 URL
            if save_backup and arranged_hwnds:
                self._record_session_backup_async(
                    arranged_hwnds=arranged_hwnds,
                    monitor_index=monitor_index,
                    layout_mode=layout_mode,
                    rows=rows,
                    cols=cols,
                    gap=gap,
                    main_ratio=main_ratio,
                )

            return {
                "ok": len(arranged_hwnds) > 0,
                "arranged": len(arranged_hwnds),
                "arranged_hwnds": arranged_hwnds,
                "monitor_index": monitor_index,
                "denied": denied,
                "total": num_windows,
                "snapshot_depth": len(self._snapshot_stack),
            }
        except Exception as e:
            logger.error("排列窗口失败: %s", e)
            return {
                "ok": False,
                "arranged": 0,
                "arranged_hwnds": [],
                "denied": 0,
                "reason": "error",
            }

    @staticmethod
    def _raise_window_to_front(hwnd):
        """
        通过短瞬 TOPMOST -> NOTOPMOST 穿透 Windows 前台 Z-order 限制，
        将排好窗口立刻提到所有普通桌面窗口最前面（保留画中画原有的置顶属性）。
        """
        was_topmost = bool(
            win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            & win32con.WS_EX_TOPMOST
        )
        flags = (
            win32con.SWP_NOMOVE
            | win32con.SWP_NOSIZE
            | win32con.SWP_SHOWWINDOW
            | win32con.SWP_NOACTIVATE
        )
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, 0, 0, 0, 0, flags)
        if not was_topmost:
            win32gui.SetWindowPos(hwnd, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)

    @staticmethod
    def _position_window_with_dwm_compensation(hwnd, x, y, width, height):
        """按 DWM 不可见边框内缩量补偿坐标，使窗口可见边缘精确贴合目标网格。"""
        in_left, in_top, in_right, in_bottom = _get_dwm_frame_insets(hwnd)
        win32gui.SetWindowPos(
            hwnd,
            win32con.HWND_TOP,
            x - in_left,
            y - in_top,
            max(1, width + in_left + in_right),
            max(1, height + in_top + in_bottom),
            win32con.SWP_SHOWWINDOW,
        )

    # ----------------------------------------------------------
    # 一键还原（GetWindowPlacement / SetWindowPlacement 多步快照栈）
    # ----------------------------------------------------------
    def _save_snapshot(self, hwnds):
        """将排列前各窗口完整的 WINDOWPLACEMENT 压入撤销栈（含正常位置及最小化/最大化状态）。"""
        snapshot = []
        for hwnd in hwnds:
            try:
                if not win32gui.IsWindow(hwnd):
                    continue
                placement = win32gui.GetWindowPlacement(hwnd)
                snapshot.append({"hwnd": hwnd, "placement": placement})
            except Exception as e:
                logger.warning("记录窗口 %s 快照失败: %s", hwnd, e)
        if snapshot:
            self._snapshot_stack.append(snapshot)
            if len(self._snapshot_stack) > MAX_SNAPSHOT_STACK:
                self._snapshot_stack.pop(0)
            logger.debug(
                "已压入 %d 个窗口的排列前快照（当前栈深 %d）",
                len(snapshot),
                len(self._snapshot_stack),
            )

    def restore_windows(self):
        """弹出并还原最近一次排列快照（支持多批分屏后的逐级撤销还原）。"""
        if not self._snapshot_stack:
            return {
                "ok": False,
                "restored": 0,
                "restored_hwnds": [],
                "remaining_snapshots": 0,
                "denied": 0,
                "reason": "no_snapshot",
            }

        snapshot = self._snapshot_stack.pop()
        restored_hwnds = []
        denied = 0
        for item in snapshot:
            hwnd = item["hwnd"]
            placement = item["placement"]
            try:
                if not win32gui.IsWindow(hwnd):
                    continue
                dpi_before = _get_window_dpi(hwnd)
                win32gui.SetWindowPlacement(hwnd, placement)
                # 跨 DPI 还原非最小化窗口时二次校准，确保尺寸精确
                if placement[1] != win32con.SW_SHOWMINIMIZED:
                    dpi_after = _get_window_dpi(hwnd)
                    if dpi_after != dpi_before:
                        win32gui.SetWindowPlacement(hwnd, placement)
                restored_hwnds.append(hwnd)
            except Exception as e:
                if _is_access_denied(e):
                    denied += 1
                logger.warning("还原窗口 %s 失败: %s", hwnd, e)

        logger.debug(
            "已还原 %d 个窗口（权限拒绝 %d 个，剩余快照 %d）",
            len(restored_hwnds),
            denied,
            len(self._snapshot_stack),
        )
        return {
            "ok": len(restored_hwnds) > 0,
            "restored": len(restored_hwnds),
            "restored_hwnds": restored_hwnds,
            "remaining_snapshots": len(self._snapshot_stack),
            "denied": denied,
        }

    # ----------------------------------------------------------
    # 浏览器音视频播放/暂停控制（UIA 单窗直控优先 + GSMTC 兼容隐私模式 + 顶层 WM_APPCOMMAND 回退）
    # ----------------------------------------------------------
    def control_media(self, hwnds, action):
        """
        一键播放/暂停选中浏览器窗口（含隐私/无痕模式多窗口与弹窗视频）的音视频：
        1. 优先通过 Windows UI Automation 定位各浏览器窗口网页文档内的播放/暂停控件并在后台直控，
           解决 Chrome/Edge 全局仅注册单个 GSMTC 会话及隐私模式下无法区分多窗口的问题；
           若某窗口当前按钮已处于目标状态的反向提示（如点击暂停时已显示“播放”），标记为已满足不误触。
        2. 仅对 UIA 未识别出播放器控件的剩余窗口，走严格匹配浏览器 AUMID 的 GSMTC（支持隐私占位符）。
        3. 仅对 GSMTC 也未命中的剩余窗口，向顶层句柄发送单次 WM_APPCOMMAND 作为最后回退。
        """
        if not hwnds:
            return {"ok": False, "reason": "empty"}

        action = str(action).lower()
        command = MEDIA_COMMAND_MAP.get(action)
        if not command:
            return {"ok": False, "reason": "invalid_action"}

        valid_hwnds = []
        for h in hwnds:
            try:
                hwnd = int(h)
                if win32gui.IsWindow(hwnd):
                    valid_hwnds.append(hwnd)
            except Exception:
                continue

        if not valid_hwnds:
            return {"ok": False, "reason": "no_valid_windows"}

        uia_controlled, uia_satisfied = self._uia_control_browsers(valid_hwnds, action)
        handled_set = uia_controlled | uia_satisfied
        remaining_hwnds = [h for h in valid_hwnds if h not in handled_set]

        gsmtc_count = 0
        gsmtc_satisfied = 0
        matched_browsers = set()
        if remaining_hwnds:
            gsmtc_count, gsmtc_satisfied, matched_browsers = self._gsmtc_control_browsers(
                remaining_hwnds, action
            )

        # 仅对 UIA 与 GSMTC 均未命中的浏览器窗口执行单次顶层 WM_APPCOMMAND 回退
        fallback_count = 0
        pid_cache = {}
        for hwnd in remaining_hwnds:
            _pid, pname = _resolve_window_process(hwnd, pid_cache)
            if pname and pname.lower() in matched_browsers:
                continue
            if self._send_window_media_command(hwnd, command):
                fallback_count += 1

        total_hits = (
            len(uia_controlled)
            + len(uia_satisfied)
            + gsmtc_count
            + gsmtc_satisfied
            + fallback_count
        )
        logger.debug(
            "浏览器媒体控制 action=%s uia=%d uia_ok=%d gsmtc=%d gsmtc_ok=%d fallback=%d",
            action,
            len(uia_controlled),
            len(uia_satisfied),
            gsmtc_count,
            gsmtc_satisfied,
            fallback_count,
        )
        return {
            "ok": total_hits > 0,
            "uia": len(uia_controlled),
            "uia_already": len(uia_satisfied),
            "gsmtc": gsmtc_count,
            "gsmtc_already": gsmtc_satisfied,
            "fallback": fallback_count,
        }

    def _uia_control_browsers(self, hwnds, action):
        """
        在后台通过 UIA 遍历每个浏览器窗口的网页 Document 节点并精准触发播放/暂停按钮。
        返回 (成功触发控制的 hwnd 集合, 已处于目标状态无需触发的 hwnd 集合)。
        """
        controlled = set()
        already_satisfied = set()
        pid_cache = {}
        browser_hwnds = []
        for hwnd in hwnds:
            _pid, pname = _resolve_window_process(hwnd, pid_cache)
            if pname and pname.lower() in BROWSER_PROCESS_NAMES:
                browser_hwnds.append(hwnd)

        if not browser_hwnds:
            return controlled, already_satisfied

        try:
            with _com_initialized():
                uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
                uia = comtypes.CoCreateInstance(
                    uia_mod.CUIAutomation._reg_clsid_,
                    interface=uia_mod.IUIAutomation,
                    clsctx=comtypes.CLSCTX_INPROC_SERVER,
                )
                cond_doc = uia.CreatePropertyCondition(
                    UIA_CONTROL_TYPE_PROPERTY_ID, UIA_DOCUMENT_CONTROL_TYPE_ID
                )
                cond_btn = uia.CreatePropertyCondition(
                    UIA_CONTROL_TYPE_PROPERTY_ID, UIA_BUTTON_CONTROL_TYPE_ID
                )

                docs_by_hwnd = {}
                need_retry = []
                for hwnd in browser_hwnds:
                    try:
                        elem = uia.ElementFromHandle(hwnd)
                        if not elem:
                            continue
                        docs = elem.FindAll(UIA_TREE_SCOPE_DESCENDANTS, cond_doc)
                        if docs and docs.Length > 0:
                            docs_by_hwnd[hwnd] = docs
                        else:
                            need_retry.append(hwnd)
                    except Exception:
                        continue

                # 首次触达 Chromium 窗口会异步唤醒网页无障碍树，统一短等一次后复查
                if need_retry:
                    time.sleep(UIA_MEDIA_WAKE_WAIT_SEC)
                    for hwnd in need_retry:
                        try:
                            if not win32gui.IsWindow(hwnd):
                                continue
                            elem = uia.ElementFromHandle(hwnd)
                            if not elem:
                                continue
                            docs = elem.FindAll(UIA_TREE_SCOPE_DESCENDANTS, cond_doc)
                            if docs and docs.Length > 0:
                                docs_by_hwnd[hwnd] = docs
                        except Exception:
                            continue

                for hwnd, docs in docs_by_hwnd.items():
                    is_iconic = bool(win32gui.IsIconic(hwnd))
                    seen_rids = set()
                    action_candidates = []
                    has_opposite = False

                    for doc_idx in range(min(docs.Length, UIA_MAX_DOCS_PER_WINDOW)):
                        try:
                            doc = docs.GetElement(doc_idx)
                            btns = doc.FindAll(UIA_TREE_SCOPE_DESCENDANTS, cond_btn)
                            if not btns:
                                continue
                            for btn_idx in range(min(btns.Length, UIA_MAX_BUTTONS_PER_DOC)):
                                try:
                                    btn = btns.GetElement(btn_idx)
                                    try:
                                        rid = tuple(btn.GetRuntimeId())
                                    except Exception:
                                        rid = (doc_idx, btn_idx)
                                    if rid in seen_rids:
                                        continue
                                    seen_rids.add(rid)

                                    try:
                                        if not btn.CurrentIsEnabled:
                                            continue
                                    except Exception:
                                        pass

                                    btn_action, base_score = _classify_media_button_name(
                                        btn.CurrentName
                                    )
                                    if not btn_action:
                                        continue

                                    offscreen = False
                                    try:
                                        offscreen = bool(btn.CurrentIsOffscreen)
                                    except Exception:
                                        pass

                                    if btn_action == action:
                                        vis_bonus = 2 if (not offscreen or is_iconic) else 0
                                        action_candidates.append(
                                            (base_score + vis_bonus, btn)
                                        )
                                    else:
                                        if not offscreen or is_iconic:
                                            has_opposite = True
                                except Exception:
                                    continue
                        except Exception:
                            continue

                    if action_candidates:
                        action_candidates.sort(key=lambda item: item[0], reverse=True)
                        for _score, target_btn in action_candidates:
                            if _invoke_uia_button(target_btn, uia_mod):
                                controlled.add(hwnd)
                                break
                    elif has_opposite:
                        already_satisfied.add(hwnd)
        except Exception as ex:
            logger.debug("UIA 浏览器媒体控制初始化或扫描失败: %s", ex)

        return controlled, already_satisfied

    @staticmethod
    def _send_window_media_command(hwnd, command):
        """向单个浏览器顶层窗口发送一次绝对 WM_APPCOMMAND（不广播子窗口，避免重复冒泡）。"""
        lparam = (command & 0xFFFF) << 16
        try:
            _res, app_handled = win32gui.SendMessageTimeout(
                hwnd,
                WM_APPCOMMAND,
                hwnd,
                lparam,
                win32con.SMTO_ABORTIFHUNG,
                SEND_MESSAGE_TIMEOUT_MS,
            )
            return bool(app_handled)
        except Exception as e:
            logger.debug("向窗口 %s 发送 WM_APPCOMMAND 失败: %s", hwnd, e)
            return False

    def _gsmtc_control_browsers(self, hwnds, action):
        """
        通过 Windows GSMTC 控制选中浏览器的音视频会话。
        返回 (成功控制的会话数, 已处于目标状态的会话数, 已命中 GSMTC 的浏览器进程名集合)。
        """
        pid_cache = {}
        browser_titles = {}  # process_name_lower -> list[title_lower]
        for hwnd in hwnds:
            _pid, pname = _resolve_window_process(hwnd, pid_cache)
            if not pname:
                continue
            pname_lower = pname.lower()
            if pname_lower not in BROWSER_PROCESS_NAMES:
                continue
            try:
                title = (win32gui.GetWindowText(hwnd) or "").strip().lower()
            except Exception:
                title = ""
            browser_titles.setdefault(pname_lower, []).append(title)

        if not browser_titles:
            return 0, 0, set()

        async def _run():
            try:
                from winrt.windows.media.control import (
                    GlobalSystemMediaTransportControlsSessionManager,
                )

                manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
                sessions = list(manager.get_sessions())
                if not sessions:
                    return 0, 0, set()

                # 按浏览器进程名分组匹配到的 GSMTC 会话
                sessions_by_browser = {b: [] for b in browser_titles}
                for session in sessions:
                    try:
                        app_id = session.source_app_user_model_id or ""
                        for b_proc in browser_titles:
                            if _aumid_matches_browser(app_id, b_proc):
                                sessions_by_browser[b_proc].append(session)
                                break
                    except Exception as session_ex:
                        logger.debug("读取 GSMTC 会话标识失败: %s", session_ex)

                target_sessions = []
                matched_browsers = set()
                for b_proc, matched_sessions in sessions_by_browser.items():
                    if not matched_sessions:
                        continue
                    matched_browsers.add(b_proc)
                    titles = [t for t in browser_titles[b_proc] if t]
                    session_entries = []
                    for session in matched_sessions:
                        media_title = ""
                        try:
                            props = await session.try_get_media_properties_async()
                            if props and props.title:
                                media_title = props.title.strip().lower()
                        except Exception:
                            pass
                        session_entries.append((session, media_title))

                    selected_for_browser = _select_browser_gsmtc_sessions(
                        session_entries, titles
                    )
                    target_sessions.extend(selected_for_browser)

                tasks = []
                already_ok_count = 0
                for session in target_sessions:
                    try:
                        info = session.get_playback_info()
                        controls = info.controls if info else None
                        status = info.playback_status if info else None
                        if action == "play":
                            if status == 4:  # 4 = PLAYING
                                already_ok_count += 1
                            elif (
                                controls
                                and not controls.is_play_enabled
                                and controls.is_play_pause_toggle_enabled
                            ):
                                tasks.append(session.try_toggle_play_pause_async())
                            else:
                                tasks.append(session.try_play_async())
                        elif action == "pause":
                            if status in (3, 5):  # 3 = STOPPED, 5 = PAUSED
                                already_ok_count += 1
                            elif (
                                controls
                                and not controls.is_pause_enabled
                                and controls.is_play_pause_toggle_enabled
                            ):
                                tasks.append(session.try_toggle_play_pause_async())
                            else:
                                tasks.append(session.try_pause_async())
                    except Exception as ex:
                        logger.warning("创建 GSMTC 控制任务失败: %s", ex)

                ok_count = 0
                if tasks:
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    ok_count = sum(1 for r in results if r is True)
                return ok_count, already_ok_count, matched_browsers
            except Exception as ex:
                logger.error("GSMTC 浏览器媒体控制失败: %s", ex)
                return 0, 0, set()

        try:
            return asyncio.run(_run())
        except Exception as e:
            logger.error("运行异步媒体控制失败: %s", e)
            return 0, 0, set()

    # ----------------------------------------------------------
    # 浏览器进程级静音与音量控制（纯 WASAPI，已补齐 COM 线程初始化）
    # ----------------------------------------------------------
    def _collect_browser_targets(self, hwnds, include_all_browsers=False):
        """从选中窗口句柄收集浏览器目标 (target_pids, target_names)；可选扩展为全部受管浏览器。"""
        pid_cache = {}
        target_pids = set()
        target_names = set()
        for h in hwnds or ():
            try:
                hwnd = int(h)
            except Exception:
                continue
            pid, pname = _resolve_window_process(hwnd, pid_cache)
            if pid:
                target_pids.add(pid)
            if pname and pname.lower() in BROWSER_PROCESS_NAMES:
                target_names.add(pname.lower())
        if include_all_browsers:
            target_names.update(BROWSER_PROCESS_NAMES)
        return target_pids, target_names

    def _iter_matching_audio_sessions(self, target_pids, target_names):
        """
        枚举所有活跃输出设备上匹配选中浏览器进程的 WASAPI AudioSession。
        调用方必须位于 `_com_initialized()` 上下文中。
        """
        device_enumerator = AudioUtilities.GetDeviceEnumerator()
        devices = device_enumerator.EnumAudioEndpoints(0, 1)  # 0=Render, 1=Active
        pid_cache = {}

        for i in range(devices.GetCount()):
            try:
                device = devices.Item(i)
                session_manager = device.Activate(
                    IAudioSessionManager2._iid_, comtypes.CLSCTX_ALL, None
                )
                if not session_manager:
                    continue
                session_manager = session_manager.QueryInterface(IAudioSessionManager2)
                session_enumerator = session_manager.GetSessionEnumerator()
                if not session_enumerator:
                    continue

                for j in range(session_enumerator.GetCount()):
                    try:
                        session = session_enumerator.GetSession(j)
                        if not session:
                            continue
                        ctl2 = session.QueryInterface(IAudioSessionControl2)
                        if not ctl2:
                            continue

                        control = AudioSession(ctl2)
                        sess_pid = getattr(control, "ProcessId", 0) or 0
                        pname = self._session_process_name(control, pid_cache)
                        session_id = ""
                        try:
                            session_id = control.Identifier or ""
                        except Exception:
                            pass

                        matched = (sess_pid in target_pids) or (
                            bool(pname) and pname.lower() in target_names
                        )
                        if not matched and target_names:
                            matched = _session_id_matches_process(session_id, target_names)

                        if matched:
                            yield control
                    except Exception as sess_ex:
                        logger.debug("读取音频设备[%d]会话[%d]失败: %s", i, j, sess_ex)
            except Exception as dev_ex:
                logger.debug("读取音频设备[%d]失败: %s", i, dev_ex)

    def get_audio_state(self, hwnds=None, all_windows=False):
        """查询目标浏览器窗口所属进程在 WASAPI 中的实时静音状态与平均音量（0~100）。"""
        all_windows = bool(all_windows)
        if not hwnds and not all_windows:
            return {"has_session": False, "is_muted": False, "volume": 100, "count": 0}

        target_pids, target_names = self._collect_browser_targets(
            hwnds, include_all_browsers=all_windows
        )
        if not target_pids and not target_names:
            return {"has_session": False, "is_muted": False, "volume": 100, "count": 0}

        total = 0
        muted = 0
        volumes = []
        try:
            with _com_initialized():
                for control in self._iter_matching_audio_sessions(target_pids, target_names):
                    try:
                        vol = control.SimpleAudioVolume
                        total += 1
                        if vol.GetMute():
                            muted += 1
                        level = float(vol.GetMasterVolume())
                        volumes.append(max(0.0, min(1.0, level)))
                    except Exception as ex:
                        logger.debug("查询音频会话状态失败: %s", ex)
        except Exception as e:
            logger.warning("查询 WASAPI 音频状态失败: %s", e)

        avg_vol = round(sum(volumes) / len(volumes) * 100) if volumes else 100
        return {
            "has_session": total > 0,
            "is_muted": total > 0 and muted == total,
            "volume": max(0, min(100, int(avg_vol))),
            "count": total,
        }

    def get_mute_state(self, hwnds):
        """查询选中浏览器窗口所属进程在 WASAPI 中的实时静音状态。"""
        state = self.get_audio_state(hwnds, all_windows=False)
        return {"has_session": state["has_session"], "is_muted": state["is_muted"]}

    def set_volume(self, hwnds, volume_percent, all_windows=False):
        """通过 WASAPI 一键调节目标浏览器窗口（或全部浏览器窗口）的会话音量（0~100）。"""
        all_windows = bool(all_windows)
        if not hwnds and not all_windows:
            return {"ok": False, "count": 0, "volume": 100, "muted": False, "reason": "empty"}

        try:
            vol_pct = max(0, min(100, int(round(float(volume_percent)))))
        except (TypeError, ValueError):
            return {"ok": False, "count": 0, "volume": 100, "muted": False, "reason": "invalid_volume"}

        target_pids, target_names = self._collect_browser_targets(
            hwnds, include_all_browsers=all_windows
        )
        if not target_pids and not target_names:
            return {"ok": False, "count": 0, "volume": vol_pct, "muted": False, "reason": "no_targets"}

        vol_float = vol_pct / 100.0
        updated = 0
        muted_after = 0
        try:
            with _com_initialized():
                for control in self._iter_matching_audio_sessions(target_pids, target_names):
                    try:
                        vol = control.SimpleAudioVolume
                        vol.SetMasterVolume(vol_float, None)
                        if vol_pct > 0 and vol.GetMute():
                            vol.SetMute(False, None)
                        if vol.GetMute():
                            muted_after += 1
                        updated += 1
                    except Exception as ex:
                        logger.warning("WASAPI SetMasterVolume 失败: %s", ex)
        except Exception as e:
            logger.error("WASAPI 音量调节发生错误: %s", e)

        logger.debug(
            "WASAPI 音量调节 volume=%d%% all=%s count=%d",
            vol_pct,
            all_windows,
            updated,
        )
        return {
            "ok": updated > 0,
            "count": updated,
            "volume": vol_pct,
            "muted": updated > 0 and muted_after == updated,
        }

    def toggle_mute(self, hwnds, mute):
        """通过 WASAPI 对所有选中浏览器进程及其音频渲染会话设置静音/取消静音。"""
        if not hwnds:
            return {"ok": False, "count": 0, "muted": False, "reason": "empty"}

        mute = bool(mute)
        target_pids, target_names = self._collect_browser_targets(hwnds)
        if not target_pids and not target_names:
            return {"ok": False, "count": 0, "muted": mute, "reason": "no_targets"}

        mutes_done = 0
        try:
            with _com_initialized():
                for control in self._iter_matching_audio_sessions(target_pids, target_names):
                    try:
                        control.SimpleAudioVolume.SetMute(mute, None)
                        mutes_done += 1
                    except Exception as ex:
                        logger.warning("WASAPI SetMute 失败: %s", ex)
        except Exception as e:
            logger.error("WASAPI 静音控制发生错误: %s", e)

        logger.debug("WASAPI 静音操作 mute=%s count=%d", mute, mutes_done)
        return {"ok": mutes_done > 0, "count": mutes_done, "muted": mute}

    @staticmethod
    def _session_process_name(control, pid_cache):
        """获取音频会话进程名（优先使用带缓存的 QueryFullProcessImageNameW）。"""
        pid = getattr(control, "ProcessId", 0) or 0
        if pid:
            if pid not in pid_cache:
                pid_cache[pid] = _safe_get_process_name(pid)
            if pid_cache[pid]:
                return pid_cache[pid]
        try:
            process = getattr(control, "Process", None)
            if process:
                return process.name()
        except Exception:
            pass
        return None

    # ----------------------------------------------------------
    # 窗口关闭
    # ----------------------------------------------------------
    def close_windows(self, hwnds):
        """关闭所有选中浏览器窗口（置顶原生 MessageBox 确认）。"""
        if not hwnds:
            return {"ok": False, "closed": 0, "denied": 0, "cancelled": False}

        valid_hwnds = []
        for h in hwnds:
            try:
                hwnd = int(h)
                if win32gui.IsWindow(hwnd):
                    valid_hwnds.append(hwnd)
            except Exception:
                continue

        if not valid_hwnds:
            return {"ok": False, "closed": 0, "denied": 0, "cancelled": False}

        try:
            owner_hwnd = (
                self._self_hwnd
                if self._self_hwnd and win32gui.IsWindow(self._self_hwnd)
                else 0
            )
            res = win32api.MessageBox(
                owner_hwnd,
                f"确定要一键关闭选中的 {len(valid_hwnds)} 个浏览器窗口吗？",
                f"{APP_TITLE} - 操作确认",
                win32con.MB_YESNO
                | win32con.MB_ICONWARNING
                | win32con.MB_SETFOREGROUND
                | win32con.MB_TOPMOST,
            )
            if res != win32con.IDYES:
                return {"ok": False, "closed": 0, "denied": 0, "cancelled": True}
        except Exception as ex:
            logger.error("弹出确认框失败: %s", ex)
            return {"ok": False, "closed": 0, "denied": 0, "cancelled": False}

        closed = 0
        denied = 0
        for hwnd in valid_hwnds:
            try:
                if win32gui.IsWindow(hwnd):
                    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                    closed += 1
            except Exception as e:
                if _is_access_denied(e):
                    denied += 1
                logger.warning("关闭窗口 %s 失败: %s", hwnd, e)

        return {"ok": closed > 0, "closed": closed, "denied": denied, "cancelled": False}

    # ----------------------------------------------------------
    # 崩溃恢复加密备份（DPAPI 加密落盘 + 异步 UIA 地址栏抓链 + 一键隐私重开/彻底清空）
    # ----------------------------------------------------------
    def _load_backup_data_unlocked(self):
        """在持有 _backup_lock 时读取并解密备份文件；不存在或损坏时返回空结构。"""
        path = _get_backup_file_path()
        if not os.path.isfile(path):
            return {"updated_at": "", "monitors": {}}
        try:
            with open(path, "rb") as f:
                enc = f.read()
            if not enc:
                return {"updated_at": "", "monitors": {}}
            raw = _dpapi_decrypt(enc)
            data = json.loads(raw.decode("utf-8"))
            if isinstance(data, dict) and isinstance(data.get("monitors"), dict):
                return data
        except Exception as e:
            logger.debug("读取加密备份失败: %s", e)
        return {"updated_at": "", "monitors": {}}

    def _save_backup_data_unlocked(self, data):
        """在持有 _backup_lock 时加密并原子写入备份文件。"""
        path = _get_backup_file_path()
        tmp_path = path + ".tmp"
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        enc = _dpapi_encrypt(raw)
        with open(tmp_path, "wb") as f:
            f.write(enc)
        os.replace(tmp_path, path)

    def _record_session_backup_async(
        self,
        arranged_hwnds,
        monitor_index,
        layout_mode,
        rows,
        cols,
        gap,
        main_ratio,
    ):
        """
        1. 同步立即落盘窗口标题、编号与排版参数（毫秒级防崩溃丢失）。
        2. 启动后台线程用 Windows UI Automation 补抓地址栏 URL 并回写加密文件；
           若中途用户触发一键清空，通过 generation 校验立即放弃回写。
        """
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        entries = []
        pid_path_cache = {}
        for hwnd in arranged_hwnds:
            try:
                if not win32gui.IsWindow(hwnd):
                    continue
                title = (win32gui.GetWindowText(hwnd) or "").strip()
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid not in pid_path_cache:
                    pid_path_cache[pid] = _safe_get_process_path(pid)
                exe_path = pid_path_cache.get(pid) or ""
                process_name = os.path.basename(exe_path) if exe_path else "chrome.exe"
                entries.append({
                    "hwnd": int(hwnd),
                    "title": title,
                    "code": _extract_code_from_title(title),
                    "url": "",
                    "process_name": process_name,
                    "exe_path": exe_path,
                })
            except Exception as ex:
                logger.debug("采集备份窗口 %s 元信息失败: %s", hwnd, ex)

        if not entries:
            return

        mon_key = str(int(monitor_index))
        monitor_record = {
            "monitor_index": int(monitor_index),
            "monitor_name": f"显示器 {int(monitor_index) + 1}",
            "layout_mode": str(layout_mode or "grid"),
            "rows": int(rows),
            "cols": int(cols),
            "gap": max(0, int(gap)),
            "main_ratio": float(main_ratio),
            "updated_at": now_str,
            "windows": entries,
        }

        with self._backup_lock:
            gen = self._backup_generation
            data = self._load_backup_data_unlocked()
            # 移除同一批窗口在其他显示器上的旧记录，避免重复
            moved_hwnds = {e["hwnd"] for e in entries}
            for k in list(data["monitors"].keys()):
                if k == mon_key:
                    continue
                old_wins = data["monitors"][k].get("windows", [])
                kept = [w for w in old_wins if w.get("hwnd") not in moved_hwnds]
                if kept:
                    data["monitors"][k]["windows"] = kept
                else:
                    del data["monitors"][k]

            data["monitors"][mon_key] = monitor_record
            data["updated_at"] = now_str
            try:
                self._save_backup_data_unlocked(data)
            except Exception as e:
                logger.warning("写入会话加密备份失败: %s", e)
                return

        # 后台异步用 UIA 补抓浏览器地址栏 URL
        hwnd_list = [e["hwnd"] for e in entries]

        def _uia_enrich_worker():
            url_map = {}
            try:
                with _com_initialized():
                    uia_mod = comtypes.client.GetModule("UIAutomationCore.dll")
                    uia = comtypes.CoCreateInstance(
                        uia_mod.CUIAutomation._reg_clsid_,
                        interface=uia_mod.IUIAutomation,
                        clsctx=comtypes.CLSCTX_INPROC_SERVER,
                    )
                    cond_edit = uia.CreatePropertyCondition(
                        UIA_CONTROL_TYPE_PROPERTY_ID, UIA_EDIT_CONTROL_TYPE_ID
                    )
                    for hwnd in hwnd_list:
                        if self._backup_generation != gen:
                            return
                        url = _extract_browser_url_uia(hwnd, uia, uia_mod, cond_edit)
                        if url:
                            url_map[hwnd] = url
            except Exception as ex:
                logger.debug("后台 UIA 补抓地址栏失败: %s", ex)
                return

            if not url_map:
                return

            with self._backup_lock:
                if self._backup_generation != gen:
                    return
                data = self._load_backup_data_unlocked()
                mon_data = data.get("monitors", {}).get(mon_key)
                if not mon_data:
                    return
                updated = False
                for w in mon_data.get("windows", []):
                    u = url_map.get(w.get("hwnd"))
                    if u:
                        w["url"] = u
                        updated = True
                if updated:
                    try:
                        self._save_backup_data_unlocked(data)
                    except Exception as save_ex:
                        logger.debug("回写 UIA URL 备份失败: %s", save_ex)

        threading.Thread(target=_uia_enrich_worker, daemon=True).start()

    def get_session_backup(self):
        """获取解密后的最近一次加密排布备份，按显示器编号排序返回。"""
        with self._backup_lock:
            data = self._load_backup_data_unlocked()

        monitors_map = data.get("monitors", {})
        monitors_list = []
        total_windows = 0
        url_count = 0
        for key in sorted(monitors_map.keys(), key=lambda x: int(x) if str(x).isdigit() else 999):
            mon = monitors_map[key]
            wins = mon.get("windows", [])
            if not wins:
                continue
            total_windows += len(wins)
            url_count += sum(1 for w in wins if w.get("url"))
            monitors_list.append({
                "monitor_index": mon.get("monitor_index", 0),
                "monitor_name": mon.get("monitor_name", f"显示器 {int(mon.get('monitor_index', 0)) + 1}"),
                "layout_mode": mon.get("layout_mode", "grid"),
                "updated_at": mon.get("updated_at", ""),
                "windows": [
                    {
                        "title": w.get("title", ""),
                        "code": w.get("code", ""),
                        "url": w.get("url", ""),
                        "process_name": w.get("process_name", ""),
                        "exe_path": w.get("exe_path", ""),
                    }
                    for w in wins
                ],
            })

        return {
            "exists": total_windows > 0,
            "updated_at": data.get("updated_at", ""),
            "total_windows": total_windows,
            "url_count": url_count,
            "monitors": monitors_list,
        }

    def clear_session_backup(self):
        """一键彻底销毁本地加密备份：递增代数锁、覆写零字节并删除文件。"""
        with self._backup_lock:
            self._backup_generation += 1
            for path in (_get_backup_file_path(), _get_backup_file_path() + ".tmp"):
                if os.path.isfile(path):
                    try:
                        size = os.path.getsize(path)
                        if size > 0:
                            with open(path, "r+b") as f:
                                f.write(b"\x00" * size)
                                f.flush()
                        os.remove(path)
                    except OSError as e:
                        logger.warning("清理备份文件 %s 失败: %s", path, e)
        return {"ok": True}

    def reopen_backup_urls(self, items):
        """使用原浏览器的隐私/无痕模式重新打开备份中的网页链接。"""
        if not items or not isinstance(items, list):
            return {"ok": False, "launched": 0, "skipped": 0}

        launched = 0
        skipped = 0
        for item in items:
            if not isinstance(item, dict):
                skipped += 1
                continue
            url = _normalize_browser_url(item.get("url", ""))
            if not url or not url.lower().startswith(("http://", "https://")):
                skipped += 1
                continue

            exe_path = str(item.get("exe_path") or "").strip()
            proc_name = str(item.get("process_name") or "").lower()
            if not exe_path or not os.path.isfile(exe_path):
                skipped += 1
                continue

            flags = BROWSER_PRIVATE_FLAGS.get(proc_name, DEFAULT_PRIVATE_FLAGS)
            try:
                subprocess.Popen(
                    [exe_path, *flags, url],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                launched += 1
            except Exception as e:
                logger.warning("隐私模式重开浏览器失败 (%s): %s", proc_name, e)
                skipped += 1

        return {"ok": launched > 0, "launched": launched, "skipped": skipped}


def _resolve_web_dir():
    """解析 web 资源路径（兼容 PyInstaller 打包与本地开发）。"""
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, "web")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def main():
    """应用入口：创建无边框透明置顶悬浮窗（默认展开）并启动。"""
    _enable_per_monitor_dpi_awareness()

    if not acquire_single_instance():
        win32api.MessageBox(
            0,
            f"{APP_TITLE} 已在运行中，请勿重复启动。",
            APP_TITLE,
            win32con.MB_OK
            | win32con.MB_ICONINFORMATION
            | win32con.MB_SETFOREGROUND
            | win32con.MB_TOPMOST,
        )
        return

    web_dir = _resolve_web_dir()
    index_html = os.path.join(web_dir, "index.html")

    api = Api()

    window = webview.create_window(
        APP_TITLE,
        index_html,
        js_api=api,
        width=EXPANDED_WIDTH,
        height=EXPANDED_HEIGHT,
        min_size=(MIN_COLLAPSED_WIDTH, COLLAPSED_HEIGHT),
        resizable=True,
        fullscreen=False,
        frameless=True,       # 无系统边框
        easy_drag=False,      # 仅允许标题栏 .pywebview-drag-region 区域拖拽
        shadow=False,         # 禁用 legacy 1px ExtendFrame 避免高 DPI 白线，圆角阴影交由 Win11 DWM 原生提供
        on_top=True,          # 始终置顶
        transparent=False,    # 使用实色浅薄荷底色，配合原生 DWM 圆角杜绝四边白角
        text_select=True,     # 允许复制窗口标题等文本内容（UI 控件由 CSS 禁止选中）
        background_color=APP_BG_HEX,
    )

    def _init_native_window():
        try:
            native = getattr(window, "native", None)
            hwnd = None
            if native is not None and hasattr(native, "Handle"):
                hwnd = native.Handle.ToInt32()
            if not hwnd:
                hwnd = win32gui.FindWindow(None, APP_TITLE)
            if hwnd:
                api._set_self_hwnd(hwnd)
                _apply_native_window_frame(hwnd)
        except Exception as e:
            logger.debug("初始化原生窗口属性失败: %s", e)

    window.events.before_show += _init_native_window
    window.events.shown += _init_native_window
    api._set_window(window)
    webview.start()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        _write_crash_log(e)
        logger.error("程序异常退出: %s", e)
        sys.exit(1)

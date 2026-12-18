# WinTool - Windows 浏览器分屏与音视频控制悬浮工具栏

专为 Windows 打造的轻量级**浏览器窗口管理与音视频控制**悬浮工具栏，聚焦多浏览器窗口、视频弹窗与画中画场景。后端基于 **Python (PyWebView + PyWin32 + PyCaw + comtypes + WinRT GSMTC)**，前端采用原生 **HTML / CSS / JS** 构建明亮清新的薄荷白 + 活力碧青/柑橘橙置顶面板，支持自由缩放与工作台/悬浮条一键切换。

---

## 核心功能

1. **浏览器窗口精准识别**：
   - 仅枚举当前虚拟桌面下的浏览器窗口（涵盖 Chrome、Edge、Firefox、Brave、Opera、Vivaldi、Arc 等主流桌面浏览器），兼容浏览器视频弹窗与画中画窗口。
   - 自动排除系统后台应用、其他 Windows 虚拟桌面与 DWM 隐身窗口。
2. **可调工作台与多模式分屏排版**：
   - 支持**四边与四角自由拖拽缩放**窗口大小，自动记忆调整后的展开/收起尺寸；顶栏支持一键切换**左右分栏 / 上下分栏**，中间分隔条支持自由拖动调节比例（双击恢复默认）；Windows 11 下启用原生 DWM 硬件圆角与清浅薄荷细边框。
   - 自动识别所有显示器工作区（避开任务栏），支持刷新热插拔显示器与按显示器独立记忆勾选集合。
   - 支持 **网格平铺**（自定义行列）、**左主右副**、**上主下副** 三种排版模式，可自由调节主窗占比（`40%–80%`）与窗口间距（`0–32px`），左侧实时预览排版示意图，列表勾选自动标注顺序（`主` / `#1` / `#2`）。
   - 排列完成后自动将排布好的窗口前置到桌面最顶层展示；内置 Per-Monitor V2 DPI 感知、跨 DPI 显示器二次尺寸校准与 Windows DWM 不可见边框补偿。
3. **多步撤销还原、跨屏联动与排布状态追踪**：
   - 排列前通过 Win32 `GetWindowPlacement` 将窗口位置、尺寸及最小化/最大化状态压入撤销栈（最多保留 10 步），支持多批分屏后的逐级一键还原。
   - 自动记录每个窗口的**已排布 / 未排布**状态及所属目标屏，左侧显示器卡片实时显示各屏真实已排窗口数；切换左侧显示器时右侧已排视图自动联动更新，还原后自动恢复为未排布。
4. **单屏 / 多屏浏览器音视频与窗口批量控制**：
   - 支持直接点击单个显示器或勾选**多个显示器**对其已排布窗口统一执行播放、暂停、静音与关闭，也支持手动勾选单个窗口精准控制。
   - **一键播放 / 一键暂停**：独立播放与暂停按钮，优先通过 Windows GSMTC 精确匹配选中浏览器会话（兼容隐私/无痕模式占位媒体会话），未命中时再单次顶层 `WM_APPCOMMAND` 回退，不波及非浏览器应用。
   - **进程级一键静音 / 恢复音量**：基于 Windows Core Audio APIs (WASAPI) 对受控浏览器进程进行精确静音，并随切屏/多屏勾选实时同步系统真实静音状态。
   - **一键关闭**：带置顶原生确认弹窗，安全批量关闭受控浏览器窗口。
5. **高效筛选、实时内存预警与崩溃加密恢复**：
   - 启动默认展开且默认不勾选，避免误操作；顶栏实时显示系统剩余物理内存，低内存时自动黄/红预警。
   - 内置**崩溃恢复与隐私保护**面板（Windows DPAPI 本机账户级加密落盘）：开启开关后每次排布自动保存窗口标题、编号与异步 UIA 抓取的地址栏链接，电脑意外重启后可一键用隐私模式重新打开或复制编号；支持随时关闭开关并**一键覆零彻底清空**本地备份。
   - 支持按窗口标题、浏览器名或显示器实时搜索，内置 `X` 一键编号过滤（`Ctrl+Shift+X`），以及单实例运行保护与无闪烁后台差量同步。

---

## 项目目录结构

```text
WindowsTool/
├── main.py                # 后端主程序（Win32 窗口管理、DWM/DPI 补偿、GSMTC/WASAPI 控制、DPAPI 备份）
├── build.py               # 一键打包脚本（调用当前 Python 环境 PyInstaller 生成单文件 EXE）
├── requirements.txt       # 运行时 Python 依赖清单
├── requirements-dev.txt   # 开发与打包依赖清单（含 PyInstaller）
├── .gitignore             # Git 忽略规则（排除 doc/ 进度与设计文档、dist/、日志等非必要产物）
└── web/                   # 前端界面与交互资源目录
    ├── index.html         # 主体页面结构、缩放热区与语义化对话框
    ├── style.css          # 明亮年轻化薄荷白与活力碧青/柑橘橙样式体系
    └── app.js             # 前端状态管理、多屏联动、编号过滤与偏好持久化
```

---

## 快速启动指南

### 1. 安装运行依赖

```bash
python -m pip install -r requirements.txt
```

### 2. 运行应用

在项目根目录下执行：

```bash
python main.py
```

---

## 打包为独立 EXE 程序

### 方式一：使用一键打包脚本（推荐）

```bash
python -m pip install -r requirements-dev.txt
python build.py
```

### 方式二：手动执行 PyInstaller

```bash
python -m PyInstaller --noconfirm --noconsole --onefile --add-data "web;web" --name "WinTool" main.py
```

打包完成后，可在根目录的 `dist/WinTool.exe` 直接双击运行。

---

## 开源协议与合规说明

- 本项目源码采用 **[MIT License](LICENSE)** 开源协议。
- 所有功能均通过 Windows 官方公开用户态 API（Win32、DWM、UI Automation、WASAPI、DPAPI 及 WinRT GSMTC）实现，不包含任何网络上报、逆向注入或非开源代码片段。
- 运行时依赖均采用宽松开源协议（`pywebview` / `psutil` 为 BSD-3-Clause，`pywin32` 为 PSF-2.0，`pycaw` / `comtypes` / `winrt-*` / `bottle` / `pythonnet` 为 MIT）；发布独立 `.exe` 二进制文件时请随包附带 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 第三方开源声明。


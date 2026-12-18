'use strict';

// ============================================================
// 窗口尺寸与用户偏好持久化（启动后从后端与 localStorage 同步）
// ============================================================
const PREFS_STORAGE_KEY = 'wintool.ui.prefs.v1';
const DEFAULT_SIDEBAR_W = 260;
const DEFAULT_SIDEBAR_H = 224;
const NARROW_AUTO_VERTICAL_PX = 580;

const uiConfig = {
    collapsedWidth: 640,
    collapsedHeight: 80,
    expandedWidth: 780,
    expandedHeight: 540,
    minCollapsedWidth: 560,
    minExpandedWidth: 560,
    minExpandedHeight: 380,
};

const POLL_INTERVAL_MS = 4000;

// 隐藏 X 过滤排除常见技术/版本/编码词与硬件前缀，避免普通网页误命中
const X_FILTER_IGNORE_TOKENS = new Set([
    'win10', 'win11', 'win32', 'win64', 'utf8', 'utf16', 'html5', 'css3',
    'http2', 'http3', 'oauth2', 'es2020', 'es2022', 'es2023', 'es2024',
    'es2025', 'es2026', 'base64', 'sha256', 'sha512', 'mp4', 'mp3',
    'h264', 'h265', 'av1', 'vp9', 'gpt4', 'gpt4o', 'gpt5', 'web3',
    'vue3', 'ng2', 'ios17', 'ios18', 'ipv4', 'ipv6', 'usb3', 'usb4',
]);

const X_FILTER_IGNORE_PREFIXES = new Set([
    'RFC', 'ISO', 'CVE', 'ERR', 'HTTP', 'HTTPS', 'PORT', 'UTF', 'WIN',
    'API', 'SDK', 'CUDA', 'RTX', 'GTX', 'CPU', 'GPU', 'DDR', 'PCI',
    'USB', 'HDMI', 'OLED', 'QLED', 'HDR', 'FPS', 'AMD', 'INTEL', 'PAGE',
]);

// 全局状态（默认展开、默认不勾选）
const state = {
    windows: [],                  // 当前扫描到的浏览器窗口
    selectedHwnds: new Set(),     // 当前目标显示器的手动勾选集合（保留勾选先后顺序）
    selectedByMonitor: new Map(), // 按显示器索引保存各自的手动勾选集合
    arrangedByHwnd: new Map(),    // 已排布窗口记录：hwnd -> 目标显示器索引
    controlledMonitors: new Set(), // 左侧勾选的媒体控制显示器集合（支持单屏/多屏同时控制）
    monitors: [],                 // 系统显示器列表
    selectedMonitorIndex: 0,      // 当前活动目标显示器索引
    filterMode: 'all',            // 'all' | 'unarranged' | 'arranged'
    xFilterEnabled: false,        // 隐藏 X 编号过滤开关（默认关闭）
    backupEnabled: true,          // 隐私恢复自动加密备份开关（默认开启，可随时关闭并清空）
    backupCache: null,            // 最近读取的加密备份数据缓存
    tilingMode: 'grid',           // 'grid' | 'master-left' | 'master-top'
    mainRatio: 60,                // 主副分屏主窗百分比 (40 - 80)
    uiOrientation: 'horizontal',  // 'horizontal' (左右) | 'vertical' (上下)
    sidebarW: DEFAULT_SIDEBAR_W,
    sidebarH: DEFAULT_SIDEBAR_H,
    isMuted: false,               // 当前受控目标在 WASAPI 中的静音态
    volume: 100,                  // 当前音量百分比 (0 - 100)
    volumeScope: 'all',           // 'all' (全部窗口) | 'selected' (仅受控窗口)
    isPanelExpanded: true,        // 默认展开工作台
    searchQuery: '',              // 搜索过滤关键词
    lastRenderedSignature: '',    // 差量渲染签名
};

// 生命周期与并发守卫
let listenersBound = false;
let appInitialized = false;
let pollTimerId = null;
let isRefreshingWindows = false;
let isClosingConfirmOpen = false;
let isWindowResizing = false;
let isAdjustingVolume = false;
let muteSyncToken = 0;
let volumeThrottleTimer = null;
let pendingVolumeCommit = null;
let volumeWheelCommitTimer = null;

// DOM 引用
const DOM = {
    selectedCount: document.getElementById('selected-count'),
    targetMonitorTag: document.getElementById('target-monitor-tag'),
    btnArrange: document.getElementById('btn-arrange'),
    btnRestore: document.getElementById('btn-restore'),
    btnPlay: document.getElementById('btn-play'),
    btnPause: document.getElementById('btn-pause'),
    btnMute: document.getElementById('btn-mute'),
    muteIcon: document.getElementById('mute-icon'),
    volumeCapsule: document.getElementById('volume-capsule'),
    inputVolume: document.getElementById('input-volume'),
    volumeValue: document.getElementById('volume-value'),
    volumeScopeSegmented: document.getElementById('volume-scope-segmented'),
    volumePresets: document.getElementById('volume-presets'),
    btnClose: document.getElementById('btn-close'),
    btnTogglePanel: document.getElementById('btn-toggle-panel'),
    btnToggleOrientation: document.getElementById('btn-toggle-orientation'),
    orientationIcon: document.getElementById('orientation-icon'),
    appVersionBadge: document.getElementById('app-version-badge'),
    memoryPill: document.getElementById('memory-pill'),
    btnToggleAllMonitors: document.getElementById('btn-toggle-all-monitors'),
    configPanel: document.getElementById('config-panel'),
    sidebar: document.getElementById('sidebar'),
    workspaceResizer: document.getElementById('workspace-resizer'),
    winResizeHandles: document.getElementById('win-resize-handles'),
    monitorsContainer: document.getElementById('monitors-container'),
    windowsContainer: document.getElementById('windows-container'),
    windowsTotalCount: document.getElementById('windows-total-count'),
    btnResetArranged: document.getElementById('btn-reset-arranged'),
    btnSelectAll: document.getElementById('btn-select-all'),
    btnSelectNone: document.getElementById('btn-select-none'),
    btnXFilter: document.getElementById('btn-x-filter'),
    btnBackupDrawer: document.getElementById('btn-backup-drawer'),
    backupIndicatorDot: document.getElementById('backup-indicator-dot'),
    btnRefresh: document.getElementById('btn-refresh'),
    searchInput: document.getElementById('search-input'),
    filterSegmented: document.getElementById('filter-segmented'),
    labelArrangedTab: document.getElementById('label-arranged-tab'),
    countAll: document.getElementById('count-all'),
    countUnarranged: document.getElementById('count-unarranged'),
    countArranged: document.getElementById('count-arranged'),
    filterHint: document.getElementById('filter-hint'),
    layoutModeSegmented: document.getElementById('layout-mode-segmented'),
    gridControlsGroup: document.getElementById('grid-controls-group'),
    masterRatioGroup: document.getElementById('master-ratio-group'),
    inputMainRatio: document.getElementById('input-main-ratio'),
    mainRatioValue: document.getElementById('main-ratio-value'),
    layoutPreviewGrid: document.getElementById('layout-preview-grid'),
    layoutPreviewMeta: document.getElementById('layout-preview-meta'),
    selectRows: document.getElementById('select-rows'),
    selectCols: document.getElementById('select-cols'),
    inputGap: document.getElementById('input-gap'),
    gapValue: document.getElementById('gap-value'),
    btnMinimizeApp: document.getElementById('btn-minimize-app'),
    btnCloseApp: document.getElementById('btn-close-app'),
    backupDialog: document.getElementById('backup-dialog'),
    backupSummary: document.getElementById('backup-summary'),
    btnCloseBackupDialog: document.getElementById('btn-close-backup-dialog'),
    toggleBackupEnabled: document.getElementById('toggle-backup-enabled'),
    btnClearBackup: document.getElementById('btn-clear-backup'),
    backupBulkActions: document.getElementById('backup-bulk-actions'),
    btnReopenAllBackup: document.getElementById('btn-reopen-all-backup'),
    btnCopyAllCodes: document.getElementById('btn-copy-all-codes'),
    backupListContainer: document.getElementById('backup-list-container'),
    noticeDialog: document.getElementById('notice-dialog'),
    noticeMessage: document.getElementById('notice-message'),
};

// ============================================================
// 偏好持久化
// ============================================================
function loadSavedPrefs() {
    try {
        const raw = localStorage.getItem(PREFS_STORAGE_KEY);
        if (!raw) return null;
        const prefs = JSON.parse(raw);
        if (!prefs || typeof prefs !== 'object') return null;

        if (prefs.uiOrientation === 'horizontal' || prefs.uiOrientation === 'vertical') {
            state.uiOrientation = prefs.uiOrientation;
        }
        if (Number.isFinite(prefs.sidebarW)) {
            state.sidebarW = clamp(prefs.sidebarW, 200, 420);
        }
        if (Number.isFinite(prefs.sidebarH)) {
            state.sidebarH = clamp(prefs.sidebarH, 150, 340);
        }
        if (['grid', 'master-left', 'master-top'].includes(prefs.tilingMode)) {
            state.tilingMode = prefs.tilingMode;
        }
        if (Number.isFinite(prefs.mainRatio)) {
            state.mainRatio = clamp(prefs.mainRatio, 40, 80);
        }
        if (Number.isFinite(prefs.gap)) {
            const g = clamp(prefs.gap, 0, 32);
            DOM.inputGap.value = String(g);
            DOM.gapValue.value = `${g} px`;
        }
        if (Number.isFinite(prefs.expandedWidth)) {
            uiConfig.expandedWidth = clamp(prefs.expandedWidth, uiConfig.minExpandedWidth, 1600);
        }
        if (Number.isFinite(prefs.expandedHeight)) {
            uiConfig.expandedHeight = clamp(prefs.expandedHeight, uiConfig.minExpandedHeight, 1080);
        }
        if (Number.isFinite(prefs.collapsedWidth)) {
            uiConfig.collapsedWidth = clamp(prefs.collapsedWidth, uiConfig.minCollapsedWidth, 1200);
        }
        if (typeof prefs.backupEnabled === 'boolean') {
            state.backupEnabled = prefs.backupEnabled;
        }
        if (prefs.volumeScope === 'all' || prefs.volumeScope === 'selected') {
            state.volumeScope = prefs.volumeScope;
        }
        return prefs;
    } catch {
        return null;
    }
}

function savePrefs() {
    try {
        localStorage.setItem(PREFS_STORAGE_KEY, JSON.stringify({
            uiOrientation: state.uiOrientation,
            sidebarW: Math.round(state.sidebarW),
            sidebarH: Math.round(state.sidebarH),
            tilingMode: state.tilingMode,
            mainRatio: state.mainRatio,
            gap: parseInt(DOM.inputGap.value, 10) || 0,
            expandedWidth: Math.round(uiConfig.expandedWidth),
            expandedHeight: Math.round(uiConfig.expandedHeight),
            collapsedWidth: Math.round(uiConfig.collapsedWidth),
            backupEnabled: state.backupEnabled,
            volumeScope: state.volumeScope,
        }));
    } catch {
        // 忽略受限存储环境异常
    }
}

// ============================================================
// 启动初始化（幂等，杜绝双重绑定与假数据闪现）
// ============================================================
function hasPyWebViewApi() {
    return Boolean(window.pywebview && window.pywebview.api);
}

function isWebViewHost() {
    return Boolean(window.pywebview || (window.chrome && window.chrome.webview));
}

window.addEventListener('pywebviewready', () => {
    initApp();
});

if (hasPyWebViewApi()) {
    initApp();
} else if (!isWebViewHost()) {
    const startMock = () => {
        if (appInitialized) return;
        appInitialized = true;
        setupEventListeners();
        loadSavedPrefs();
        applyUiLayout();
        applyTilingModeUI();
        applyVolumeScopeUI();
        updateVolumeUI();
        renderDummyData();
    };
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', startMock, { once: true });
    } else {
        startMock();
    }
}

async function initApp() {
    if (appInitialized) return;
    appInitialized = true;

    setupEventListeners();
    await loadUiConfig();
    const saved = loadSavedPrefs();
    applyUiLayout();
    applyTilingModeUI();
    applyVolumeScopeUI();
    updateVolumeUI();
    DOM.toggleBackupEnabled.checked = state.backupEnabled;

    if (saved && Number.isFinite(saved.expandedWidth) && Number.isFinite(saved.expandedHeight)) {
        callApi('resize_window', [uiConfig.expandedWidth, uiConfig.expandedHeight]);
    }

    await refreshMonitors(false);
    await refreshWindows(true);
    refreshMemoryStatus();
    refreshBackupIndicator();
    renderLayoutPreview();

    if (pollTimerId === null) {
        pollTimerId = setInterval(() => {
            if (hasPyWebViewApi()) {
                refreshWindows(false);
                refreshMemoryStatus();
            }
        }, POLL_INTERVAL_MS);
    }
}

// ============================================================
// 事件绑定（严格单次执行）
// ============================================================
function setupEventListeners() {
    if (listenersBound) return;
    listenersBound = true;

    DOM.btnTogglePanel.addEventListener('click', togglePanel);
    DOM.btnToggleOrientation.addEventListener('click', toggleUiOrientation);
    DOM.btnToggleAllMonitors.addEventListener('click', toggleAllControlledMonitors);
    DOM.btnRefresh.addEventListener('click', handleManualRefresh);
    DOM.btnResetArranged.addEventListener('click', resetArrangedMarks);
    DOM.btnXFilter.addEventListener('click', toggleXFilter);
    DOM.btnBackupDrawer.addEventListener('click', openBackupDialog);
    DOM.btnCloseBackupDialog.addEventListener('click', () => DOM.backupDialog.close());
    DOM.toggleBackupEnabled.addEventListener('change', handleBackupToggle);
    DOM.btnClearBackup.addEventListener('click', handleClearBackup);
    DOM.btnReopenAllBackup.addEventListener('click', handleReopenAllBackup);
    DOM.btnCopyAllCodes.addEventListener('click', handleCopyAllBackupCodes);
    DOM.backupListContainer.addEventListener('click', handleBackupListClick);

    DOM.monitorsContainer.addEventListener('click', handleMonitorClick);
    DOM.monitorsContainer.addEventListener('change', handleMonitorControlToggle);
    DOM.windowsContainer.addEventListener('change', handleWindowSelect);
    DOM.filterSegmented.addEventListener('click', handleFilterModeClick);
    DOM.layoutModeSegmented.addEventListener('click', handleTilingModeClick);

    DOM.searchInput.addEventListener('input', (e) => {
        state.searchQuery = e.target.value.trim().toLowerCase();
        renderWindows(true);
    });

    DOM.btnSelectAll.addEventListener('click', selectAllFiltered);
    DOM.btnSelectNone.addEventListener('click', clearAllSelections);

    DOM.btnArrange.addEventListener('click', arrangeSelected);
    DOM.btnRestore.addEventListener('click', restoreSelected);
    DOM.btnPlay.addEventListener('click', playSelected);
    DOM.btnPause.addEventListener('click', pauseSelected);
    DOM.btnMute.addEventListener('click', muteSelected);
    DOM.btnClose.addEventListener('click', closeSelected);

    DOM.inputVolume.addEventListener('pointerdown', () => {
        isAdjustingVolume = true;
    });
    DOM.inputVolume.addEventListener('input', (e) => {
        isAdjustingVolume = true;
        applyVolume(parseInt(e.target.value, 10), { commit: false });
    });
    DOM.inputVolume.addEventListener('change', (e) => {
        isAdjustingVolume = false;
        applyVolume(parseInt(e.target.value, 10), { commit: true });
    });
    window.addEventListener('pointerup', () => {
        isAdjustingVolume = false;
    });
    DOM.volumeCapsule.addEventListener('wheel', handleVolumeWheel, { passive: false });
    DOM.volumeScopeSegmented.addEventListener('click', handleVolumeScopeClick);
    DOM.volumePresets.addEventListener('click', handleVolumePresetClick);

    DOM.selectRows.addEventListener('change', renderLayoutPreview);
    DOM.selectCols.addEventListener('change', renderLayoutPreview);
    DOM.inputMainRatio.addEventListener('input', (e) => {
        state.mainRatio = parseInt(e.target.value, 10) || 60;
        DOM.mainRatioValue.value = `${state.mainRatio}%`;
        renderLayoutPreview();
        savePrefs();
    });
    DOM.inputGap.addEventListener('input', (e) => {
        DOM.gapValue.value = `${e.target.value} px`;
        renderLayoutPreview();
        savePrefs();
    });

    DOM.btnMinimizeApp.addEventListener('click', () => callApi('minimize_app', []));
    DOM.btnCloseApp.addEventListener('click', () => callApi('close_app', []));

    DOM.noticeDialog.addEventListener('close', () => {
        DOM.noticeDialog.returnValue = '';
    });

    // 快捷键 Ctrl+Shift+X 切换隐藏编号过滤
    document.addEventListener('keydown', (e) => {
        if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === 'x') {
            e.preventDefault();
            toggleXFilter();
        }
    });

    setupWindowEdgeResize();
    setupWorkspaceResizer();
    window.addEventListener('resize', applyEffectiveOrientation);
}

function callApi(method, args = [], mock = null) {
    if (hasPyWebViewApi()) {
        return window.pywebview.api[method](...(args || []));
    }
    if (typeof mock === 'function') {
        return Promise.resolve(mock());
    }
    return Promise.resolve({ ok: false, mock: true });
}

async function loadUiConfig() {
    try {
        const cfg = await callApi('get_ui_config', [], () => null);
        if (!cfg || typeof cfg !== 'object') return;
        if (typeof cfg.app_version === 'string' && cfg.app_version.trim() && DOM.appVersionBadge) {
            DOM.appVersionBadge.textContent = `v${cfg.app_version.trim()}`;
        }
        if (Number.isFinite(cfg.collapsed_width)) uiConfig.collapsedWidth = cfg.collapsed_width;
        if (Number.isFinite(cfg.collapsed_height)) uiConfig.collapsedHeight = cfg.collapsed_height;
        if (Number.isFinite(cfg.expanded_width)) uiConfig.expandedWidth = cfg.expanded_width;
        if (Number.isFinite(cfg.expanded_height)) uiConfig.expandedHeight = cfg.expanded_height;
        if (Number.isFinite(cfg.min_collapsed_width)) uiConfig.minCollapsedWidth = cfg.min_collapsed_width;
        if (Number.isFinite(cfg.min_expanded_width)) uiConfig.minExpandedWidth = cfg.min_expanded_width;
        if (Number.isFinite(cfg.min_expanded_height)) uiConfig.minExpandedHeight = cfg.min_expanded_height;
        if (Number.isFinite(cfg.default_gap)) {
            DOM.inputGap.value = String(cfg.default_gap);
            DOM.gapValue.value = `${cfg.default_gap} px`;
        }
    } catch (err) {
        console.error('读取界面配置失败:', err);
    }
}

// ============================================================
// 窗口 8 方向自由缩放 & 工作台分栏比例拖动
// ============================================================
function setupWindowEdgeResize() {
    DOM.winResizeHandles.addEventListener('mousedown', (e) => {
        if (e.button !== 0 || isWindowResizing) return;
        const handle = e.target.closest('.win-resize-handle');
        if (!handle) return;

        const edge = handle.getAttribute('data-edge');
        if (!edge) return;

        e.preventDefault();
        if (!hasPyWebViewApi()) return;

        isWindowResizing = true;
        const expanded = state.isPanelExpanded;
        callApi('start_window_resize', [edge, expanded])
            .then((res) => {
                if (!res || !res.ok) return;
                if (expanded) {
                    uiConfig.expandedWidth = Math.max(uiConfig.minExpandedWidth, res.width);
                    uiConfig.expandedHeight = Math.max(uiConfig.minExpandedHeight, res.height);
                } else {
                    uiConfig.collapsedWidth = Math.max(uiConfig.minCollapsedWidth, res.width);
                }
                savePrefs();
                applyEffectiveOrientation();
            })
            .catch((err) => console.error('调整窗口大小异常:', err))
            .finally(() => {
                isWindowResizing = false;
            });
    });
}

function getEffectiveOrientation() {
    if (window.innerWidth < NARROW_AUTO_VERTICAL_PX) {
        return 'vertical';
    }
    return state.uiOrientation;
}

function applyEffectiveOrientation() {
    const eff = getEffectiveOrientation();
    DOM.configPanel.setAttribute('data-orientation', eff);
    DOM.workspaceResizer.setAttribute('aria-orientation', eff === 'horizontal' ? 'vertical' : 'horizontal');
}

function applyUiLayout() {
    document.documentElement.style.setProperty('--sidebar-w', `${state.sidebarW}px`);
    document.documentElement.style.setProperty('--sidebar-h', `${state.sidebarH}px`);
    applyEffectiveOrientation();

    const isHorizontal = state.uiOrientation === 'horizontal';
    DOM.btnToggleOrientation.setAttribute(
        'aria-label',
        isHorizontal ? '切换为上下分栏布局' : '切换为左右分栏布局'
    );
    DOM.btnToggleOrientation.setAttribute(
        'title',
        isHorizontal ? '当前左右分栏，点击切换上下分栏' : '当前上下分栏，点击切换左右分栏'
    );

    if (isHorizontal) {
        DOM.orientationIcon.innerHTML = `
            <rect x="3" y="4" width="18" height="16" rx="2"/>
            <line x1="3" y1="12" x2="21" y2="12"/>
        `;
    } else {
        DOM.orientationIcon.innerHTML = `
            <rect x="3" y="4" width="18" height="16" rx="2"/>
            <line x1="11" y1="4" x2="11" y2="20"/>
        `;
    }
}

function toggleUiOrientation() {
    state.uiOrientation = state.uiOrientation === 'horizontal' ? 'vertical' : 'horizontal';
    applyUiLayout();
    savePrefs();
}

function setupWorkspaceResizer() {
    let dragging = false;

    const updateSplitFromPointer = (clientX, clientY) => {
        const rect = DOM.configPanel.getBoundingClientRect();
        const eff = getEffectiveOrientation();
        if (eff === 'horizontal') {
            const maxW = Math.max(220, Math.min(440, rect.width - 280));
            state.sidebarW = clamp(clientX - rect.left, 200, maxW);
            document.documentElement.style.setProperty('--sidebar-w', `${state.sidebarW}px`);
        } else {
            const maxH = Math.max(170, Math.min(360, rect.height - 160));
            state.sidebarH = clamp(clientY - rect.top, 150, maxH);
            document.documentElement.style.setProperty('--sidebar-h', `${state.sidebarH}px`);
        }
    };

    DOM.workspaceResizer.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        dragging = true;
        DOM.workspaceResizer.classList.add('is-dragging');
        DOM.workspaceResizer.setPointerCapture(e.pointerId);
    });

    DOM.workspaceResizer.addEventListener('pointermove', (e) => {
        if (!dragging) return;
        updateSplitFromPointer(e.clientX, e.clientY);
    });

    const stopDragging = (e) => {
        if (!dragging) return;
        dragging = false;
        DOM.workspaceResizer.classList.remove('is-dragging');
        if (DOM.workspaceResizer.hasPointerCapture(e.pointerId)) {
            DOM.workspaceResizer.releasePointerCapture(e.pointerId);
        }
        savePrefs();
    };

    DOM.workspaceResizer.addEventListener('pointerup', stopDragging);
    DOM.workspaceResizer.addEventListener('pointercancel', stopDragging);

    DOM.workspaceResizer.addEventListener('dblclick', () => {
        const eff = getEffectiveOrientation();
        if (eff === 'horizontal') {
            state.sidebarW = DEFAULT_SIDEBAR_W;
        } else {
            state.sidebarH = DEFAULT_SIDEBAR_H;
        }
        applyUiLayout();
        savePrefs();
    });

    DOM.workspaceResizer.addEventListener('keydown', (e) => {
        const eff = getEffectiveOrientation();
        const step = 16;
        if (eff === 'horizontal' && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
            e.preventDefault();
            const delta = e.key === 'ArrowRight' ? step : -step;
            state.sidebarW = clamp(state.sidebarW + delta, 200, 420);
            applyUiLayout();
            savePrefs();
        } else if (eff === 'vertical' && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
            e.preventDefault();
            const delta = e.key === 'ArrowDown' ? step : -step;
            state.sidebarH = clamp(state.sidebarH + delta, 150, 340);
            applyUiLayout();
            savePrefs();
        } else if (e.key === 'Home') {
            e.preventDefault();
            state.sidebarW = DEFAULT_SIDEBAR_W;
            state.sidebarH = DEFAULT_SIDEBAR_H;
            applyUiLayout();
            savePrefs();
        }
    });
}

// ============================================================
// 面板展开/收起
// ============================================================
function togglePanel() {
    return state.isPanelExpanded ? collapsePanel() : expandPanel();
}

function expandPanel() {
    state.isPanelExpanded = true;
    document.body.classList.remove('is-collapsed');
    DOM.configPanel.classList.remove('hidden');
    DOM.btnTogglePanel.setAttribute('aria-expanded', 'true');
    DOM.btnTogglePanel.setAttribute('aria-label', '收起工作台');
    DOM.btnTogglePanel.setAttribute('title', '收起为悬浮条');
    renderMonitors();
    renderWindows(false);
    renderLayoutPreview();
    return callApi('resize_window', [uiConfig.expandedWidth, uiConfig.expandedHeight])
        .then(() => applyEffectiveOrientation());
}

function collapsePanel() {
    state.isPanelExpanded = false;
    document.body.classList.add('is-collapsed');
    DOM.configPanel.classList.add('hidden');
    DOM.btnTogglePanel.setAttribute('aria-expanded', 'false');
    DOM.btnTogglePanel.setAttribute('aria-label', '展开工作台');
    DOM.btnTogglePanel.setAttribute('title', '展开分屏工作台');
    return callApi('resize_window', [uiConfig.collapsedWidth, uiConfig.collapsedHeight]);
}

// ============================================================
// 隐藏 X 一键编号过滤（支持连字符、空格及紧凑编号：ABC-123 / DEMO PPC 1024 / MOD2XXX）
// ============================================================
function matchesXCodeTitle(title) {
    if (!title) return false;

    // 1) 连字符/下划线编号：ABC-123, DEMO-1251, 259TEST-1234, VID-PRO-5024763
    const hyphenMatches = title.match(/\b(?:\d{2,4})?[A-Za-z]{2,8}\d{0,2}[-_](?:[A-Za-z]{2,6}[-_])?\d{2,8}\b/g);
    if (hyphenMatches) {
        for (const m of hyphenMatches) {
            const normalized = m.replace(/[-_]/g, '').toLowerCase();
            if (!X_FILTER_IGNORE_TOKENS.has(normalized)) {
                return true;
            }
        }
    }

    // 2) 空格/混合分隔多段编号：VID2 PRO 5024763, VID2 5024763
    if (/\b[A-Za-z]{2,6}\d{1,3}(?:[\s\-_]+[A-Za-z]{2,6})?[\s\-_]+\d{3,8}\b/.test(title)) {
        return true;
    }

    // 3) 空格分隔全大写短码 + 3~8位数字：ABC 322, DEMO 1251, PRO 5024763
    const spacedUpperMatches = title.match(/\b([A-Z]{2,8})\s+\d{3,8}\b/g);
    if (spacedUpperMatches) {
        for (const m of spacedUpperMatches) {
            const prefix = m.split(/\s+/)[0];
            if (!X_FILTER_IGNORE_PREFIXES.has(prefix)) {
                return true;
            }
        }
    }

    // 4) 紧凑字母+数字组合编号：MOD2XXX, VID2PRO123456, ABC322
    const compactMatches = title.match(/\b[A-Za-z]{2,6}\d+[A-Za-z0-9]*\b/g);
    if (compactMatches) {
        for (const m of compactMatches) {
            if (m.length < 5) continue;
            const lower = m.toLowerCase();
            if (X_FILTER_IGNORE_TOKENS.has(lower)) continue;
            const digitCount = (m.match(/\d/g) || []).length;
            if (digitCount >= 2 || /\d[A-Za-z]{2,}/.test(m)) {
                return true;
            }
        }
    }

    return false;
}

function toggleXFilter() {
    state.xFilterEnabled = !state.xFilterEnabled;
    DOM.btnXFilter.setAttribute('aria-pressed', String(state.xFilterEnabled));
    animateButton(DOM.btnXFilter);
    renderWindows(true);
}

// ============================================================
// 排布窗口统计与受控目标解析（支持单屏、多屏与手动勾选）
// ============================================================
function getMonitorArrangedHwnds(monitorIndex) {
    const hwnds = [];
    for (const w of state.windows) {
        if (state.arrangedByHwnd.get(w.hwnd) === monitorIndex) {
            hwnds.push(w.hwnd);
        }
    }
    return hwnds;
}

function getArrangedMonitorsList() {
    const monSet = new Set();
    for (const w of state.windows) {
        if (state.arrangedByHwnd.has(w.hwnd)) {
            monSet.add(state.arrangedByHwnd.get(w.hwnd));
        }
    }
    return Array.from(monSet).sort((a, b) => a - b);
}

function getControlledMonitorsSorted() {
    return Array.from(state.controlledMonitors).sort((a, b) => a - b);
}

function getControlledMonitorHwnds() {
    const hwnds = [];
    for (const w of state.windows) {
        const monIdx = state.arrangedByHwnd.get(w.hwnd);
        if (monIdx !== undefined && state.controlledMonitors.has(monIdx)) {
            hwnds.push(w.hwnd);
        }
    }
    return hwnds;
}

/**
 * 解析当前媒体/关闭控制条实际作用的窗口集合与状态栏展示文本：
 * 1. 若左侧勾选了 1 个或多个控制显示器 -> 控制这些显示器上所有已排布窗口（支持多屏联动）
 * 2. 否则若右侧手动勾选了具体窗口 -> 控制手动勾选的窗口
 * 3. 否则若当前活动显示器已有排布好的窗口 -> 直接控制该显示器上所有已排布窗口
 * 4. 否则为空
 */
function getControlTargetInfo() {
    if (state.controlledMonitors.size > 0) {
        const hwnds = getControlledMonitorHwnds();
        const codes = getControlledMonitorsSorted().map(getCompactMonitorCode);
        return {
            hwnds,
            source: 'controlled-monitors',
            statusText: `控屏 ${hwnds.length} 窗`,
            targetBadge: codes.join(' + '),
            isMultiHighlight: true,
        };
    }

    if (state.selectedHwnds.size > 0) {
        return {
            hwnds: Array.from(state.selectedHwnds),
            source: 'manual',
            statusText: `已选 ${state.selectedHwnds.size} 窗`,
            targetBadge: `→ ${getMonitorShortLabel(state.selectedMonitorIndex)}`,
            isMultiHighlight: false,
        };
    }

    const activeArranged = getMonitorArrangedHwnds(state.selectedMonitorIndex);
    if (activeArranged.length > 0) {
        return {
            hwnds: activeArranged,
            source: 'active-monitor',
            statusText: `${getCompactMonitorCode(state.selectedMonitorIndex)} 已排 ${activeArranged.length} 窗`,
            targetBadge: getMonitorShortLabel(state.selectedMonitorIndex),
            isMultiHighlight: true,
        };
    }

    return {
        hwnds: [],
        source: 'none',
        statusText: '未选窗口',
        targetBadge: getMonitorShortLabel(state.selectedMonitorIndex),
        isMultiHighlight: false,
    };
}

// ============================================================
// 排版模式与实时分屏示意图
// ============================================================
function applyTilingModeUI() {
    DOM.layoutModeSegmented.querySelectorAll('.seg-btn').forEach((el) => {
        const active = el.getAttribute('data-mode') === state.tilingMode;
        el.classList.toggle('is-active', active);
        el.setAttribute('aria-pressed', String(active));
    });

    const isGrid = state.tilingMode === 'grid';
    DOM.gridControlsGroup.hidden = !isGrid;
    DOM.masterRatioGroup.hidden = isGrid;
    DOM.inputMainRatio.value = String(state.mainRatio);
    DOM.mainRatioValue.value = `${state.mainRatio}%`;
}

function handleTilingModeClick(e) {
    const btn = e.target.closest('.seg-btn');
    if (!btn) return;
    const mode = btn.getAttribute('data-mode');
    if (!mode || mode === state.tilingMode) return;

    state.tilingMode = mode;
    applyTilingModeUI();
    renderLayoutPreview();
    renderWindows(true);
    savePrefs();
}

function computeGridDimensions(count, rowsInput, colsInput) {
    const n = Math.max(1, count);
    let rows = rowsInput;
    let cols = colsInput;
    if (rows <= 0 && cols <= 0) {
        cols = Math.ceil(Math.sqrt(n));
        rows = Math.ceil(n / cols);
    } else if (rows <= 0) {
        rows = Math.ceil(n / cols);
    } else if (cols <= 0) {
        cols = Math.ceil(n / rows);
    } else if (rows * cols < n) {
        rows = Math.ceil(n / cols);
    }
    return { rows, cols };
}

function renderLayoutPreview() {
    // 优先预览当前手动勾选数；未手动勾选时预览当前屏已排窗口数（方便直接调布局重排）
    const manualCount = state.selectedHwnds.size;
    const activeArrangedCount = getMonitorArrangedHwnds(state.selectedMonitorIndex).length;
    const count = manualCount > 0 ? manualCount : activeArrangedCount;
    const gap = parseInt(DOM.inputGap.value, 10) || 0;
    const scaledGap = Math.max(2, Math.min(8, Math.round(gap / 4)));
    DOM.layoutPreviewGrid.style.gap = `${scaledGap}px`;

    if (state.tilingMode === 'master-left' || state.tilingMode === 'master-top') {
        const previewCount = count > 0 ? count : 3;
        const subCount = Math.max(1, Math.min(previewCount - 1, 6));
        const ratio = state.mainRatio;
        const subRatio = 100 - ratio;

        if (previewCount === 1) {
            DOM.layoutPreviewMeta.textContent = '单窗铺满';
            DOM.layoutPreviewGrid.style.gridTemplateColumns = '1fr';
            DOM.layoutPreviewGrid.style.gridTemplateRows = '1fr';
            DOM.layoutPreviewGrid.innerHTML = '<div class="preview-cell is-main">1</div>';
            return;
        }

        const modeLabel = state.tilingMode === 'master-left' ? '左主右副' : '上主下副';
        DOM.layoutPreviewMeta.textContent = count > 0
            ? `${modeLabel} · ${ratio}%`
            : `${modeLabel} 预览`;

        if (state.tilingMode === 'master-left') {
            DOM.layoutPreviewGrid.style.gridTemplateColumns = `${ratio}fr ${subRatio}fr`;
            DOM.layoutPreviewGrid.style.gridTemplateRows = '1fr';
            let subs = '';
            for (let i = 0; i < subCount; i++) {
                const filled = count > i + 1;
                subs += `<div class="preview-cell ${filled ? 'is-filled' : ''}">${i + 2}</div>`;
            }
            DOM.layoutPreviewGrid.innerHTML = `
                <div class="preview-cell ${count > 0 ? 'is-main' : ''}">主</div>
                <div class="preview-sub-stack" style="grid-template-rows: repeat(${subCount}, 1fr); gap: ${scaledGap}px;">${subs}</div>
            `;
        } else {
            DOM.layoutPreviewGrid.style.gridTemplateColumns = '1fr';
            DOM.layoutPreviewGrid.style.gridTemplateRows = `${ratio}fr ${subRatio}fr`;
            let subs = '';
            for (let i = 0; i < subCount; i++) {
                const filled = count > i + 1;
                subs += `<div class="preview-cell ${filled ? 'is-filled' : ''}">${i + 2}</div>`;
            }
            DOM.layoutPreviewGrid.innerHTML = `
                <div class="preview-cell ${count > 0 ? 'is-main' : ''}">主</div>
                <div class="preview-sub-stack" style="grid-template-columns: repeat(${subCount}, 1fr); gap: ${scaledGap}px;">${subs}</div>
            `;
        }
        return;
    }

    const rowsInput = parseInt(DOM.selectRows.value, 10) || 0;
    const colsInput = parseInt(DOM.selectCols.value, 10) || 0;
    const previewCount = count > 0 ? count : 4;
    const { rows, cols } = computeGridDimensions(previewCount, rowsInput, colsInput);
    const totalCells = Math.min(rows * cols, 25);
    const filledCells = Math.min(count, totalCells);

    DOM.layoutPreviewMeta.textContent = count > 0
        ? `${rows} × ${cols} · ${count} 窗`
        : `${rows} × ${cols} 预览`;

    DOM.layoutPreviewGrid.style.gridTemplateColumns = `repeat(${cols}, 1fr)`;
    DOM.layoutPreviewGrid.style.gridTemplateRows = `repeat(${rows}, 1fr)`;

    let html = '';
    for (let i = 0; i < totalCells; i++) {
        html += `<div class="preview-cell ${i < filledCells ? 'is-filled' : ''}">${i < filledCells ? i + 1 : ''}</div>`;
    }
    DOM.layoutPreviewGrid.innerHTML = html;
}

// ============================================================
// 显示器与窗口数据刷新
// ============================================================
function getMonitorSelection(index) {
    if (!state.selectedByMonitor.has(index)) {
        state.selectedByMonitor.set(index, new Set());
    }
    return state.selectedByMonitor.get(index);
}

function getMonitorShortLabel(index) {
    const monitor = state.monitors[index];
    if (monitor) {
        return monitor.short_name || monitor.name.replace(/\s*\(主\)$/, '');
    }
    return `显示器 ${index + 1}`;
}

function getCompactMonitorCode(index) {
    return `屏${index + 1}`;
}

async function handleManualRefresh() {
    animateButton(DOM.btnRefresh);
    await refreshMonitors(true);
    await refreshWindows(true);
}

async function refreshMonitors(preserveSelection = true) {
    try {
        const monitors = await callApi('get_monitors', [], () => state.monitors);
        if (!Array.isArray(monitors) || monitors.length === 0) return;

        state.monitors = monitors;

        for (const key of Array.from(state.selectedByMonitor.keys())) {
            if (key < 0 || key >= monitors.length) {
                state.selectedByMonitor.delete(key);
            }
        }
        for (const key of Array.from(state.controlledMonitors)) {
            if (key < 0 || key >= monitors.length) {
                state.controlledMonitors.delete(key);
            }
        }

        const primaryIdx = monitors.findIndex((m) => m.is_primary);
        const fallbackIdx = primaryIdx >= 0 ? primaryIdx : 0;
        if (!preserveSelection || state.selectedMonitorIndex < 0 || state.selectedMonitorIndex >= monitors.length) {
            state.selectedMonitorIndex = fallbackIdx;
        }

        state.selectedHwnds = getMonitorSelection(state.selectedMonitorIndex);
        renderMonitors();
        updateStatusText();
    } catch (err) {
        console.error('获取显示器失败:', err);
    }
}

async function refreshWindows(forceRender = false) {
    if (isRefreshingWindows) return;
    isRefreshingWindows = true;
    try {
        const windows = await callApi('get_windows', [], () => state.windows);
        if (!Array.isArray(windows)) return;

        state.windows = windows;

        const currentHwnds = new Set(windows.map((w) => w.hwnd));
        let changed = false;
        state.selectedByMonitor.forEach((selection) => {
            for (const hwnd of Array.from(selection)) {
                if (!currentHwnds.has(hwnd)) {
                    selection.delete(hwnd);
                    changed = true;
                }
            }
        });
        for (const hwnd of Array.from(state.arrangedByHwnd.keys())) {
            if (!currentHwnds.has(hwnd)) {
                state.arrangedByHwnd.delete(hwnd);
                changed = true;
            }
        }
        // 若某个勾选控制的显示器上已无任何存活的排布窗口，自动取消其控制勾选
        for (const monIdx of Array.from(state.controlledMonitors)) {
            if (getMonitorArrangedHwnds(monIdx).length === 0) {
                state.controlledMonitors.delete(monIdx);
                changed = true;
            }
        }

        updateStatusText();
        updateFilterCounts();

        if (state.isPanelExpanded) {
            renderMonitors();
            renderWindows(forceRender);
            renderLayoutPreview();
        }

        if (changed || forceRender) {
            syncMuteState();
        }
    } catch (err) {
        console.error('获取浏览器窗口列表失败:', err);
    } finally {
        isRefreshingWindows = false;
    }
}

function getBaseWindows() {
    if (!state.xFilterEnabled) {
        return state.windows;
    }
    return state.windows.filter((w) => matchesXCodeTitle(w.title));
}

function getScopedArrangedWindows(baseList) {
    if (state.controlledMonitors.size > 0) {
        return baseList.filter((w) => {
            const mon = state.arrangedByHwnd.get(w.hwnd);
            return mon !== undefined && state.controlledMonitors.has(mon);
        });
    }
    return baseList.filter((w) => state.arrangedByHwnd.get(w.hwnd) === state.selectedMonitorIndex);
}

function getFilteredWindows() {
    const baseList = getBaseWindows();
    let list = baseList;
    if (state.filterMode === 'unarranged') {
        list = baseList.filter((w) => !state.arrangedByHwnd.has(w.hwnd));
    } else if (state.filterMode === 'arranged') {
        list = getScopedArrangedWindows(baseList);
    }

    const q = state.searchQuery;
    if (q) {
        list = list.filter((w) => {
            const monitorLabel = getMonitorShortLabel(w.monitor_index).toLowerCase();
            const compactCode = getCompactMonitorCode(w.monitor_index).toLowerCase();
            return (
                w.title.toLowerCase().includes(q)
                || w.process_name.toLowerCase().includes(q)
                || monitorLabel.includes(q)
                || compactCode.includes(q)
            );
        });
    }
    return list;
}

function getSelectionOrderMap() {
    const order = new Map();
    let idx = 1;
    for (const hwnd of state.selectedHwnds) {
        order.set(hwnd, idx++);
    }
    return order;
}

function buildRenderSignature(filtered) {
    const itemsSig = filtered
        .map((w) => {
            const arrangedMon = state.arrangedByHwnd.has(w.hwnd)
                ? state.arrangedByHwnd.get(w.hwnd)
                : -1;
            return `${w.hwnd}|${w.monitor_index}|${arrangedMon}|${w.process_name}|${w.title}`;
        })
        .join('\n');
    const selectedSig = Array.from(state.selectedHwnds).join(',');
    const ctrlMonSig = getControlledMonitorsSorted().join(',');
    return `${state.selectedMonitorIndex}#${state.filterMode}#${state.xFilterEnabled}#${state.tilingMode}#${ctrlMonSig}#${state.searchQuery}#${selectedSig}#${itemsSig}`;
}

function renderMonitors() {
    const arrangedMons = getArrangedMonitorsList();
    if (arrangedMons.length >= 1) {
        DOM.btnToggleAllMonitors.hidden = false;
        const allControlled = arrangedMons.every((idx) => state.controlledMonitors.has(idx));
        DOM.btnToggleAllMonitors.textContent = allControlled ? '取消全控' : '全控已排';
    } else {
        DOM.btnToggleAllMonitors.hidden = true;
    }

    DOM.monitorsContainer.innerHTML = state.monitors.map((m, idx) => {
        const isActive = idx === state.selectedMonitorIndex;
        const arrangedCount = getMonitorArrangedHwnds(idx).length;
        const isControlled = state.controlledMonitors.has(idx);
        const baseName = m.short_name || m.name.replace(/\s*\(主\)$/, '');
        const countLabel = arrangedCount > 0 ? `已排 ${arrangedCount}` : '0';

        return `
            <div class="monitor-card ${isActive ? 'active' : ''} ${isControlled ? 'is-controlled' : ''}"
                 data-index="${idx}">
                <input type="checkbox" class="monitor-checkbox" data-monitor-ctrl="${idx}"
                       ${isControlled ? 'checked' : ''}
                       ${arrangedCount === 0 ? 'disabled' : ''}
                       aria-label="勾选控制 ${escapeHtml(baseName)} 的已排布窗口"
                       title="${arrangedCount > 0 ? '勾选以将该屏已排布窗口纳入媒体控制（支持多屏同时勾选）' : '此显示器暂无已排布窗口'}">
                <button type="button" class="monitor-select-btn" data-index="${idx}" aria-pressed="${isActive}">
                    <div class="monitor-info">
                        <span class="monitor-name-row">
                            <span class="monitor-name">${escapeHtml(baseName)}</span>
                            ${m.is_primary ? '<span class="monitor-primary-tag">主</span>' : ''}
                        </span>
                        <span class="monitor-meta">${m.width} × ${m.height}</span>
                    </div>
                    <span class="monitor-arranged-count ${arrangedCount > 0 ? 'has-count' : ''}"
                          title="此显示器当前实际已排布窗口数">${countLabel}</span>
                </button>
            </div>
        `;
    }).join('');
}

function updateFilterCounts() {
    const baseList = getBaseWindows();
    const total = baseList.length;
    let totalArranged = 0;
    for (const w of baseList) {
        if (state.arrangedByHwnd.has(w.hwnd)) totalArranged += 1;
    }
    const unarranged = total - totalArranged;
    const scopedArranged = getScopedArrangedWindows(baseList).length;

    DOM.windowsTotalCount.textContent = String(total);
    DOM.countAll.textContent = String(total);
    DOM.countUnarranged.textContent = String(unarranged);
    DOM.countArranged.textContent = String(scopedArranged);

    if (state.controlledMonitors.size > 0) {
        DOM.labelArrangedTab.textContent = '控屏已排';
    } else {
        DOM.labelArrangedTab.textContent = `${getCompactMonitorCode(state.selectedMonitorIndex)}已排`;
    }

    DOM.btnResetArranged.hidden = state.arrangedByHwnd.size === 0;
}

function updateFilterHint(filtered) {
    const hints = [];
    if (state.xFilterEnabled) {
        const hiddenByX = state.windows.length - getBaseWindows().length;
        hints.push(`X 过滤已筛除 ${hiddenByX} 窗`);
    }
    if (state.filterMode === 'arranged' && state.controlledMonitors.size > 0) {
        const codes = getControlledMonitorsSorted().map(getCompactMonitorCode).join('+');
        hints.push(`范围: ${codes}`);
    }
    if (state.selectedHwnds.size > 0) {
        const visibleSet = new Set(filtered.map((w) => w.hwnd));
        let hiddenSelected = 0;
        for (const hwnd of state.selectedHwnds) {
            if (!visibleSet.has(hwnd)) hiddenSelected += 1;
        }
        if (hiddenSelected > 0) {
            hints.push(`视图外另有 ${hiddenSelected} 个已选`);
        }
    }
    DOM.filterHint.textContent = hints.join(' · ');
}

function setActiveFilterTabUI(mode) {
    state.filterMode = mode;
    DOM.filterSegmented.querySelectorAll('.seg-btn').forEach((el) => {
        const active = el.getAttribute('data-filter') === mode;
        el.classList.toggle('is-active', active);
        el.setAttribute('aria-pressed', String(active));
    });
}

function renderWindows(force = false) {
    const filtered = getFilteredWindows();
    updateFilterCounts();
    updateFilterHint(filtered);

    const signature = buildRenderSignature(filtered);
    if (!force && signature === state.lastRenderedSignature) {
        updateSelectAllButtonText(filtered);
        return;
    }
    state.lastRenderedSignature = signature;

    if (filtered.length === 0) {
        let message = '未找到匹配的浏览器窗口';
        if (state.windows.length === 0) {
            message = '未检测到运行中的浏览器窗口';
        } else if (state.xFilterEnabled && getBaseWindows().length === 0) {
            message = '当前未检测到包含字母+数字编号的浏览器窗口';
        } else if (!state.searchQuery && state.filterMode === 'unarranged') {
            message = '所有浏览器窗口均已排布';
        } else if (!state.searchQuery && state.filterMode === 'arranged') {
            message = state.controlledMonitors.size > 0
                ? '所勾选显示器暂无已排布窗口'
                : `${getMonitorShortLabel(state.selectedMonitorIndex)} 暂无已排布窗口`;
        }
        DOM.windowsContainer.innerHTML = `<p class="empty-state">${message}</p>`;
        updateSelectAllButtonText(filtered);
        return;
    }

    const orderMap = getSelectionOrderMap();
    const isMasterMode = state.tilingMode !== 'grid';

    DOM.windowsContainer.innerHTML = filtered.map((w) => {
        const orderNum = orderMap.get(w.hwnd) || 0;
        const isChecked = orderNum > 0;
        const isArranged = state.arrangedByHwnd.has(w.hwnd);
        const arrangedMon = isArranged ? state.arrangedByHwnd.get(w.hwnd) : w.monitor_index;
        const badgeText = isArranged
            ? `已排 · ${getCompactMonitorCode(arrangedMon)}`
            : getCompactMonitorCode(w.monitor_index);
        const badgeTitle = isArranged
            ? `已排布到 ${getMonitorShortLabel(arrangedMon)}`
            : `当前位于 ${getMonitorShortLabel(w.monitor_index)}（未排布）`;
        const orderLabel = isMasterMode && orderNum === 1 ? '主' : `#${orderNum}`;
        const orderClass = isMasterMode && orderNum === 1 ? 'window-order is-primary-slot' : 'window-order';

        return `
            <label class="window-item" data-hwnd="${w.hwnd}">
                <input type="checkbox" class="window-checkbox" data-hwnd="${w.hwnd}"
                       ${isChecked ? 'checked' : ''}>
                <div class="window-info">
                    <span class="window-title" title="${escapeHtml(w.title)}">${escapeHtml(w.title)}</span>
                    <span class="window-meta">${escapeHtml(w.process_name)} · PID ${w.pid}</span>
                </div>
                <span class="${orderClass}" data-order-for="${w.hwnd}" ${isChecked ? '' : 'hidden'}>${isChecked ? orderLabel : ''}</span>
                <span class="window-badge ${isArranged ? 'is-arranged' : ''}"
                      title="${escapeHtml(badgeTitle)}">
                    ${isArranged ? '<span class="status-dot" aria-hidden="true"></span>' : ''}
                    ${escapeHtml(badgeText)}
                </span>
            </label>
        `;
    }).join('');
    updateSelectAllButtonText(filtered);
}

function syncVisibleSelectionBadges() {
    const orderMap = getSelectionOrderMap();
    const isMasterMode = state.tilingMode !== 'grid';
    DOM.windowsContainer.querySelectorAll('.window-item').forEach((row) => {
        const hwnd = parseInt(row.getAttribute('data-hwnd'), 10);
        const cb = row.querySelector('.window-checkbox');
        const badge = row.querySelector('[data-order-for]');
        const orderNum = orderMap.get(hwnd) || 0;
        if (cb) cb.checked = orderNum > 0;
        if (badge) {
            if (orderNum > 0) {
                badge.hidden = false;
                badge.textContent = isMasterMode && orderNum === 1 ? '主' : `#${orderNum}`;
                badge.classList.toggle('is-primary-slot', isMasterMode && orderNum === 1);
            } else {
                badge.hidden = true;
                badge.textContent = '';
                badge.classList.remove('is-primary-slot');
            }
        }
    });
}

function renderDummyData() {
    state.monitors = [
        { index: 0, name: '显示器 1 (主)', short_name: '显示器 1', width: 2560, height: 1400, left: 0, top: 0, is_primary: true },
        { index: 1, name: '显示器 2', short_name: '显示器 2', width: 1920, height: 1040, left: 2560, top: 0, is_primary: false },
    ];
    state.windows = [
        { hwnd: 101, title: 'ABC-123 演示流 01 - Google Chrome', process_name: 'chrome.exe', pid: 4812, monitor_index: 0 },
        { hwnd: 102, title: 'MOD2XXX 弹窗播放器 - Google Chrome', process_name: 'chrome.exe', pid: 4812, monitor_index: 0 },
        { hwnd: 103, title: 'DEMO-1024 多路画面 - Microsoft Edge', process_name: 'msedge.exe', pid: 9024, monitor_index: 0 },
        { hwnd: 104, title: 'Google Chrome - 新标签页', process_name: 'chrome.exe', pid: 4812, monitor_index: 0 },
        { hwnd: 105, title: 'VID2 PRO 202601 - Firefox', process_name: 'firefox.exe', pid: 5612, monitor_index: 1 },
        { hwnd: 106, title: 'GitHub - WindowsTool', process_name: 'msedge.exe', pid: 9024, monitor_index: 1 },
    ];
    state.selectedByMonitor = new Map();
    state.arrangedByHwnd = new Map();
    state.controlledMonitors = new Set();
    state.selectedMonitorIndex = 0;
    state.selectedHwnds = getMonitorSelection(0);
    renderMonitors();
    renderWindows(true);
    renderLayoutPreview();
    updateStatusText();
    updateMuteButtonUI();
}

// ============================================================
// 选择与多屏联动交互
// ============================================================
function handleMonitorClick(e) {
    // 点击控麦复选框时交给 change 事件处理，不干扰切换显示器
    if (e.target.closest('.monitor-checkbox')) return;

    const btn = e.target.closest('.monitor-select-btn');
    if (!btn) return;

    const newIndex = parseInt(btn.getAttribute('data-index'), 10);
    if (Number.isNaN(newIndex)) return;

    const changedMonitor = newIndex !== state.selectedMonitorIndex;
    state.selectedMonitorIndex = newIndex;
    state.selectedHwnds = getMonitorSelection(newIndex);

    // 切换显示器时联动右侧列表：
    // 若未开启多屏复选框：
    // - 当前屏有已排窗口，且全部窗口均已排完（或原本就在“已排布”页）-> 自动展示当前屏已排窗口
    // - 当前屏尚无已排窗口，原本在“已排布”页且还有未排窗口 -> 自动切到“未排布”方便直接挑选
    if (state.controlledMonitors.size === 0) {
        const baseList = getBaseWindows();
        const newMonArrangedCount = getMonitorArrangedHwnds(newIndex).length;
        const unarrangedCount = baseList.filter((w) => !state.arrangedByHwnd.has(w.hwnd)).length;
        if (newMonArrangedCount > 0 && (state.filterMode === 'arranged' || unarrangedCount === 0)) {
            setActiveFilterTabUI('arranged');
        } else if (newMonArrangedCount === 0 && state.filterMode === 'arranged' && unarrangedCount > 0) {
            setActiveFilterTabUI('unarranged');
        }
    }

    if (changedMonitor || state.filterMode === 'arranged') {
        renderMonitors();
        updateStatusText();
        renderWindows(true);
        renderLayoutPreview();
        syncMuteState();
    }
}

function handleMonitorControlToggle(e) {
    const cb = e.target.closest('.monitor-checkbox');
    if (!cb) return;

    const monIdx = parseInt(cb.getAttribute('data-monitor-ctrl'), 10);
    if (Number.isNaN(monIdx)) return;

    if (cb.checked) {
        state.controlledMonitors.add(monIdx);
        // 勾选控制屏后立即切到已排布视图，直观展示当前纳入控制的全部屏幕窗口
        setActiveFilterTabUI('arranged');
    } else {
        state.controlledMonitors.delete(monIdx);
    }

    renderMonitors();
    updateStatusText();
    renderWindows(true);
    syncMuteState();
}

function toggleAllControlledMonitors() {
    const arrangedMons = getArrangedMonitorsList();
    if (arrangedMons.length === 0) return;

    const allControlled = arrangedMons.every((idx) => state.controlledMonitors.has(idx));
    if (allControlled) {
        state.controlledMonitors.clear();
    } else {
        arrangedMons.forEach((idx) => state.controlledMonitors.add(idx));
        setActiveFilterTabUI('arranged');
    }

    renderMonitors();
    updateStatusText();
    renderWindows(true);
    syncMuteState();
}

function handleFilterModeClick(e) {
    const btn = e.target.closest('.seg-btn');
    if (!btn) return;

    const mode = btn.getAttribute('data-filter');
    if (!mode || mode === state.filterMode) return;

    setActiveFilterTabUI(mode);
    renderWindows(true);
}

function resetArrangedMarks() {
    state.arrangedByHwnd.clear();
    state.controlledMonitors.clear();
    if (state.filterMode === 'arranged') {
        setActiveFilterTabUI('all');
    }
    renderMonitors();
    updateStatusText();
    renderWindows(true);
    renderLayoutPreview();
    syncMuteState();
}

function handleWindowSelect(e) {
    const input = e.target.closest('.window-checkbox');
    if (!input) return;

    const hwnd = parseInt(input.getAttribute('data-hwnd'), 10);
    if (Number.isNaN(hwnd)) return;

    if (input.checked) {
        state.selectedHwnds.add(hwnd);
    } else {
        state.selectedHwnds.delete(hwnd);
    }

    syncVisibleSelectionBadges();
    const filtered = getFilteredWindows();
    state.lastRenderedSignature = buildRenderSignature(filtered);
    updateStatusText();
    updateFilterHint(filtered);
    updateSelectAllButtonText(filtered);
    renderLayoutPreview();
    syncMuteState();
}

function selectAllFiltered() {
    const filtered = getFilteredWindows();
    if (filtered.length === 0) return;

    const allSelected = filtered.every((w) => state.selectedHwnds.has(w.hwnd));
    filtered.forEach((w) => {
        if (allSelected) {
            state.selectedHwnds.delete(w.hwnd);
        } else {
            state.selectedHwnds.add(w.hwnd);
        }
    });

    syncVisibleSelectionBadges();
    state.lastRenderedSignature = buildRenderSignature(filtered);
    updateStatusText();
    updateFilterHint(filtered);
    updateSelectAllButtonText(filtered);
    renderLayoutPreview();
    syncMuteState();
}

function clearAllSelections() {
    state.selectedHwnds.clear();
    syncVisibleSelectionBadges();
    const filtered = getFilteredWindows();
    state.lastRenderedSignature = buildRenderSignature(filtered);
    updateStatusText();
    updateFilterHint(filtered);
    updateSelectAllButtonText(filtered);
    renderLayoutPreview();
    syncMuteState();
}

function updateSelectAllButtonText(filtered) {
    if (!filtered || filtered.length === 0) {
        DOM.btnSelectAll.textContent = '全选';
        return;
    }
    DOM.btnSelectAll.textContent = filtered.every((w) => state.selectedHwnds.has(w.hwnd))
        ? '取消全选'
        : '全选';
}

function updateStatusText() {
    const info = getControlTargetInfo();
    DOM.selectedCount.textContent = info.statusText;
    DOM.selectedCount.classList.toggle('has-selection', info.hwnds.length > 0);
    DOM.targetMonitorTag.textContent = info.targetBadge;
    DOM.targetMonitorTag.classList.toggle('is-multi-control', info.isMultiHighlight);
}

// ============================================================
// 一键功能
// ============================================================
function requireControlTargets(actionLabel) {
    const info = getControlTargetInfo();
    if (info.hwnds.length === 0) {
        showNotice(`请先勾选窗口，或勾选已排布的显示器后再执行${actionLabel}`);
        return null;
    }
    return info;
}

function arrangeSelected() {
    const targetMonitor = state.selectedMonitorIndex;
    let hwnds = Array.from(state.selectedHwnds);
    const fromManualSelection = hwnds.length > 0;

    // 若未手动勾选新窗口，但当前显示器已有排布窗口，则按新排版参数直接重排当前屏
    if (hwnds.length === 0) {
        hwnds = getMonitorArrangedHwnds(targetMonitor);
    }

    if (hwnds.length === 0) {
        showNotice('请先勾选需要排列的浏览器窗口');
        return;
    }

    animateButton(DOM.btnArrange);
    const rows = parseInt(DOM.selectRows.value, 10) || 0;
    const cols = parseInt(DOM.selectCols.value, 10) || 0;
    const gap = parseInt(DOM.inputGap.value, 10) || 0;
    const layoutMode = state.tilingMode;
    const mainRatio = state.mainRatio / 100;

    callApi(
        'arrange_windows',
        [hwnds, targetMonitor, rows, cols, gap, layoutMode, mainRatio, state.backupEnabled],
        () => ({ ok: true, arranged: hwnds.length, arranged_hwnds: hwnds, monitor_index: targetMonitor, denied: 0 })
    )
        .then((res) => {
            if (!res || !res.ok) {
                if (res && res.denied > 0) {
                    showNotice('所选浏览器窗口以管理员权限运行，请以管理员身份启动 WinTool');
                } else {
                    showNotice('排列窗口失败，请刷新窗口列表后重试');
                }
                return;
            }

            const doneHwnds = Array.isArray(res.arranged_hwnds) ? res.arranged_hwnds : hwnds;
            const monIdx = Number.isInteger(res.monitor_index) ? res.monitor_index : targetMonitor;
            doneHwnds.forEach((h) => state.arrangedByHwnd.set(h, monIdx));

            // 排布完成后清空本屏的临时手动勾选，转为由该显示器直接接管已排布窗口的媒体控制
            if (fromManualSelection) {
                doneHwnds.forEach((h) => state.selectedHwnds.delete(h));
            }

            refreshWindows(true);
            if (state.backupEnabled) {
                DOM.backupIndicatorDot.hidden = false;
            }

            if (res.denied > 0) {
                showNotice(`已排列 ${res.arranged} 个窗口，另有 ${res.denied} 个管理员权限窗口无法移动`);
                return;
            }
            if (state.isPanelExpanded) {
                collapsePanel();
            }
        })
        .catch((err) => {
            console.error('排列窗口异常:', err);
            showNotice('排列窗口时发生异常，请稍后重试');
        });
}

function restoreSelected() {
    animateButton(DOM.btnRestore);
    callApi('restore_windows', [], () => ({ ok: false, reason: 'no_snapshot' }))
        .then((res) => {
            if (!res || !res.ok) {
                if (res && res.denied > 0) {
                    showNotice('还原失败：目标窗口需要管理员权限');
                } else {
                    showNotice('暂无可还原的快照，请先执行一次排列');
                }
                return;
            }

            if (Array.isArray(res.restored_hwnds)) {
                res.restored_hwnds.forEach((h) => state.arrangedByHwnd.delete(h));
            }
            refreshWindows(true);

            if (res.denied > 0) {
                showNotice(`已还原 ${res.restored} 个窗口，另有 ${res.denied} 个管理员权限窗口无法还原`);
            }
        })
        .catch((err) => {
            console.error('还原窗口异常:', err);
            showNotice('还原窗口时发生异常，请稍后重试');
        });
}

function playSelected() {
    const info = requireControlTargets('播放');
    if (!info) return;

    animateButton(DOM.btnPlay);
    callApi('control_media', [info.hwnds, 'play'])
        .catch((err) => {
            console.error('一键播放异常:', err);
            showNotice('发送播放指令失败，请稍后重试');
        });
}

function pauseSelected() {
    const info = requireControlTargets('暂停');
    if (!info) return;

    animateButton(DOM.btnPause);
    callApi('control_media', [info.hwnds, 'pause'])
        .catch((err) => {
            console.error('一键暂停异常:', err);
            showNotice('发送暂停指令失败，请稍后重试');
        });
}

function syncMuteState() {
    syncAudioState();
}

function syncAudioState() {
    const token = ++muteSyncToken;
    const info = getControlTargetInfo();
    const allHwnds = state.windows.map((w) => w.hwnd);

    if (info.hwnds.length === 0) {
        state.isMuted = false;
        updateMuteButtonUI();
    } else {
        callApi('get_audio_state', [info.hwnds, false], () => ({
            has_session: true,
            is_muted: state.isMuted,
            volume: state.volume,
        }))
            .then((res) => {
                if (token !== muteSyncToken || !res) return;
                if (typeof res.is_muted === 'boolean') {
                    state.isMuted = res.is_muted;
                    updateMuteButtonUI();
                }
                if (
                    state.volumeScope === 'selected'
                    && !isAdjustingVolume
                    && res.has_session
                    && Number.isFinite(res.volume)
                ) {
                    state.volume = clamp(Math.round(res.volume), 0, 100);
                    updateVolumeUI();
                }
            })
            .catch((err) => console.error('同步受控音频状态异常:', err));
    }

    if (state.volumeScope === 'all' && !isAdjustingVolume) {
        callApi('get_audio_state', [allHwnds, true], () => ({
            has_session: true,
            is_muted: state.isMuted,
            volume: state.volume,
        }))
            .then((res) => {
                if (token !== muteSyncToken || isAdjustingVolume || !res) return;
                if (res.has_session && Number.isFinite(res.volume)) {
                    state.volume = clamp(Math.round(res.volume), 0, 100);
                    updateVolumeUI();
                }
            })
            .catch((err) => console.error('同步全局音量状态异常:', err));
    }
}

function syncVolumeSliderVisuals(val) {
    const slider = DOM.inputVolume;
    slider.value = String(val);
    slider.setAttribute('aria-valuetext', `${val}%`);
    slider.style.setProperty('--attr-min', slider.min || '0');
    slider.style.setProperty('--attr-max', slider.max || '100');
    slider.style.setProperty('--control-value', String(val));
}

function updateVolumeUI() {
    const vol = clamp(Math.round(state.volume), 0, 100);
    state.volume = vol;
    syncVolumeSliderVisuals(vol);
    DOM.volumeValue.value = `${vol}%`;
    DOM.volumePresets.querySelectorAll('.preset-btn').forEach((btn) => {
        const presetVal = parseInt(btn.getAttribute('data-vol-preset'), 10);
        btn.classList.toggle('is-active', presetVal === vol);
    });
}

function applyVolumeScopeUI() {
    DOM.volumeScopeSegmented.querySelectorAll('.seg-btn').forEach((el) => {
        const active = el.getAttribute('data-vol-scope') === state.volumeScope;
        el.classList.toggle('is-active', active);
        el.setAttribute('aria-pressed', String(active));
    });
    const scopeHint = state.volumeScope === 'all'
        ? '拖动或滚轮调节所有浏览器窗口音量'
        : '拖动或滚轮调节当前受控窗口音量';
    DOM.inputVolume.setAttribute('title', scopeHint);
}

function handleVolumeScopeClick(e) {
    const btn = e.target.closest('[data-vol-scope]');
    if (!btn) return;
    const scope = btn.getAttribute('data-vol-scope');
    if ((scope !== 'all' && scope !== 'selected') || scope === state.volumeScope) return;
    state.volumeScope = scope;
    applyVolumeScopeUI();
    savePrefs();
    syncAudioState();
}

function handleVolumePresetClick(e) {
    const btn = e.target.closest('[data-vol-preset]');
    if (!btn) return;
    const presetVal = parseInt(btn.getAttribute('data-vol-preset'), 10);
    if (!Number.isFinite(presetVal)) return;
    animateButton(btn);
    applyVolume(presetVal, { commit: true });
}

function handleVolumeWheel(e) {
    e.preventDefault();
    const delta = e.deltaY < 0 ? 5 : -5;
    const next = clamp(state.volume + delta, 0, 100);
    if (next === state.volume) return;
    applyVolume(next, { commit: false });
    clearTimeout(volumeWheelCommitTimer);
    volumeWheelCommitTimer = setTimeout(() => {
        applyVolume(state.volume, { commit: true });
    }, 180);
}

function resolveVolumeTargets(commit) {
    if (state.volumeScope === 'all') {
        return { hwnds: state.windows.map((w) => w.hwnd), allWindows: true, valid: true };
    }
    const info = getControlTargetInfo();
    if (info.hwnds.length === 0) {
        if (commit) {
            showNotice('请先勾选窗口，或勾选已排布的显示器后再调节音量（或切换为“全部窗口”）');
        }
        return { hwnds: [], allWindows: false, valid: false };
    }
    return { hwnds: info.hwnds, allWindows: false, valid: true };
}

function dispatchVolumeToBackend(vol, commit) {
    const target = resolveVolumeTargets(commit);
    if (!target.valid) return;

    callApi('set_volume', [target.hwnds, vol, target.allWindows], () => ({
        ok: true,
        count: 1,
        volume: vol,
        muted: false,
    }))
        .then((res) => {
            if (!res || !res.ok) {
                if (commit) {
                    showNotice('当前目标浏览器窗口暂无活跃音频会话（请先播放一次音频）');
                }
                return;
            }
            if (typeof res.muted === 'boolean') {
                state.isMuted = res.muted;
                updateMuteButtonUI();
            }
        })
        .catch((err) => {
            console.error('音量调节异常:', err);
            if (commit) {
                showNotice('音量调节失败，请稍后重试');
            }
        });
}

function applyVolume(volPercent, { commit = false } = {}) {
    const vol = clamp(Math.round(Number.isFinite(volPercent) ? volPercent : state.volume), 0, 100);
    state.volume = vol;
    updateVolumeUI();

    if (commit) {
        if (volumeThrottleTimer) {
            clearTimeout(volumeThrottleTimer);
            volumeThrottleTimer = null;
        }
        pendingVolumeCommit = null;
        dispatchVolumeToBackend(vol, true);
        return;
    }

    if (!volumeThrottleTimer) {
        dispatchVolumeToBackend(vol, false);
        volumeThrottleTimer = setTimeout(() => {
            volumeThrottleTimer = null;
            if (pendingVolumeCommit !== null) {
                const queued = pendingVolumeCommit;
                pendingVolumeCommit = null;
                dispatchVolumeToBackend(queued, false);
            }
        }, 45);
    } else {
        pendingVolumeCommit = vol;
    }
}

function muteSelected() {
    const info = requireControlTargets('静音控制');
    if (!info) return;

    const nextMuted = !state.isMuted;
    animateButton(DOM.btnMute);

    callApi('toggle_mute', [info.hwnds, nextMuted], () => ({
        ok: true,
        count: 1,
        muted: nextMuted,
    }))
        .then((res) => {
            if (!res || !res.ok) {
                showNotice('当前受控的浏览器窗口暂无活跃音频会话');
                return;
            }
            state.isMuted = Boolean(res.muted);
            updateMuteButtonUI();
        })
        .catch((err) => {
            console.error('静音操作异常:', err);
            showNotice('静音控制失败，请稍后重试');
        });
}

function updateMuteButtonUI() {
    const isMuted = state.isMuted;
    const label = isMuted ? '恢复音量' : '静音';
    DOM.btnMute.setAttribute('aria-pressed', String(isMuted));
    DOM.btnMute.setAttribute('aria-label', label);
    DOM.btnMute.setAttribute('title', label);

    if (isMuted) {
        DOM.muteIcon.innerHTML = `
            <line x1="23" y1="9" x2="17" y2="15"/>
            <line x1="17" y1="9" x2="23" y2="15"/>
            <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>
        `;
    } else {
        DOM.muteIcon.innerHTML = `
            <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>
            <path d="M19.07 4.93a10 10 0 0 1 0 14.14M15.54 8.46a5 5 0 0 1 0 7.07"/>
        `;
    }
}

function closeSelected() {
    const info = requireControlTargets('关闭');
    if (!info) return;
    if (isClosingConfirmOpen) return;

    animateButton(DOM.btnClose);
    isClosingConfirmOpen = true;

    callApi('close_windows', [info.hwnds])
        .then((res) => {
            if (!res || res.cancelled) return;
            if (res.ok) {
                setTimeout(() => refreshWindows(true), 500);
            }
            if (res.denied > 0) {
                showNotice(`有 ${res.denied} 个管理员权限窗口无法关闭，请以管理员身份运行 WinTool`);
            } else if (!res.ok) {
                showNotice('关闭窗口失败，目标窗口可能已关闭');
            }
        })
        .catch((err) => {
            console.error('关闭窗口异常:', err);
            showNotice('关闭窗口时发生异常，请稍后重试');
        })
        .finally(() => {
            isClosingConfirmOpen = false;
        });
}

// ============================================================
// 实时内存预警与崩溃恢复加密备份面板
// ============================================================
function refreshMemoryStatus() {
    callApi('get_memory_status', [], () => ({
        total_gb: 16,
        avail_gb: 4.8,
        used_gb: 11.2,
        used_percent: 70,
        level: 'normal',
    }))
        .then((mem) => {
            if (!mem || !Number.isFinite(mem.avail_gb)) return;
            const level = mem.level || 'normal';
            DOM.memoryPill.setAttribute('data-level', level);
            if (level === 'danger') {
                DOM.memoryPill.textContent = `内存紧张 ${mem.avail_gb.toFixed(1)}G`;
            } else if (level === 'warn') {
                DOM.memoryPill.textContent = `余 ${mem.avail_gb.toFixed(1)}G`;
            } else {
                DOM.memoryPill.textContent = `余 ${mem.avail_gb.toFixed(1)}G`;
            }
            DOM.memoryPill.setAttribute(
                'title',
                `物理内存已用 ${mem.used_gb.toFixed(1)}G / ${mem.total_gb.toFixed(1)}G (${mem.used_percent}%)，剩余 ${mem.avail_gb.toFixed(2)}G`
            );
        })
        .catch((err) => console.error('读取内存状态失败:', err));
}

function refreshBackupIndicator() {
    callApi('get_session_backup', [], () => ({ exists: false, monitors: [] }))
        .then((res) => {
            DOM.backupIndicatorDot.hidden = !(res && res.exists);
        })
        .catch(() => {});
}

function openBackupDialog() {
    DOM.toggleBackupEnabled.checked = state.backupEnabled;
    DOM.backupSummary.textContent = '正在读取本地加密记录...';
    const show = () => {
        if (!DOM.backupDialog.open) {
            DOM.backupDialog.showModal();
        }
        loadAndRenderBackupDialog();
    };
    if (state.isPanelExpanded) {
        show();
    } else {
        expandPanel().then(show);
    }
}

function loadAndRenderBackupDialog() {
    callApi('get_session_backup', [], () => ({
        exists: false,
        updated_at: '',
        total_windows: 0,
        url_count: 0,
        monitors: [],
    }))
        .then((data) => {
            state.backupCache = data;
            DOM.backupIndicatorDot.hidden = !(data && data.exists);
            renderBackupDialogContent(data);
        })
        .catch((err) => {
            console.error('读取加密备份失败:', err);
            DOM.backupSummary.textContent = '读取本地加密记录失败';
        });
}

function renderBackupDialogContent(data) {
    if (!data || !data.exists || !Array.isArray(data.monitors) || data.monitors.length === 0) {
        DOM.backupSummary.textContent = state.backupEnabled
            ? '自动加密备份已开启，执行排列后将自动存档'
            : '自动加密备份已关闭，当前不会写入本地记录';
        DOM.backupBulkActions.hidden = true;
        DOM.backupListContainer.innerHTML = '<p class="empty-state">暂无本地加密备份记录</p>';
        return;
    }

    DOM.backupSummary.textContent = `上次备份 ${data.updated_at} · 共 ${data.total_windows} 窗（${data.url_count} 窗已捕获链接）`;
    DOM.backupBulkActions.hidden = false;
    DOM.btnReopenAllBackup.disabled = data.url_count === 0;

    const modeNames = { grid: '网格', 'master-left': '左主右副', 'master-top': '上主下副' };
    DOM.backupListContainer.innerHTML = data.monitors.map((mon, mIdx) => {
        const hasAnyUrl = mon.windows.some((w) => Boolean(w.url));
        const rowsHtml = mon.windows.map((w, wIdx) => {
            const copyText = w.code || w.title;
            const subText = w.url ? '已捕获地址栏链接（支持隐私重开）' : '无地址栏弹窗（仅保存标题/编号）';
            return `
                <div class="backup-win-row">
                    ${w.code ? `<span class="backup-code-chip">${escapeHtml(w.code)}</span>` : ''}
                    <div class="backup-win-info">
                        <span class="backup-win-title" title="${escapeHtml(w.title)}">${escapeHtml(w.title || '无标题窗口')}</span>
                        <span class="backup-win-sub ${w.url ? 'has-url' : ''}">${subText}</span>
                    </div>
                    <div class="backup-row-actions">
                        ${w.url ? `<button type="button" class="btn btn-row-mini btn-open-url" data-backup-open="${mIdx}:${wIdx}">隐私打开</button>` : ''}
                        <button type="button" class="btn btn-row-mini" data-backup-copy="${escapeHtml(copyText)}">复制</button>
                    </div>
                </div>
            `;
        }).join('');

        return `
            <div class="backup-monitor-group">
                <div class="backup-monitor-header">
                    <div>
                        <span>${escapeHtml(mon.monitor_name)}</span>
                        <span class="backup-monitor-meta">${modeNames[mon.layout_mode] || '网格'} · ${mon.windows.length} 窗</span>
                    </div>
                    ${hasAnyUrl ? `<button type="button" class="btn btn-row-mini btn-open-url" data-backup-open-mon="${mIdx}">重开本屏</button>` : ''}
                </div>
                ${rowsHtml}
            </div>
        `;
    }).join('');
}

function handleBackupToggle(e) {
    state.backupEnabled = e.target.checked;
    savePrefs();
    if (state.backupCache) {
        renderBackupDialogContent(state.backupCache);
    }
}

function handleClearBackup() {
    callApi('clear_session_backup', [], () => ({ ok: true }))
        .then(() => {
            state.backupCache = { exists: false, updated_at: '', total_windows: 0, url_count: 0, monitors: [] };
            DOM.backupIndicatorDot.hidden = true;
            renderBackupDialogContent(state.backupCache);
        })
        .catch((err) => console.error('清空加密备份失败:', err));
}

function handleReopenAllBackup() {
    const data = state.backupCache;
    if (!data || !Array.isArray(data.monitors)) return;
    const items = [];
    data.monitors.forEach((m) => {
        m.windows.forEach((w) => {
            if (w.url) items.push(w);
        });
    });
    if (items.length === 0) return;
    callApi('reopen_backup_urls', [items])
        .then((res) => {
            if (res && res.ok) {
                DOM.backupSummary.textContent = `已用隐私模式重新打开 ${res.launched} 个窗口`;
            }
        })
        .catch((err) => console.error('批量隐私重开失败:', err));
}

function handleCopyAllBackupCodes() {
    const data = state.backupCache;
    if (!data || !Array.isArray(data.monitors)) return;
    const lines = [];
    data.monitors.forEach((m) => {
        m.windows.forEach((w) => {
            const text = w.code || w.title;
            if (text) lines.push(text);
        });
    });
    if (lines.length === 0) return;
    copyTextToClipboard(lines.join('\n'), DOM.btnCopyAllCodes, '已复制全部');
}

function handleBackupListClick(e) {
    const openBtn = e.target.closest('[data-backup-open]');
    if (openBtn && state.backupCache) {
        const [mIdx, wIdx] = openBtn.getAttribute('data-backup-open').split(':').map(Number);
        const item = state.backupCache.monitors[mIdx]?.windows[wIdx];
        if (item && item.url) {
            callApi('reopen_backup_urls', [[item]]);
        }
        return;
    }

    const openMonBtn = e.target.closest('[data-backup-open-mon]');
    if (openMonBtn && state.backupCache) {
        const mIdx = parseInt(openMonBtn.getAttribute('data-backup-open-mon'), 10);
        const items = (state.backupCache.monitors[mIdx]?.windows || []).filter((w) => Boolean(w.url));
        if (items.length > 0) {
            callApi('reopen_backup_urls', [items]);
        }
        return;
    }

    const copyBtn = e.target.closest('[data-backup-copy]');
    if (copyBtn) {
        const text = copyBtn.getAttribute('data-backup-copy') || '';
        if (text) {
            copyTextToClipboard(text, copyBtn, '已复制');
        }
    }
}

function copyTextToClipboard(text, triggerBtn, doneLabel) {
    const original = triggerBtn.textContent;
    const markDone = () => {
        triggerBtn.textContent = doneLabel;
        setTimeout(() => {
            triggerBtn.textContent = original;
        }, 1200);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(markDone).catch(() => {});
    }
}

// ============================================================
// 工具函数
// ============================================================
function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
}

function showNotice(message) {
    DOM.noticeMessage.textContent = message;
    const openDialog = () => {
        if (!DOM.noticeDialog.open) {
            DOM.noticeDialog.showModal();
        }
    };

    if (state.isPanelExpanded) {
        openDialog();
    } else {
        expandPanel().then(openDialog);
    }
}

function animateButton(btnEl) {
    btnEl.classList.remove('is-clicking');
    void btnEl.offsetWidth;
    btnEl.classList.add('is-clicking');
    clearTimeout(btnEl._clickAnimTimer);
    btnEl._clickAnimTimer = setTimeout(() => {
        btnEl.classList.remove('is-clicking');
    }, 150);
}

const HTML_ENTITIES = {
    '"': '&quot;',
    '&': '&amp;',
    "'": '&#39;',
    '<': '&lt;',
    '>': '&gt;',
};

function escapeHtml(string) {
    return String(string).replace(/["'&<>]/g, (ch) => HTML_ENTITIES[ch]);
}

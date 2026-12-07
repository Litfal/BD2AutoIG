"""主窗口：抽抽乐页 + 服装收集页。"""

from __future__ import annotations

from ctypes import wintypes
from datetime import datetime
import math
import re

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QImage, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import VERSION
from .collection import Costume, load_progress
from .collection_page import (
    CARD_ICON,
    CARD_SIZE,
    CollectionPage,
    CostumeCardFrame,
    FixedIcon,
    card_icon_fit,
)
from .config import (
    DEFAULT_GAME_WINDOW_WIDTH,
    MAX_CYCLES_CEILING,
    MAX_CYCLES_FLOOR,
    WINDOW_RESIZE_SETTLE_MS,
    calc_16_9_height,
    clamp_max_cycles,
    load_config,
    save_config,
)
from .dialogs import show_alert
from .flow_dialog import FlowDialog
from .game_window import (
    WM_HOTKEY,
    capture_window,
    client_size,
    find_game_window,
    is_client_size_close,
    is_stop_hotkey_down,
    register_stop_hotkey,
    resize_client_window,
    unregister_stop_hotkey,
)
from .icon_image import costume_pixmap
from .i18n import LANGUAGE_OPTIONS, get_language, init_language, set_language, tr
from .paths import SAMPLES_DIR
from .recognize import catalog_map, format_hits, short_name, unknown_slots
from .samples import SampleLibrary, save_last_round
from .slots import annotate_slots, crop_slots, resolve_slot_rects
from .sound import play_sound
from .spin_box import NumberEdit
from .stats import flush_stats, record_pull
from .stats_page import StatsPage
from .wanted import (
    WANT_LABELS,
    count_wanted,
    format_wanted_counts,
    has_expected_rule,
    load_wanted,
    meets_expected,
    resolve_wanted,
)
from .wanted_dialog import WantedDialog
from .worker import RerollWorker


def _gear_icon(size: int = 32, color: str = "#eceef2") -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    path = QPainterPath()
    path.setFillRule(Qt.OddEvenFill)
    center = size / 2
    teeth = 8
    outer = size * 0.46
    root = size * 0.34
    hole = size * 0.15
    steps = teeth * 4
    for index in range(steps):
        radius = outer if index % 4 in (0, 1) else root
        angle = -math.pi / 2 + (index / steps) * math.tau
        point_x = center + math.cos(angle) * radius
        point_y = center + math.sin(angle) * radius
        if index == 0:
            path.moveTo(point_x, point_y)
        else:
            path.lineTo(point_x, point_y)
    path.closeSubpath()
    path.addEllipse(center - hole, center - hole, hole * 2, hole * 2)
    painter.drawPath(path)
    painter.end()
    return QIcon(pixmap)


_GITHUB_UPSTREAM_URL = "https://github.com/Dew4a1/BD2AutoIG"
_GITHUB_FORK_URL = "https://github.com/Litfal/BD2AutoIG"
# GitHub invertocat。原路径末尾的圆弧已换成一段三次曲线，避免依赖 SVG 模块。
_GITHUB_MARK = (
    "M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38"
    " 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13"
    "-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66"
    ".07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15"
    "-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0"
    " 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82"
    " 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01"
    " 1.93-.01 2.2 0 .21.15.46.55.38"
    "C13.798 14.493 15.999 11.428 16 8c0-4.42-3.58-8-8-8z"
)


def _github_icon(size: int = 32, color: str = "#eceef2") -> QIcon:
    source = QPainterPath()
    source.setFillRule(Qt.WindingFill)
    tokens = re.findall(r"[MmCcZz]|[-+]?(?:\d*\.\d+|\d+)(?:[eE][-+]?\d+)?", _GITHUB_MARK)
    index = 0
    command = ""
    cx = cy = 0.0
    while index < len(tokens):
        token = tokens[index]
        if token in "MmCcZz":
            command = token
            index += 1
            if command in "Zz":
                source.closeSubpath()
            continue
        if command == "M":
            cx, cy = float(tokens[index]), float(tokens[index + 1])
            source.moveTo(cx, cy)
            index += 2
        elif command == "C":
            numbers = [float(tokens[index + offset]) for offset in range(6)]
            source.cubicTo(*numbers)
            cx, cy = numbers[4], numbers[5]
            index += 6
        elif command == "c":
            numbers = [float(tokens[index + offset]) for offset in range(6)]
            source.cubicTo(cx + numbers[0], cy + numbers[1], cx + numbers[2], cy + numbers[3], cx + numbers[4], cy + numbers[5])
            cx += numbers[4]
            cy += numbers[5]
            index += 6
        else:
            break
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(color))
    painter.scale(size / 16, size / 16)
    painter.drawPath(source)
    painter.end()
    return QIcon(pixmap)


def _language_icon(size: int = 32, color: str = "#eceef2") -> QIcon:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), max(1.4, size * 0.085), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.NoBrush)
    margin = size * 0.14
    diameter = size - margin * 2
    cx = size / 2
    cy = size / 2
    radius = diameter / 2
    painter.drawEllipse(margin, margin, diameter, diameter)
    painter.drawEllipse(cx - radius * 0.45, margin, radius * 0.9, diameter)
    painter.drawLine(margin, cy, size - margin, cy)
    y_off = radius * 0.48
    x_span = math.sqrt(max(0.0, radius * radius - y_off * y_off))
    painter.drawLine(cx - x_span, cy - y_off, cx + x_span, cy - y_off)
    painter.drawLine(cx - x_span, cy + y_off, cx + x_span, cy + y_off)
    painter.end()
    return QIcon(pixmap)


STYLE = """
QMainWindow, QDialog {
    background-color: #16181d;
    color: #eceef2;
}
QMenu {
    background-color: #1e2128;
    color: #eceef2;
    border: 1px solid #2e323c;
    border-radius: 6px;
    padding: 4px;
}
QMenu::item {
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}
QMenu::item:selected {
    background-color: #2a2e38;
}
QWidget {
    color: #eceef2;
    background: transparent;
}
QTabWidget::pane {
    border: 1px solid #2e323c;
    border-radius: 12px;
    border-top-left-radius: 0;
    top: -1px;
    background: #16181d;
}
QTabBar {
    background: transparent;
}
QTabWidget QTabBar::tab {
    background-color: #1e2128;
    color: #b4b8c2;
    padding: 8px 20px;
    margin-right: 4px;
    border: 1px solid #2e323c;
    border-bottom: none;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
}
QTabWidget QTabBar::tab:selected {
    background-color: #16181d;
    color: #2ee6d6;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 2px;
}
QScrollBar::handle:vertical {
    background: #3a3f4a;
    border-radius: 4px;
    min-height: 32px;
}
QScrollBar::handle:vertical:hover { background: #4b5160; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QSplitter::handle:vertical {
    height: 8px;
    background: #3a3f4a;
    margin: 3px 0;
    border-radius: 3px;
}
QSplitter::handle:vertical:hover {
    background: #2ee6d6;
}
QFrame#PlusPicker {
    background: transparent;
    border: none;
}
QFrame#Card, QFrame#Slot, QFrame#SettingsCard {
    background: #1e2128;
    border: 1px solid #2e323c;
    border-radius: 12px;
}
QFrame#SettingsCard {
    font-size: 12px;
}
QFrame#SettingsDivider {
    background: #3d434e;
    border: none;
    min-height: 1px;
    max-height: 1px;
}
QFrame#HintBox {
    background: #191c22;
    border: 1px solid #353a45;
    border-radius: 8px;
}
QScrollArea#HintScroll,
QScrollArea#HintScroll > QWidget {
    background: transparent;
    border: none;
}
QFrame#SettingsCard QLabel#Heading {
    font-size: 17px;
}
QFrame#SettingsCard QLabel#FilterLabel,
QFrame#SettingsCard QCheckBox#SettingsItem {
    font-size: 14px;
}
QFrame#SettingsCard QLabel#Muted,
QFrame#SettingsCard QLabel#Hint,
QFrame#SettingsCard QCheckBox,
QFrame#SettingsCard QLineEdit,
QFrame#SettingsCard QPushButton {
    font-size: 12px;
}
QFrame#CostumeCard {
    background: #1e2128;
    border: 2px solid #5a6270;
    border-radius: 12px;
    padding: 0;
}
QFrame#CostumeCard:hover {
    border: 2px solid #2ee6d6;
}
QLabel#CostumeIcon {
    padding: 0;
    margin: 0;
    background: transparent;
}
QLabel#CostumeCharacter {
    color: #eceef2;
    font-size: 14px;
    font-weight: 700;
}
QLabel#CostumeName {
    color: #eceef2;
    font-size: 14px;
}
QLabel#WantedMask {
    background: rgba(16, 20, 28, 0.46);
    border: 2px solid #2ee6d6;
}
QLabel#WantedBadge {
    background: rgba(16, 20, 28, 0.78);
    color: #eceef2;
    border-radius: 10px;
    font-size: 14px;
}
QLabel#SlotIcon {
    background: #12141a;
    border: 1px solid #2e323c;
    border-radius: 8px;
    color: #eceef2;
    font-size: 12px;
}
QPushButton {
    background: #2ee6d6;
    color: #102022;
    border: none;
    border-radius: 8px;
    padding: 8px 14px;
    min-height: 32px;
    font-weight: 700;
}
QPushButton:hover { background: #5ff0e3; }
QPushButton:disabled { background: #2e323c; color: #eceef2; font-weight: 500; }
QPushButton#Action {
    min-height: 28px;
    padding: 4px 12px;
}
QPushButton#Danger {
    background: #e24b4b;
    color: #fff7f7;
    min-height: 28px;
    padding: 4px 12px;
}
QPushButton#Danger:hover { background: #ff6b6b; }
QPushButton#Secondary {
    background: #353a45;
    color: #eceef2;
    font-weight: 500;
    border: 1px solid #4d5362;
    min-height: 28px;
    padding: 4px 12px;
}
QPushButton#Secondary:hover { background: #404652; }
QPushButton#Chip {
    background: #353a45;
    color: #eceef2;
    border: 1px solid #4d5362;
    border-radius: 14px;
    padding: 4px 12px;
    min-height: 28px;
    font-weight: 500;
}
QPushButton#Chip:hover {
    border: 1px solid #2ee6d6;
    color: #eceef2;
}
QPushButton#Chip:checked {
    background: rgba(46, 230, 214, 0.16);
    border: 1px solid #2ee6d6;
    color: #2ee6d6;
    font-weight: 700;
}
QPushButton#Compact {
    background: #353a45;
    color: #eceef2;
    font-weight: 500;
    border: 1px solid #4d5362;
    border-radius: 8px;
    padding: 2px 8px;
    min-height: 22px;
}
QPushButton#Compact:hover {
    background: #404652;
    color: #eceef2;
}
QPushButton#Compact:checked {
    background: rgba(46, 230, 214, 0.16);
    border: 1px solid #2ee6d6;
    color: #2ee6d6;
}
QLineEdit, QPlainTextEdit {
    background: #16181d;
    color: #eceef2;
    border: 1px solid #5a6270;
    border-radius: 8px;
    padding: 4px 8px;
    selection-background-color: #2ee6d6;
    selection-color: #102022;
}
QLineEdit:focus, QPlainTextEdit:focus {
    border: 1px solid #2ee6d6;
}
QLabel {
    background: transparent;
}
QCheckBox {
    color: #eceef2;
    spacing: 8px;
    background: transparent;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #5a6270;
    border-radius: 4px;
    background: #16181d;
}
QCheckBox::indicator:checked {
    background: #2ee6d6;
    border: 1px solid #2ee6d6;
}
QStatusBar {
    color: #eceef2;
    background: #16181d;
}
QLabel#Hint { color: #eceef2; }
QLabel#Title { font-size: 20px; font-weight: 700; color: #eceef2; }
QLabel#Muted { color: #eceef2; }
QLabel#Heading { font-size: 17px; font-weight: 700; color: #eceef2; }
QLabel#FilterLabel {
    color: #eceef2;
    font-size: 12px;
    min-width: 40px;
}
QCheckBox#ExpectedCheck {
    color: #eceef2;
    font-size: 15px;
    spacing: 8px;
}
QLabel#ExpectedHint {
    color: #eceef2;
    font-size: 18px;
    font-weight: 700;
}
QLabel#ExpectedFormula {
    color: #eceef2;
    font-size: 15px;
}
QLineEdit#ExpectedSpin {
    font-size: 15px;
}
QLabel#StatsCycles {
    color: #eceef2;
    font-size: 16px;
    font-weight: 700;
}
QLabel#StatsHist {
    color: #eceef2;
    font-size: 14px;
}
QTableWidget {
    background: #16181d;
    color: #eceef2;
    border: 1px solid #2e323c;
    border-radius: 8px;
    gridline-color: #2e323c;
    font-size: 14px;
}
QTableWidget::item {
    padding: 4px 8px;
}
QTableCornerButton::section {
    background: #252830;
    color: #eceef2;
    border: none;
    border-right: 1px solid #2e323c;
    border-bottom: 1px solid #2e323c;
    font-size: 14px;
    font-weight: 700;
}
QHeaderView::section {
    background: #252830;
    color: #eceef2;
    border: none;
    border-right: 1px solid #2e323c;
    border-bottom: 1px solid #2e323c;
    padding: 6px 8px;
    font-size: 14px;
    font-weight: 700;
}
QLabel#SummaryChip {
    background: #252830;
    color: #2ee6d6;
    border: 1px solid #2e323c;
    border-radius: 12px;
    padding: 4px 10px;
}
QDialog#ThemedDialog {
    background: transparent;
}
QLabel#DialogTitle {
    font-size: 17px;
    font-weight: 700;
    color: #eceef2;
}
QLabel#DialogBody {
    font-size: 14px;
    color: #eceef2;
}
"""


def apply_dark_theme(app: QApplication) -> None:
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor("#16181d"))
    palette.setColor(QPalette.WindowText, QColor("#eceef2"))
    palette.setColor(QPalette.Base, QColor("#16181d"))
    palette.setColor(QPalette.AlternateBase, QColor("#1e2128"))
    palette.setColor(QPalette.Text, QColor("#eceef2"))
    palette.setColor(QPalette.Button, QColor("#252830"))
    palette.setColor(QPalette.ButtonText, QColor("#eceef2"))
    palette.setColor(QPalette.Highlight, QColor("#2ee6d6"))
    palette.setColor(QPalette.HighlightedText, QColor("#102022"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


class HintScroll(QScrollArea):
    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(hint.width(), 100)

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        return QSize(hint.width(), 72)


class _StopHotkeyFilter(QAbstractNativeEventFilter):
    _HOTKEY_ID = 1

    def __init__(self, on_hotkey) -> None:
        super().__init__()
        self._on_hotkey = on_hotkey

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG" and message is not None:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY and msg.wParam == self._HOTKEY_ID:
                self._on_hotkey()
                return True, 0
        return False, 0


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.cfg = load_config()
        init_language(self.cfg)
        self.setWindowTitle(tr("app.title", version=VERSION))
        self.resize(1080, 720)
        self.setMinimumSize(960, 640)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 14, 16, 8)
        layout.setSpacing(10)

        tabs = QTabWidget()
        self.gacha_page = GachaPage(self.cfg)
        self.collection_page = CollectionPage()
        tabs.addTab(self.gacha_page, tr("tab.gacha"))
        tabs.addTab(self.collection_page, tr("tab.collection"))
        tabs.currentChanged.connect(self._on_tab_changed)

        corner_btn_style = (
            "QPushButton { background: transparent; border: none; border-radius: 6px; padding: 0;"
            " min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; }"
            "QPushButton:hover { background: #2a2e38; }"
            "QPushButton:pressed { background: #353a45; }"
        )
        lang_btn = QPushButton()
        lang_btn.setIcon(_language_icon())
        lang_btn.setIconSize(QSize(16, 16))
        lang_btn.setFixedSize(28, 28)
        lang_btn.setCursor(Qt.PointingHandCursor)
        lang_btn.setToolTip(tr("corner.lang_tip"))
        lang_btn.setStyleSheet(corner_btn_style)
        lang_btn.clicked.connect(self._on_open_language_menu)
        self._lang_btn = lang_btn

        github = QPushButton()
        github.setIcon(_github_icon())
        github.setIconSize(QSize(16, 16))
        github.setFixedSize(28, 28)
        github.setCursor(Qt.PointingHandCursor)
        github.setToolTip(tr("corner.github_tip"))
        github.setStyleSheet(corner_btn_style)
        github.clicked.connect(self._on_open_github)
        self._github_btn = github

        corner = QWidget()
        corner_row = QHBoxLayout(corner)
        corner_row.setContentsMargins(0, 0, 8, 6)
        corner_row.setSpacing(4)
        corner_row.addWidget(lang_btn)
        corner_row.addWidget(github)
        tabs.setCornerWidget(corner, Qt.TopRightCorner)
        layout.addWidget(tabs)
        self._tabs = tabs

        self.setCentralWidget(root)

        self._hotkey_filter = _StopHotkeyFilter(self.gacha_page.on_hotkey_toggle)
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._hotkey_filter)
        self._hotkey_registered = register_stop_hotkey(
            int(self.winId()),
            _StopHotkeyFilter._HOTKEY_ID,
        )
        self.gacha_page.set_hotkey_registered(self._hotkey_registered)
        if not self._hotkey_registered:
            self.gacha_page.log(tr("hotkey.fallback_tip"))

    def _on_open_language_menu(self) -> None:
        menu = QMenu(self)
        current = get_language()
        for code, label in LANGUAGE_OPTIONS:
            action = QAction(label, menu)
            action.setCheckable(True)
            action.setChecked(code == current)
            action.triggered.connect(lambda _checked, target=code: self._on_select_language(target))
            menu.addAction(action)
        pos = self._lang_btn.mapToGlobal(QPoint(0, self._lang_btn.height() + 2))
        menu.exec(pos)

    def _on_select_language(self, code: str) -> None:
        if code == get_language() and self.cfg.get("language") == code:
            return
        set_language(code)
        self.cfg = save_config({"language": code})
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("app.title", version=VERSION))
        self._tabs.setTabText(self._tabs.indexOf(self.gacha_page), tr("tab.gacha"))
        self._tabs.setTabText(self._tabs.indexOf(self.collection_page), tr("tab.collection"))
        self._lang_btn.setToolTip(tr("corner.lang_tip"))
        self._github_btn.setToolTip(tr("corner.github_tip"))
        self.gacha_page.retranslate_ui()
        self.collection_page.retranslate_ui()

    def _on_open_github(self) -> None:
        menu = QMenu(self)
        for key, url in (
            ("corner.github_upstream", _GITHUB_UPSTREAM_URL),
            ("corner.github_fork", _GITHUB_FORK_URL),
        ):
            action = QAction(tr(key), menu)
            action.triggered.connect(lambda _checked, target=url: QDesktopServices.openUrl(QUrl(target)))
            menu.addAction(action)
        pos = self._github_btn.mapToGlobal(QPoint(0, self._github_btn.height() + 2))
        menu.exec(pos)

    def _on_tab_changed(self, index: int) -> None:
        widget = self._tabs.widget(index)
        if widget is self.collection_page:
            self.collection_page.reload()
        elif widget is self.gacha_page:
            self.gacha_page._refresh_eval_inputs()

    def closeEvent(self, event) -> None:
        self.gacha_page.shutdown()
        if self._hotkey_registered:
            unregister_stop_hotkey(int(self.winId()), _StopHotkeyFilter._HOTKEY_ID)
            self._hotkey_registered = False
        app = QApplication.instance()
        if app is not None:
            app.removeNativeEventFilter(self._hotkey_filter)
        flush_stats()
        super().closeEvent(event)


class ScreenshotView(QLabel):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ScreenshotView")
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumHeight(48)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setText(tr("gacha.shot_placeholder"))
        self._source: QPixmap | None = None

    def set_shot(self, pixmap: QPixmap) -> None:
        self._source = pixmap
        self._rescale()

    def clear_shot(self) -> None:
        self._source = None
        self.setPixmap(QPixmap())
        self.setText(tr("gacha.shot_placeholder"))

    def retranslate_ui(self) -> None:
        if self._source is None or self._source.isNull():
            self.setText(tr("gacha.shot_placeholder"))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()

    def _rescale(self) -> None:
        if self._source is None or self._source.isNull():
            return
        self.setText("")
        fitted = self._source.scaled(
            self.size(),
            Qt.KeepAspectRatio,
            Qt.SmoothTransformation,
        )
        self.setPixmap(fitted)


class ResultSlotCard(CostumeCardFrame):
    def __init__(self, placeholder: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._box = QVBoxLayout(self)
        self._box.setContentsMargins(0, 4, 0, 8)
        self._box.setSpacing(4)
        self.character = QLabel()
        self.character.setObjectName("CostumeCharacter")
        self.character.setAlignment(Qt.AlignCenter)
        self.character.setWordWrap(True)
        self.character.setContentsMargins(4, 0, 4, 0)
        self._box.addWidget(self.character)
        self.wrap = QWidget()
        self.icon = FixedIcon(self.wrap)
        self.badge = QLabel(self.wrap)
        self.badge.setObjectName("WantedBadge")
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.hide()
        self._box.addWidget(self.wrap, alignment=Qt.AlignHCenter)
        self.name = QLabel()
        self.name.setObjectName("CostumeName")
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setWordWrap(True)
        self.name.setContentsMargins(4, 0, 4, 0)
        self._box.addWidget(self.name)
        self.apply_metrics(*CARD_SIZE, card_icon_fit(CARD_SIZE[0]))
        self.set_empty(placeholder)

    def apply_metrics(self, width: int, height: int, icon: int) -> None:
        self.setFixedSize(width, height)
        scale = icon / CARD_ICON
        self._box.setContentsMargins(0, max(2, int(4 * scale)), 0, max(3, int(8 * scale)))
        self._box.setSpacing(max(2, int(4 * scale)))
        self.wrap.setFixedSize(icon, icon)
        self.icon.setFixedSize(icon, icon)
        self.icon.setGeometry(0, 0, icon, icon)
        badge = max(14, int(22 * scale))
        inset = max(2, int(4 * scale))
        self.badge.setGeometry(icon - badge - inset, icon - badge - inset, badge, badge)
        font = QFont(self.character.font())
        font.setPixelSize(max(9, int(14 * scale)))
        self.character.setFont(font)
        self.name.setFont(font)

    def set_empty(self, placeholder: str) -> None:
        self.character.setText("")
        self.icon.setPixmap(QPixmap())
        self.icon.setText(placeholder)
        self.icon.setTextColor("#eceef2")
        self.name.setText("")
        self.badge.hide()

    def set_unknown(self) -> None:
        self.character.setText("")
        self.icon.setPixmap(QPixmap())
        self.icon.setText("?")
        self.icon.setTextColor("#ffb020")
        self.name.setText(tr("costume.unidentified"))
        self.badge.hide()

    def set_costume(self, costume: Costume, status: str) -> None:
        self.character.setText(costume.character_label())
        pixmap = costume_pixmap(costume.element, costume.id, costume.plus, size=111)
        if pixmap is None:
            self.icon.setPixmap(QPixmap())
            self.icon.setText(tr("common.no_image"))
            self.icon.setTextColor("#eceef2")
        else:
            self.icon.setText("")
            self.icon.setPixmap(pixmap)
        self.name.setText(costume.costume_label())
        self.badge.setText(WANT_LABELS.get(status, ""))
        self.badge.setVisible(status in WANT_LABELS)


class SlotStrip(QWidget):
    fitted = Signal()
    _COUNT = 10
    _GAP = 6
    _EDGE = 2

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(self._EDGE, 4, self._EDGE, 0)
        layout.setSpacing(self._GAP)
        layout.addStretch(1)
        self._cards: list[ResultSlotCard] = []
        self._last_results: tuple[list[str | None], dict[str, Costume]] | None = None
        for index in range(self._COUNT):
            card = ResultSlotCard(str(index + 1))
            layout.addWidget(card)
            self._cards.append(card)
        layout.addStretch(1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_cards()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._fit_cards()

    def _gaps(self) -> int:
        return self._GAP * (self._COUNT - 1)

    def _fit_cards(self) -> None:
        width = self.contentsRect().width()
        if width <= 0:
            return
        each = min(CARD_SIZE[0], max(1, (width - self._gaps()) // self._COUNT))
        scale = each / CARD_SIZE[0]
        height = max(1, int(CARD_SIZE[1] * scale))
        icon = card_icon_fit(each, max(1, int(CARD_ICON * scale)))
        for card in self._cards:
            card.apply_metrics(each, height, icon)
        self.setFixedHeight(height + 4)
        self.updateGeometry()
        self.fitted.emit()

    def sizeHint(self) -> QSize:
        return QSize(
            CARD_SIZE[0] * self._COUNT + self._gaps() + self._EDGE * 2,
            max(self.minimumHeight(), CARD_SIZE[1] + 4),
        )

    def minimumSizeHint(self) -> QSize:
        return QSize(self._COUNT + self._gaps() + self._EDGE * 2, max(self.minimumHeight(), 64))

    def set_results(
        self,
        costume_ids: list[str | None],
        catalog: dict[str, Costume] | None = None,
    ) -> None:
        catalog = catalog or {}
        self._last_results = (list(costume_ids), catalog)
        progress = load_progress()
        mapping = load_wanted()
        for index, card in enumerate(self._cards):
            costume_id = costume_ids[index] if index < len(costume_ids) else None
            if not costume_id:
                card.set_unknown()
                continue
            costume = catalog.get(costume_id)
            if costume is None:
                card.set_empty(tr("common.no_image"))
                card.name.setText(costume_id.split(":")[-1])
                continue
            costume.plus = progress.get(costume.key)
            card.set_costume(costume, resolve_wanted(costume, mapping))
        self._fit_cards()

    def clear_results(self) -> None:
        self._last_results = None
        for index, card in enumerate(self._cards):
            card.set_empty(str(index + 1))
        self._fit_cards()

    def retranslate_ui(self) -> None:
        if self._last_results is not None:
            self.set_results(*self._last_results)


class GachaPage(QWidget):
    stats_changed = Signal()

    def __init__(self, cfg: dict) -> None:
        super().__init__()
        self.cfg = cfg
        self.running = False
        self._hwnd = 0
        self._hotkey_registered = False
        self._worker: RerollWorker | None = None
        self._pending_resize_seq = 0
        self._idle_hotkey_was_down = False
        self._idle_hotkey_timer = QTimer(self)
        self._idle_hotkey_timer.setInterval(80)
        self._idle_hotkey_timer.timeout.connect(self._poll_idle_hotkey)
        self._catalog = catalog_map()
        self._wanted = load_wanted()
        self._progress = load_progress()
        self.library = SampleLibrary()
        self.preview = ScreenshotView()
        self.stats_page = StatsPage()
        self.stats_changed.connect(self._on_stats_changed)

        self._window_connected = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        layout.addWidget(self._build_controls())
        layout.addWidget(self._build_right(), stretch=1)
        self.log(tr("gacha.log_init"))
        if self.library.removed_on_load:
            self.log(
                tr("gacha.log_dedup", removed=self.library.removed_on_load, count=self.library.count)
            )

    def _build_controls(self) -> QFrame:
        card = QFrame()
        card.setObjectName("SettingsCard")
        card.setFixedWidth(280)
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 10, 16, 16)
        box.setSpacing(10)

        self._settings_heading = QLabel(tr("gacha.settings_heading"))
        self._settings_heading.setObjectName("Heading")
        self._settings_heading.setFixedHeight(28)
        self._settings_heading.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        box.addWidget(self._settings_heading)

        flow_row = QHBoxLayout()
        flow_row.setSpacing(8)
        self._flow_label = self._field_label(tr("gacha.flow_label"))
        flow_row.addWidget(self._flow_label)
        self.flow_btn = QPushButton()
        self.flow_btn.setIcon(_gear_icon())
        self.flow_btn.setIconSize(QSize(14, 14))
        self.flow_btn.setFixedSize(22, 22)
        self.flow_btn.setStyleSheet(
            "QPushButton { background: #353a45; border: 1px solid #4d5362; border-radius: 6px;"
            " padding: 0; min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px; }"
            "QPushButton:hover { background: #404652; }"
            "QPushButton:disabled { background: #2e323c; border-color: #2e323c; }"
        )
        self.flow_btn.setToolTip(tr("gacha.flow_tip"))
        self.flow_btn.setCursor(Qt.PointingHandCursor)
        self.flow_btn.clicked.connect(self._on_open_flow)
        flow_row.addWidget(self.flow_btn)
        flow_row.addStretch()
        box.addLayout(flow_row)
        box.addWidget(self._settings_divider())

        self._stop_heading = self._field_label(tr("gacha.stop_heading"))
        box.addWidget(self._stop_heading)

        cycles_wrap = QWidget()
        cycles_wrap.setFixedHeight(28)
        cycles_row = QHBoxLayout(cycles_wrap)
        cycles_row.setContentsMargins(0, 0, 0, 0)
        cycles_row.setSpacing(8)
        self.stop_cycles_box = QCheckBox(tr("gacha.stop_cycles"))
        self.stop_cycles_box.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.stop_cycles_box.setChecked(bool(self.cfg.get("stop_on_cycles", False)))
        self.stop_cycles_box.toggled.connect(self._on_stop_cycles_toggled)
        self.max_cycles = NumberEdit()
        self.max_cycles.setFixedSize(80, 28)
        self.max_cycles.setRange(MAX_CYCLES_FLOOR, MAX_CYCLES_CEILING)
        self.max_cycles.setValue(clamp_max_cycles(self.cfg.get("max_cycles", 30)))
        self.max_cycles.valueChanged.connect(self._on_max_cycles_changed)
        self.max_cycles.installEventFilter(self)
        cycles_row.addWidget(self.stop_cycles_box, alignment=Qt.AlignVCenter)
        cycles_row.addWidget(self.max_cycles, alignment=Qt.AlignVCenter)
        cycles_row.addStretch()
        box.addWidget(cycles_wrap)

        expected_wrap = QWidget()
        expected_wrap.setFixedHeight(28)
        expected_row = QHBoxLayout(expected_wrap)
        expected_row.setContentsMargins(0, 0, 0, 0)
        expected_row.setSpacing(8)
        self.stop_expected_box = QCheckBox(tr("gacha.stop_expected"))
        self.stop_expected_box.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.stop_expected_box.setChecked(bool(self.cfg.get("stop_on_expected", False)))
        self.stop_expected_box.toggled.connect(self._on_stop_expected_toggled)
        self.wanted_btn = QPushButton(tr("gacha.btn_expected_settings"))
        self.wanted_btn.setObjectName("Compact")
        self.wanted_btn.setFixedHeight(28)
        self.wanted_btn.clicked.connect(self._on_open_wanted)
        expected_row.addWidget(self.stop_expected_box, alignment=Qt.AlignVCenter)
        expected_row.addWidget(self.wanted_btn, alignment=Qt.AlignVCenter)
        expected_row.addStretch()
        box.addWidget(expected_wrap)
        self._sync_stop_widgets()
        box.addWidget(self._settings_divider())

        toggle_row = QHBoxLayout()
        self.sound_box = QCheckBox(tr("gacha.sound_cb"))
        self.sound_box.setObjectName("SettingsItem")
        self.sound_box.setChecked(bool(self.cfg.get("sound_enabled", True)))
        self.sound_box.toggled.connect(lambda on: self._save_cfg({"sound_enabled": on}))
        self.collect_box = QCheckBox(tr("gacha.collect_cb"))
        self.collect_box.setObjectName("SettingsItem")
        self.collect_box.setChecked(bool(self.cfg.get("collect_mode", False)))
        self.collect_box.toggled.connect(lambda on: self._save_cfg({"collect_mode": on}))
        toggle_row.addWidget(self.sound_box)
        toggle_row.addWidget(self.collect_box)
        toggle_row.addStretch()
        box.addLayout(toggle_row)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.start_btn = QPushButton(tr("gacha.btn_start"))
        self.start_btn.setObjectName("Action")
        self.start_btn.setFixedHeight(28)
        self.start_btn.clicked.connect(self._on_start_or_stop)
        self.locate_btn = QPushButton(tr("gacha.btn_locate"))
        self.locate_btn.setObjectName("Secondary")
        self.locate_btn.setFixedHeight(28)
        self.locate_btn.clicked.connect(self._on_locate)
        actions.addWidget(self.start_btn, stretch=3)
        actions.addWidget(self.locate_btn, stretch=2)
        box.addLayout(actions)

        self.window_state = QLabel()
        self.window_state.setObjectName("Muted")
        self.window_state.setTextFormat(Qt.RichText)
        self.window_state.setContentsMargins(0, 8, 0, 0)
        box.addWidget(self.window_state)
        self._set_window_state(False)
        box.addWidget(self._settings_divider())

        self._hint_heading = QLabel(tr("gacha.hint_heading"))
        self._hint_heading.setObjectName("Heading")
        box.addWidget(self._hint_heading)

        hint_box = QFrame()
        hint_box.setObjectName("HintBox")
        hint_box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        hint_inner = QVBoxLayout(hint_box)
        hint_inner.setContentsMargins(10, 8, 6, 8)
        hint_inner.setSpacing(6)

        self._hint_label = QLabel(self._hint_html())
        self._hint_label.setObjectName("Hint")
        self._hint_label.setTextFormat(Qt.RichText)
        self._hint_label.setWordWrap(True)
        self._hint_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._hint_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Minimum)
        scroll = HintScroll()
        scroll.setObjectName("HintScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(self._hint_label)
        hint_inner.addWidget(scroll, stretch=1)
        box.addWidget(hint_box, stretch=1)
        self.sample_label = QLabel(self._sample_summary())
        self.sample_label.setObjectName("Muted")
        box.addWidget(self.sample_label)
        self.open_samples_btn = QPushButton(tr("gacha.btn_open_samples"))
        self.open_samples_btn.setObjectName("Secondary")
        self.open_samples_btn.setFixedHeight(28)
        self.open_samples_btn.clicked.connect(self._on_open_samples)
        box.addWidget(self.open_samples_btn)
        return card

    def _settings_divider(self) -> QFrame:
        line = QFrame()
        line.setObjectName("SettingsDivider")
        line.setFixedHeight(1)
        return line

    def _field_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("FilterLabel")
        return label

    def _build_right(self) -> QWidget:
        right = QWidget()
        col = QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)

        preview_card = QFrame()
        preview_card.setObjectName("Card")
        preview_box = QVBoxLayout(preview_card)
        preview_box.setContentsMargins(16, 10, 16, 16)
        preview_box.setSpacing(8)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        self.preview_title = QLabel(tr("gacha.preview_result"))
        self.preview_title.setObjectName("Heading")
        self.preview_title.setFixedHeight(28)
        self.preview_title.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        header.addWidget(self.preview_title)
        self.reset_stats_btn = QPushButton(tr("gacha.btn_reset_stats"))
        self.reset_stats_btn.setObjectName("Secondary")
        self.reset_stats_btn.setFixedHeight(28)
        self.reset_stats_btn.clicked.connect(self.stats_page.reset)
        self.reset_stats_btn.hide()
        header.addWidget(self.reset_stats_btn)
        header.addStretch()
        self.shot_btn = QPushButton(tr("gacha.btn_shot"))
        self.shot_btn.setObjectName("Chip")
        self.shot_btn.setCheckable(True)
        self.shot_btn.setChecked(True)
        self.shot_btn.setFixedHeight(28)
        self.stats_btn = QPushButton(tr("gacha.btn_stats"))
        self.stats_btn.setObjectName("Chip")
        self.stats_btn.setCheckable(True)
        self.stats_btn.setFixedHeight(28)
        self.shot_btn.clicked.connect(lambda: self._show_right_pane(0))
        self.stats_btn.clicked.connect(lambda: self._show_right_pane(1))
        header.addWidget(self.shot_btn, alignment=Qt.AlignVCenter)
        header.addWidget(self.stats_btn, alignment=Qt.AlignVCenter)
        preview_box.addLayout(header)

        self.right_stack = QStackedWidget()
        shot_page = QWidget()
        shot_box = QVBoxLayout(shot_page)
        shot_box.setContentsMargins(0, 0, 0, 0)
        shot_box.setSpacing(8)
        shot_box.addWidget(self.preview, stretch=1)
        self.slot_strip = SlotStrip()
        self.slot_strip.fitted.connect(self._sync_result_min_height)
        shot_box.addWidget(self.slot_strip, stretch=0)
        self.right_stack.addWidget(shot_page)
        self.right_stack.addWidget(self.stats_page)
        preview_box.addWidget(self.right_stack, stretch=1)
        self.preview_card = preview_card
        self._sync_result_min_height()

        log_card = QFrame()
        log_card.setObjectName("Card")
        log_card.setMinimumHeight(120)
        log_box = QVBoxLayout(log_card)
        log_box.setContentsMargins(16, 16, 16, 16)
        self._log_title = QLabel(tr("gacha.log_heading"))
        self._log_title.setObjectName("Heading")
        log_box.addWidget(self._log_title)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        log_box.addWidget(self.log_box)

        splitter = QSplitter(Qt.Vertical)
        splitter.setObjectName("RightSplitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        splitter.addWidget(preview_card)
        splitter.addWidget(log_card)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([720, 240])
        col.addWidget(splitter)
        return right

    def _sync_result_min_height(self) -> None:
        if not hasattr(self, "preview_card"):
            return
        header = 28
        margins = 10 + 16
        gaps = 8 + 8
        shot_min = 48
        strip = max(self.slot_strip.height(), self.slot_strip.sizeHint().height())
        self.preview_card.setMinimumHeight(margins + header + gaps + shot_min + strip)

    def _hint_html(self) -> str:
        hint_lines = [
            tr("gacha.hint_1", hotkey=self.cfg.get("stop_hotkey", "F8")),
            tr("gacha.hint_2"),
            tr("gacha.hint_3"),
            tr("gacha.hint_4"),
            tr("gacha.hint_5"),
        ]
        return "".join(
            f'<p style="margin:0 0 8px 0; line-height:150%;">{line}</p>'
            for line in hint_lines
        )

    def retranslate_ui(self) -> None:
        self._settings_heading.setText(tr("gacha.settings_heading"))
        self._flow_label.setText(tr("gacha.flow_label"))
        self.flow_btn.setToolTip(tr("gacha.flow_tip"))
        self._stop_heading.setText(tr("gacha.stop_heading"))
        self.stop_cycles_box.setText(tr("gacha.stop_cycles"))
        self.stop_expected_box.setText(tr("gacha.stop_expected"))
        self.wanted_btn.setText(tr("gacha.btn_expected_settings"))
        self.sound_box.setText(tr("gacha.sound_cb"))
        self.collect_box.setText(tr("gacha.collect_cb"))
        self.start_btn.setText(tr("gacha.btn_stop") if self.running else tr("gacha.btn_start"))
        self.locate_btn.setText(tr("gacha.btn_locate"))
        self._set_window_state(self._window_connected)
        self._hint_heading.setText(tr("gacha.hint_heading"))
        self._hint_label.setText(self._hint_html())
        self._refresh_sample_label()
        self.open_samples_btn.setText(tr("gacha.btn_open_samples"))
        index = self.right_stack.currentIndex()
        self.preview_title.setText(tr("gacha.preview_result") if index == 0 else tr("gacha.preview_stats"))
        self.reset_stats_btn.setText(tr("gacha.btn_reset_stats"))
        self.shot_btn.setText(tr("gacha.btn_shot"))
        self.stats_btn.setText(tr("gacha.btn_stats"))
        self._log_title.setText(tr("gacha.log_heading"))
        self.preview.retranslate_ui()
        self.slot_strip.retranslate_ui()
        self.stats_page.retranslate_ui()

    def _show_right_pane(self, index: int) -> None:
        self.right_stack.setCurrentIndex(index)
        self.shot_btn.setChecked(index == 0)
        self.stats_btn.setChecked(index == 1)
        self.preview_title.setText(tr("gacha.preview_result") if index == 0 else tr("gacha.preview_stats"))
        self.reset_stats_btn.setVisible(index == 1)
        if index == 1:
            self.stats_page.refresh()

    def log(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_box.appendPlainText(f"[{stamp}] {message}")

    def _set_window_state(self, connected: bool) -> None:
        self._window_connected = connected
        color = "#3ecf7a" if connected else "#e24b4b"
        label = tr("gacha.window_connected") if connected else tr("gacha.window_disconnected")
        self.window_state.setText(
            f'<span style="color:#eceef2;">{tr("gacha.window_prefix")}</span>'
            f'<span style="color:{color};">●</span>'
            f'<span style="color:#eceef2;"> {label}</span>'
        )

    def _find_game(self):
        keywords = self.cfg.get("window_title_keywords") or ["BrownDust", "棕色尘埃"]
        game = find_game_window(keywords)
        if game is None:
            self._set_window_state(False)
            self.preview.clear_shot()
            self.slot_strip.clear_results()
            self.log(tr("gacha.log_not_found", keywords=" / ".join(keywords)))
            return None
        shot = capture_window(game.hwnd)
        if shot is None or shot.isNull():
            self._set_window_state(False)
            self.preview.clear_shot()
            self.slot_strip.clear_results()
            self.log(tr("gacha.log_capture_fail_win", title=game.title))
            return None
        self._set_window_state(True)
        return game, shot

    def _sample_summary(self) -> str:
        return tr("gacha.samples_summary", total=self.library.count, labeled=self.library.labeled_count)

    def _refresh_sample_label(self) -> None:
        self.sample_label.setText(self._sample_summary())

    def _save_cfg(self, updates: dict) -> None:
        self.cfg = save_config(updates)

    def _refresh_eval_inputs(self) -> None:
        self._wanted = load_wanted()
        self._progress = load_progress()

    def _on_stats_changed(self) -> None:
        if self.right_stack.currentIndex() == 1:
            self.stats_page.refresh()

    def _on_open_flow(self) -> None:
        FlowDialog(self).exec()

    def _on_open_wanted(self) -> None:
        self._ensure_stop_expected()
        WantedDialog(self).exec()
        self.cfg = load_config()
        self._refresh_eval_inputs()

    def eventFilter(self, watched, event: QEvent):
        if event.type() in (QEvent.MouseButtonPress, QEvent.Wheel):
            if watched is self.max_cycles:
                self._ensure_stop_cycles()
        return super().eventFilter(watched, event)

    def _stop_on_cycles(self) -> bool:
        return bool(self.stop_cycles_box.isChecked())

    def _stop_on_expected(self) -> bool:
        return bool(self.stop_expected_box.isChecked())

    def _on_max_cycles_changed(self, value: int) -> None:
        self._ensure_stop_cycles()
        cycles = clamp_max_cycles(value)
        if cycles != value:
            self.max_cycles.blockSignals(True)
            self.max_cycles.setValue(cycles)
            self.max_cycles.blockSignals(False)
        self._save_cfg({"max_cycles": cycles})

    def _ensure_stop_cycles(self) -> None:
        if not self.stop_cycles_box.isChecked():
            self.stop_cycles_box.setChecked(True)

    def _ensure_stop_expected(self) -> None:
        if not self.stop_expected_box.isChecked():
            self.stop_expected_box.setChecked(True)

    def _on_stop_cycles_toggled(self, on: bool) -> None:
        self._save_cfg({"stop_on_cycles": on})
        self._sync_stop_widgets()

    def _on_stop_expected_toggled(self, on: bool) -> None:
        self._save_cfg({"stop_on_expected": on})
        self._sync_stop_widgets()

    def _sync_stop_widgets(self) -> None:
        idle = not self.running
        self.stop_cycles_box.setEnabled(idle)
        self.stop_expected_box.setEnabled(idle)
        self.max_cycles.setEnabled(idle)
        self.wanted_btn.setEnabled(idle)

    def _sound_on(self) -> bool:
        return bool(self.sound_box.isChecked())

    def _collect_on(self) -> bool:
        return bool(self.collect_box.isChecked())

    def _alert(self, title: str, message: str, kind: str = "error") -> None:
        play_sound(kind, self._sound_on())
        show_alert(self, title, message)

    def _show_slots(self, shot: QPixmap) -> tuple[str, list[QPixmap], list[str | None]]:
        rects, source = resolve_slot_rects(shot, self.cfg)
        self.preview.set_shot(annotate_slots(shot, self.cfg, rects))
        crops = crop_slots(shot, self.cfg, rects)
        if source != "detect":
            self.slot_strip.clear_results()
            return source, crops, [None] * len(crops)
        costume_ids, debug = self.library.identify_crops_debug(crops)
        if self.cfg.get("save_last_round"):
            save_last_round(crops, costume_ids, debug, shot)
        self.slot_strip.set_results(costume_ids, self._catalog)
        star, accept, reject = count_wanted(costume_ids, self._catalog, self._wanted, self._progress)
        self.log(format_hits(costume_ids, self._catalog))
        self.log(
            tr(
                "worker.round_hits",
                total=star + accept + reject,
                counts=format_wanted_counts(star, accept, reject),
            )
        )
        return source, crops, costume_ids

    def _on_locate(self) -> None:
        self.cfg = load_config()
        self._refresh_eval_inputs()
        self.library.reload_labels()
        found = self._find_game()
        if found is None:
            return
        game, shot = found
        source, _crops, costume_ids = self._show_slots(shot)
        method = tr("gacha.locate_detect") if source == "detect" else tr("gacha.locate_default")
        unknown = unknown_slots(costume_ids) if source == "detect" else []
        extra = tr("gacha.locate_unknown", slots=self._join_slots(unknown)) if unknown else ""
        self.log(
            tr(
                "gacha.log_locate",
                method=method,
                title=game.title,
                w=shot.width(),
                h=shot.height(),
                extra=extra,
            )
        )

    def _set_busy(self, busy: bool) -> None:
        self.running = busy
        enabled = not busy
        self.locate_btn.setEnabled(enabled)
        self.collect_box.setEnabled(enabled)
        self.flow_btn.setEnabled(enabled)
        self.sound_box.setEnabled(enabled)
        self._sync_stop_widgets()
        if busy:
            self.start_btn.setText(tr("gacha.btn_stop"))
            self.start_btn.setObjectName("Danger")
        else:
            self.start_btn.setText(tr("gacha.btn_start"))
            self.start_btn.setObjectName("Action")
        self.start_btn.style().unpolish(self.start_btn)
        self.start_btn.style().polish(self.start_btn)
        self.start_btn.update()

    def _on_open_samples(self) -> None:
        SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(SAMPLES_DIR.resolve())))

    def _join_slots(self, slots: list[int]) -> str:
        return tr("common.comma").join(str(item) for item in slots)

    def _ensure_labels(self) -> bool:
        self.library.reload_labels()
        self._refresh_sample_label()
        if self.library.labeled_count:
            return True
        self._alert(
            tr("gacha.alert_unrecognized_title"),
            tr("gacha.alert_no_labels_msg"),
        )
        return False

    def set_hotkey_registered(self, registered: bool) -> None:
        self._hotkey_registered = registered
        if registered:
            self._idle_hotkey_timer.stop()
        else:
            self._idle_hotkey_was_down = is_stop_hotkey_down()
            self._idle_hotkey_timer.start()

    def _poll_idle_hotkey(self) -> None:
        if self.running or (self._worker is not None and self._worker.running):
            self._idle_hotkey_was_down = is_stop_hotkey_down()
            return
        down = is_stop_hotkey_down()
        if down and not self._idle_hotkey_was_down:
            self.on_hotkey_toggle()
        self._idle_hotkey_was_down = down

    def on_hotkey_toggle(self) -> None:
        if self._worker is not None and self._worker.running:
            self._worker.request_stop(tr("worker.hotkey_stopped"))
            return
        if self.running or QApplication.activeModalWidget() is not None:
            return
        self._on_start()

    def shutdown(self) -> None:
        self._idle_hotkey_timer.stop()
        if self._worker is not None and self._worker.running:
            self._worker.request_stop(tr("worker.stopped"))
            self._worker.join(timeout=2.0)

    def _on_worker_slots(self, shot: QImage, rects: list, costume_ids: list, source: str) -> None:
        pixmap = QPixmap.fromImage(shot)
        self.preview.set_shot(annotate_slots(pixmap, self.cfg, rects))
        if source == "detect":
            self.slot_strip.set_results(costume_ids, self._catalog)
        else:
            self.slot_strip.clear_results()

    def _on_worker_pull(self, costume_ids: list, elapsed_sec: float | None) -> None:
        record_pull(
            costume_ids,
            self._catalog,
            flush_interval=self._cfg_int("stats_flush_interval"),
            duration_sec=elapsed_sec,
        )
        self.stats_changed.emit()

    def _on_worker_alert(self, title: str, message: str, kind: str) -> None:
        self._alert(title, message, kind)

    def _on_worker_finished(self, _reason: str) -> None:
        self._worker = None
        flush_stats()
        self._set_busy(False)
        self._refresh_sample_label()

    def _on_start_or_stop(self) -> None:
        if self.running or (self._worker is not None and self._worker.running):
            self._on_stop()
            return
        self._on_start()

    def _on_start(self) -> None:
        if self.running or (self._worker is not None and self._worker.running):
            return
        if not self._stop_on_cycles() and not self._stop_on_expected():
            show_alert(self, tr("gacha.alert_cannot_start_title"), tr("gacha.alert_no_stop_cond"))
            return
        self.cfg = load_config()
        if self._stop_on_expected() and not has_expected_rule(self.cfg):
            show_alert(
                self,
                tr("gacha.alert_cannot_start_title"),
                tr("gacha.alert_no_expected_rule"),
            )
            return
        if not self._ensure_labels():
            return
        self._refresh_eval_inputs()
        found = self._find_game()
        if found is None:
            return
        game, shot = found
        self._hwnd = game.hwnd

        if self.cfg.get("resize_window_enabled", True):
            target_w = int(self.cfg.get("resize_window_width", DEFAULT_GAME_WINDOW_WIDTH))
            target_h = calc_16_9_height(target_w)
            if not is_client_size_close(game.hwnd, target_w, target_h):
                self._set_busy(True)
                self._pending_resize_seq += 1
                seq = self._pending_resize_seq
                resize_client_window(game.hwnd, target_w, target_h)
                self.log(
                    tr("gacha.log_resizing", w=target_w, h=target_h, ms=WINDOW_RESIZE_SETTLE_MS)
                )
                QTimer.singleShot(
                    WINDOW_RESIZE_SETTLE_MS,
                    lambda s=seq, h=game.hwnd, tw=target_w, th=target_h: self._finish_resize_and_start(
                        s, h, tw, th
                    ),
                )
                return

        self._begin_worker(game.hwnd, shot)

    def _finish_resize_and_start(
        self, seq: int, hwnd: int, target_w: int, target_h: int
    ) -> None:
        if seq != self._pending_resize_seq or not self.running:
            return
        if not is_client_size_close(hwnd, target_w, target_h):
            actual_w, actual_h = client_size(hwnd)
            self._set_busy(False)
            msg = tr(
                "gacha.log_resize_fail_detail",
                aw=actual_w,
                ah=actual_h,
                tw=target_w,
                th=target_h,
            )
            self.log(msg)
            show_alert(self, tr("gacha.alert_cannot_start_title"), msg)
            return
        shot = capture_window(hwnd)
        if shot is None or shot.isNull():
            self._set_busy(False)
            self.log(tr("gacha.log_capture_after_resize_fail"))
            return
        self._begin_worker(hwnd, shot)

    def _begin_worker(self, hwnd: int, shot: QPixmap) -> None:
        max_cycles = clamp_max_cycles(self.max_cycles.value()) if self._stop_on_cycles() else 0
        self._set_busy(True)
        mode = tr("gacha.mode_collect_on") if self._collect_on() else tr("gacha.mode_collect_off")
        stops = []
        if self._stop_on_cycles():
            stops.append(tr("gacha.stop_cycles_desc", n=max_cycles))
        if self._stop_on_expected():
            stops.append(tr("gacha.stop_expected_desc"))
        self.log(tr("gacha.log_begin", mode=mode, stops=tr("gacha.stop_or").join(stops)))

        worker = RerollWorker(
            hwnd=hwnd,
            initial_shot=shot.toImage(),
            cfg=self.cfg,
            catalog=self._catalog,
            wanted=self._wanted,
            progress=self._progress,
            library=self.library,
            collect_on=self._collect_on(),
            stop_on_cycles=self._stop_on_cycles(),
            stop_on_expected=self._stop_on_expected(),
            max_cycles=max_cycles,
            use_hotkey_fallback=not self._hotkey_registered,
            parent=self,
        )
        worker.logged.connect(self.log)
        worker.slots_updated.connect(self._on_worker_slots)
        worker.pull_recorded.connect(self._on_worker_pull)
        worker.sample_count_changed.connect(self._refresh_sample_label)
        worker.alert_requested.connect(self._on_worker_alert)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        worker.start()

    def _on_stop(self) -> None:
        self._pending_resize_seq += 1
        if self._worker is not None and self._worker.running:
            self._worker.request_stop(tr("worker.stopped"))
            return
        if self.running:
            self.log(tr("worker.stopped"))
        self._set_busy(False)

    def _cfg_int(self, key: str) -> int:
        return int(self.cfg[key])

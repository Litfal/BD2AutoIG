"""BD2DBExporter 匯入結果明細視窗：顯示突破變動並可直接設定想要等級。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .collection import Bd2dbImportChange, Bd2dbImportResult, Costume
from .icon_image import costume_pixmap
from .wanted import (
    WANT_ACCEPT,
    WANT_REJECT,
    WANT_STAR,
    load_wanted,
    resolve_wanted,
    set_wanted,
)

_WANT_OPTIONS = (
    (WANT_STAR, "⭐", "非常想要"),
    (WANT_ACCEPT, "⭕", "想要"),
    (WANT_REJECT, "❌", "不要"),
)


class Bd2dbImportDialog(QDialog):
    """顯示 BD2DB 匯入摘要與每件服裝的突破變動，並允許即時設定想要等級。"""

    def __init__(self, result: Bd2dbImportResult, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("BD2DB 导入结果")
        self.setMinimumWidth(580)
        self.resize(680, 620)
        self._wanted = load_wanted()

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        root.addWidget(self._build_summary_card(result))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)

        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 4, 0)
        body_layout.setSpacing(8)

        if result.changes:
            for change in result.changes:
                body_layout.addWidget(self._build_change_row(change))
        else:
            empty = QLabel("本次导入没有持有或突破数变动的服装。")
            empty.setObjectName("Hint")
            empty.setAlignment(Qt.AlignCenter)
            empty.setContentsMargins(12, 24, 12, 24)
            body_layout.addWidget(empty)

        if result.not_in_catalog:
            body_layout.addWidget(
                self._build_text_section(
                    f"图鉴尚未收录（已跳过 {len(result.not_in_catalog)} 件）",
                    "\n".join(result.not_in_catalog),
                )
            )
        if result.unmapped_ids:
            body_layout.addWidget(
                self._build_text_section(
                    f"未知服装 ID（需要更新对照表，共 {len(result.unmapped_ids)} 个）",
                    ", ".join(result.unmapped_ids),
                )
            )

        body_layout.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        footer = QHBoxLayout()
        footer.addStretch()
        close_btn = QPushButton("关闭")
        close_btn.setObjectName("Action")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setMinimumWidth(88)
        close_btn.setDefault(True)
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _build_summary_card(self, result: Bd2dbImportResult) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(14, 12, 14, 12)
        box.setSpacing(4)

        upgrade_count = max(0, result.updated - result.newly_owned)
        headline = QLabel(f"文件内共 {result.total_in_file} 件服装，成功匹配 {result.matched} 件。")
        headline.setObjectName("DialogTitle")
        box.addWidget(headline)

        counts = QLabel(
            f"新增持有：{result.newly_owned} 件｜突破变更：{upgrade_count} 件｜未变化：{result.unchanged} 件"
        )
        counts.setObjectName("Muted")
        box.addWidget(counts)

        legend = QLabel("⭐：非常想要    ⭕：想要    ❌：不要（仅 5 星常驻可设置，点击立即保存）")
        legend.setObjectName("Muted")
        box.addWidget(legend)
        return card

    def _build_change_row(self, change: Bd2dbImportChange) -> QFrame:
        costume = change.costume
        row = QFrame()
        row.setObjectName("Card")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)

        thumb = QLabel()
        thumb.setFixedSize(48, 48)
        thumb.setAlignment(Qt.AlignCenter)
        pixmap = costume_pixmap(costume.element, costume.id, change.new_plus, size=48)
        if pixmap is None:
            thumb.setText("无图")
            thumb.setObjectName("Muted")
        else:
            thumb.setPixmap(pixmap)
        layout.addWidget(thumb)

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(2)

        suffix = "（已满破）" if change.new_plus == 5 else ""
        title = QLabel(f"{costume.display_name()}{suffix}")
        info.addWidget(title)

        delta_text = f"{change.prev_label()} → +{change.new_plus}"
        if change.prev_plus is None:
            delta_text = f"新增：{delta_text}"
        delta = QLabel(delta_text)
        delta.setObjectName("Muted")
        info.addWidget(delta)

        layout.addLayout(info, stretch=1)

        if costume.stars >= 5 and costume.in_unlimited_pool:
            current = resolve_wanted(costume, self._wanted)
            group = QButtonGroup(row)
            group.setExclusive(True)
            for status, symbol, tip in _WANT_OPTIONS:
                btn = QPushButton(symbol)
                btn.setObjectName("Chip")
                btn.setCheckable(True)
                btn.setAutoExclusive(False)
                btn.setToolTip(tip)
                btn.setFixedWidth(38)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setChecked(status == current)
                btn.clicked.connect(
                    lambda _checked, item=costume, target=status: self._on_wanted_clicked(item, target)
                )
                group.addButton(btn)
                layout.addWidget(btn)
        else:
            tag_text = costume.source_label() if not costume.in_unlimited_pool else costume.stars_label()
            tag = QLabel(tag_text)
            tag.setObjectName("Muted")
            layout.addWidget(tag)

        return row

    def _build_text_section(self, title: str, content: str) -> QFrame:
        card = QFrame()
        card.setObjectName("Card")
        box = QVBoxLayout(card)
        box.setContentsMargins(12, 10, 12, 10)
        box.setSpacing(6)

        heading = QLabel(title)
        box.addWidget(heading)

        body = QLabel(content)
        body.setObjectName("Muted")
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(body)
        return card

    def _on_wanted_clicked(self, costume: Costume, status: str) -> None:
        self._wanted = set_wanted(self._wanted, costume, status)

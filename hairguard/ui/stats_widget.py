"""Today's stats cards and 14-day pull trend bar chart."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..event_logger import EventLogger
from ..i18n import tr


class _StatCard(QFrame):
    def __init__(
        self,
        title: str,
        tint_hex: str,
        unit: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._unit = unit
        self.setObjectName("StatCard")
        self.setStyleSheet(
            """
            QFrame#StatCard {
                background-color: #26262A;
                border: 1px solid #38383E;
                border-radius: 10px;
            }
            """
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(6)
        self._dot = QLabel("●")
        self._dot.setStyleSheet(f"color: {tint_hex}; font-size: 11px;")
        title_label = QLabel(title)
        title_label.setStyleSheet("color: #A1A1AA; font-size: 12px;")
        header.addWidget(self._dot)
        header.addWidget(title_label)
        header.addStretch()
        layout.addLayout(header)

        value_row = QHBoxLayout()
        value_row.setSpacing(4)
        value_row.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBaseline)
        self._value_label = QLabel("0")
        self._value_label.setStyleSheet("color: #F5F5F7; font-size: 26px; font-weight: 600;")
        value_row.addWidget(self._value_label)
        if unit:
            unit_label = QLabel(unit)
            unit_label.setStyleSheet("color: #A1A1AA; font-size: 13px;")
            value_row.addWidget(unit_label)
        value_row.addStretch()
        layout.addLayout(value_row)

    def set_value(self, value_text: str, tint_hex: str | None = None) -> None:
        self._value_label.setText(value_text)
        if tint_hex:
            self._dot.setStyleSheet(f"color: {tint_hex}; font-size: 11px;")


class _TrendChartCanvas(QWidget):
    """Lightweight QPainter 14-day bar chart (no matplotlib dependency)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._daily: list[tuple[date, int]] = []
        self.setMinimumHeight(240)

    def set_data(self, daily: list[tuple[date, int]]) -> None:
        self._daily = daily
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = self.rect()
        left_pad = 34
        right_pad = 12
        top_pad = 16
        bottom_pad = 28
        plot = QRectF(
            left_pad,
            top_pad,
            max(10.0, rect.width() - left_pad - right_pad),
            max(10.0, rect.height() - top_pad - bottom_pad),
        )

        total = sum(count for _, count in self._daily)
        max_val = max((count for _, count in self._daily), default=0)
        y_max = max(4, ((max_val + 3) // 4) * 4)

        # Horizontal dashed grid lines + Y labels
        grid_pen = QPen(QColor(255, 255, 255, 28), 1.0, Qt.PenStyle.DashLine)
        text_color = QColor("#8E8E93")
        label_font = QFont()
        label_font.setPointSize(9)
        painter.setFont(label_font)

        steps = 4
        for i in range(steps + 1):
            frac = i / steps
            y = plot.bottom() - frac * plot.height()
            painter.setPen(grid_pen)
            painter.drawLine(int(plot.left()), int(y), int(plot.right()), int(y))

            val = int(round(frac * y_max))
            painter.setPen(text_color)
            painter.drawText(
                QRectF(0, y - 8, left_pad - 6, 16),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                str(val),
            )

        if self._daily:
            n = len(self._daily)
            slot_w = plot.width() / n
            bar_w = max(6.0, slot_w * 0.56)

            for idx, (day, count) in enumerate(self._daily):
                cx = plot.left() + (idx + 0.5) * slot_w
                if count > 0:
                    bar_h = max(4.0, (count / y_max) * plot.height())
                    bar_rect = QRectF(cx - bar_w / 2.0, plot.bottom() - bar_h, bar_w, bar_h)
                    grad = QLinearGradient(bar_rect.topLeft(), bar_rect.bottomLeft())
                    grad.setColorAt(0.0, QColor("#FF453A"))
                    grad.setColorAt(1.0, QColor("#C92A2A"))
                    path = QPainterPath()
                    path.addRoundedRect(bar_rect, 4.0, 4.0)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(grad)
                    painter.drawPath(path)

                if idx % 2 == 0 or idx == n - 1:
                    painter.setPen(text_color)
                    label = f"{day.month}/{day.day}"
                    painter.drawText(
                        QRectF(cx - 22, plot.bottom() + 6, 44, 18),
                        Qt.AlignmentFlag.AlignCenter,
                        label,
                    )

        if total == 0:
            badge_w, badge_h = min(320.0, max(240.0, plot.width() - 24.0)), 62.0
            badge = QRectF(
                plot.center().x() - badge_w / 2.0,
                plot.center().y() - badge_h / 2.0,
                badge_w,
                badge_h,
            )
            painter.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
            painter.setBrush(QColor(44, 44, 48, 220))
            painter.drawRoundedRect(badge, 8.0, 8.0)

            painter.setPen(QColor("#30D158"))
            check_font = QFont()
            check_font.setPointSize(13)
            check_font.setBold(True)
            painter.setFont(check_font)
            painter.drawText(
                QRectF(badge.left(), badge.top() + 8, badge.width(), 20),
                Qt.AlignmentFlag.AlignCenter,
                "✓",
            )

            painter.setPen(QColor("#A1A1AA"))
            msg_font = QFont()
            msg_font.setPointSize(10)
            painter.setFont(msg_font)
            painter.drawText(
                QRectF(badge.left() + 8, badge.top() + 28, badge.width() - 16, 26),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                tr("stats.emptyTrend"),
            )

        painter.end()


class StatsWidget(QWidget):
    """Displays today's pull count/duration and 14-day trend, live-updated from EventLogger."""

    _events_updated_signal = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._store = EventLogger.shared()
        self._events_updated_signal.connect(self.refresh)
        self._store.add_listener(self._on_store_changed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background-color: #1C1C1E; }")
        outer.addWidget(scroll)

        container = QWidget()
        container.setStyleSheet("background-color: #1C1C1E;")
        scroll.setWidget(container)

        layout = QVBoxLayout(container)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(18)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)
        count_unit = tr("stats.countUnit") or None
        self._today_count_card = _StatCard(tr("stats.todayPulls"), "#30D158", unit=count_unit)
        self._today_duration_card = _StatCard(tr("stats.todayDuration"), "#FF9F0A")
        self._fourteen_day_card = _StatCard(tr("stats.fourteenDayTotal"), "#0A84FF", unit=count_unit)
        cards_row.addWidget(self._today_count_card, 1)
        cards_row.addWidget(self._today_duration_card, 1)
        cards_row.addWidget(self._fourteen_day_card, 1)
        layout.addLayout(cards_row)

        trend_card = QFrame()
        trend_card.setObjectName("TrendCard")
        trend_card.setStyleSheet(
            """
            QFrame#TrendCard {
                background-color: #26262A;
                border: 1px solid #38383E;
                border-radius: 10px;
            }
            """
        )
        trend_layout = QVBoxLayout(trend_card)
        trend_layout.setContentsMargins(16, 16, 16, 16)
        trend_layout.setSpacing(14)

        trend_header = QHBoxLayout()
        title = QLabel(tr("stats.trendTitle"))
        title.setStyleSheet("color: #F5F5F7; font-size: 14px; font-weight: 600;")
        subtitle = QLabel(tr("stats.trendSubtitle"))
        subtitle.setStyleSheet("color: #8E8E93; font-size: 11px;")
        trend_header.addWidget(title)
        trend_header.addStretch()
        trend_header.addWidget(subtitle)
        trend_layout.addLayout(trend_header)

        self._chart = _TrendChartCanvas()
        trend_layout.addWidget(self._chart)
        layout.addWidget(trend_card)
        layout.addStretch()

        self.refresh()

    def _on_store_changed(self) -> None:
        # Marshal to Qt main thread safely via queued signal.
        self._events_updated_signal.emit()

    def refresh(self) -> None:
        events = [e for e in self._store.events if e.type == "pull"]
        today = datetime.now().astimezone().date()

        todays_pulls = [e for e in events if e.timestamp.astimezone().date() == today]
        today_count = len(todays_pulls)
        today_secs = sum(e.duration_sec for e in todays_pulls)

        if today_secs < 60.0:
            duration_text = tr("stats.durationSeconds", value=int(round(today_secs)))
        else:
            duration_text = tr("stats.durationMinutes", value=today_secs / 60.0)

        buckets: dict[date, int] = {today - timedelta(days=offset): 0 for offset in range(13, -1, -1)}
        for event in events:
            d = event.timestamp.astimezone().date()
            if d in buckets:
                buckets[d] += 1

        daily = [(d, buckets[d]) for d in sorted(buckets)]
        fourteen_total = sum(count for _, count in daily)

        self._today_count_card.set_value(
            str(today_count),
            tint_hex="#FF453A" if today_count > 0 else "#30D158",
        )
        self._today_duration_card.set_value(duration_text)
        self._fourteen_day_card.set_value(str(fourteen_total))
        self._chart.set_data(daily)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self._store.remove_listener(self._on_store_changed)
        super().closeEvent(event)

"""주간·일간 보기. 위에서부터 날짜 머리글, 종일·여러 날 막대, Daily To-Do, 24시간 시간표 순서로 놓는다.

주간은 일요일부터 7칸, 일간은 같은 화면을 1칸으로 쓴다. 저장은 하지 않고 신호만 내보낸다.
"""

import json
from datetime import date, datetime, time, timedelta

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from flowcalendar.domain.models import Occurrence, Todo
from flowcalendar.ui import tokens
from flowcalendar.ui.calendar_view import (
    CHIP_H,
    CHIP_STEP,
    OCCURRENCE_MIME,
    WEEKDAYS,
    CalendarGrid,
    DayCell,
    OccurrenceButton,
    _chip_style,
)
from flowcalendar.ui.todo_row import TodoRow

AXIS_W = 52          # 왼쪽 시각 눈금의 너비
HEAD_H = 34          # 날짜 머리글
HOUR_H = 48          # 시간표에서 1시간의 높이
FIRST_HOUR = 9       # 처음 보여 줄 시각
CLICK_STEP = 30      # 빈 시간을 눌렀을 때의 분 단위
DRAG_STEP = 15       # 끌어서 옮길 때의 분 단위
MIN_BLOCK = 30       # 아주 짧은 일정도 이만큼의 높이는 준다 (분)
MAX_BAR_ROWS = 4
DAY_MINUTES = 24 * 60


def week_start(day: date) -> date:
    """그 날이 속한 주의 일요일."""
    return day - timedelta(days=(day.weekday() + 1) % 7)


def block_minutes(occ: Occurrence) -> tuple[int, int]:
    """시간표에 그릴 (시작 분, 끝 분). 종료가 없으면 1시간, 너무 짧으면 MIN_BLOCK 으로 늘린다."""
    start = occ.start_at.hour * 60 + occ.start_at.minute
    length = 60 if occ.end_at is None else int((occ.end_at - occ.start_at).total_seconds() // 60)
    end = min(start + max(length, MIN_BLOCK), DAY_MINUTES)
    return min(start, end - MIN_BLOCK), end


def layout_lanes(occurrences: list[Occurrence]) -> list[tuple[Occurrence, int, int]]:
    """겹치는 일정을 옆으로 나눈다. [(일정, 몇 번째 줄, 그 겹침 묶음의 줄 수)]."""
    result: list[tuple[Occurrence, int, int]] = []
    cluster: list[tuple[Occurrence, int]] = []
    lane_ends: list[int] = []
    cluster_end = 0

    def close() -> None:
        result.extend((occ, lane, len(lane_ends)) for occ, lane in cluster)
        cluster.clear()
        lane_ends.clear()

    for occ in sorted(occurrences, key=lambda o: (block_minutes(o)[0], -block_minutes(o)[1], o.title)):
        start, end = block_minutes(occ)
        if cluster and start >= cluster_end:
            close()
        lane = next((i for i, busy_until in enumerate(lane_ends) if busy_until <= start), len(lane_ends))
        if lane == len(lane_ends):
            lane_ends.append(end)
        else:
            lane_ends[lane] = end
        cluster.append((occ, lane))
        cluster_end = end if len(cluster) == 1 else max(cluster_end, end)
    close()
    return result


def _discard(widgets: list) -> None:
    for widget in widgets:
        widget.hide()
        widget.deleteLater()
    widgets.clear()


class EventBlock(OccurrenceButton):
    """시간표의 일정 한 칸. 제목과 시간을 위쪽부터 보여 준다."""

    def __init__(self, occ: Occurrence, day_at, parent: QWidget):
        super().__init__(occ, day_at, parent)
        self.setStyleSheet(_chip_style(occ.color))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(DayCell._tooltip(occ))
        self.label = QLabel(self)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.label.setStyleSheet("background: transparent; font-size: 12px;")

    def time_text(self) -> str:
        occ = self.occ
        span = f"{occ.start_at:%H:%M}"
        if occ.end_at:
            span += f"–{occ.end_at:%H:%M}"
        return span

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.label.setGeometry(7, 2, max(self.width() - 10, 0), max(self.height() - 3, 0))
        metrics = self.label.fontMetrics()
        when = self.time_text()
        if metrics.horizontalAdvance(when) > self.label.width():  # 좁으면 시작 시각만
            when = f"{self.occ.start_at:%H:%M}"
        lines = [self.occ.title] + ([when] if self.height() >= 36 else [])
        self.label.setText("\n".join(
            metrics.elidedText(line, Qt.TextElideMode.ElideRight, self.label.width()) for line in lines
        ))


class _NowLine(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFixedHeight(8)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(tokens.ACCENT), 2))
        p.drawLine(4, 4, self.width(), 4)
        p.setBrush(QColor(tokens.ACCENT))
        p.drawEllipse(QRectF(1, 1, 6, 6))


class _Canvas(QWidget):
    """24시간 눈금과 일정 칸."""

    time_clicked = Signal(int, int)  # (몇 번째 칸, 자정부터 분)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(HOUR_H * 24 + 8)
        self.columns = 7
        self.blocks: list[tuple[EventBlock, int, int, int]] = []  # (위젯, 칸, 줄, 줄 수)
        self.today_col: int | None = None
        self.now_line = _NowLine(self)
        self.now_line.hide()

    def column_width(self) -> float:
        return (self.width() - AXIS_W) / self.columns

    def column_at(self, x: int) -> int | None:
        if x < AXIS_W or x >= self.width():
            return None
        return min(int((x - AXIS_W) // self.column_width()), self.columns - 1)

    def place(self) -> None:
        width = self.column_width()
        for block, col, lane, lanes in self.blocks:
            start, end = block_minutes(block.occ)
            lane_width = (width - 6) / lanes
            block.setGeometry(
                round(AXIS_W + col * width + 3 + lane * lane_width), 4 + round(start * HOUR_H / 60) + 1,
                max(round(lane_width) - 2, 4), max(round((end - start) * HOUR_H / 60) - 2, 4),
            )
        self.place_now()

    def place_now(self) -> None:
        if self.today_col is None:
            self.now_line.hide()
            return
        now = datetime.now()
        y = 4 + round((now.hour * 60 + now.minute) * HOUR_H / 60)
        width = self.column_width()
        self.now_line.setGeometry(round(AXIS_W + self.today_col * width) - 4, y - 4, round(width) + 4, 8)
        self.now_line.show()
        self.now_line.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place()

    def paintEvent(self, event):
        p = QPainter(self)
        line = QColor(tokens.ACCENT)
        line.setAlpha(40)
        font = p.font()
        font.setPixelSize(11)
        p.setFont(font)
        for hour in range(25):
            y = 4 + hour * HOUR_H
            p.setPen(line)
            p.drawLine(AXIS_W, y, self.width(), y)
            if 0 < hour < 24:
                p.setPen(QColor(tokens.TEXT_SOFT))
                p.drawText(QRectF(0, y - 8, AXIS_W - 8, 16),
                           int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), f"{hour:02d}:00")
        p.setPen(line)
        for col in range(self.columns + 1):
            x = round(AXIS_W + col * self.column_width())
            p.drawLine(min(x, self.width() - 1), 4, min(x, self.width() - 1), self.height() - 4)

    def mouseReleaseEvent(self, event):
        pos = event.position().toPoint()
        col = self.column_at(pos.x())
        if event.button() == Qt.MouseButton.LeftButton and col is not None and self.rect().contains(pos):
            minutes = int((pos.y() - 4) * 60 / HOUR_H) // CLICK_STEP * CLICK_STEP
            self.time_clicked.emit(col, min(max(minutes, 0), DAY_MINUTES - CLICK_STEP))
        super().mouseReleaseEvent(event)


class TimelineView(QWidget):
    add_clicked = Signal(object)                 # 날짜의 "+" (일정/할 일 고르기)
    slot_clicked = Signal(object)                # 빈 시간 (datetime)
    occurrence_clicked = Signal(object)
    overflow_clicked = Signal(object)
    todo_action = Signal(str, object, object)
    occurrence_dropped = Signal(int, object, int, bool, int)  # (id, 회차 날짜, 옮긴 날 수, 복사, 옮긴 분)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.days: list[date] = []
        self._today: date | None = None
        self._head: list[QWidget] = []     # 머리글, 막대, 할 일 줄, '+N개'
        self._placers: list = []           # 위 위젯의 위치를 다시 잡는 함수
        self._occurrences: dict[tuple, Occurrence] = {}
        self.bars: list[OccurrenceButton] = []
        self.todo_rows: list[TodoRow] = []
        self.more_buttons: list[QPushButton] = []

        self.top = QWidget()
        self.canvas = _Canvas()
        self.canvas.time_clicked.connect(self._on_time_clicked)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)  # 머리글 칸 폭이 흔들리지 않게
        self.scroll.setWidget(self.canvas)
        self.line = QFrame()
        self.line.setObjectName("menuSeparator")
        self.line.setFixedHeight(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.top)
        layout.addWidget(self.line)
        layout.addWidget(self.scroll, 1)

        self._clock = QTimer(self)
        self._clock.setInterval(60_000)
        self._clock.timeout.connect(self.canvas.place_now)
        self._clock.start()

    # ---- 그리기 ------------------------------------------------------------------------------

    def set_days(self, days: list[date], occurrences: list[Occurrence], today: date, todos: list[Todo] = ()):
        self.days, self._today = list(days), today
        _discard(self._head)
        _discard([block for block, *_ in self.canvas.blocks])
        self.canvas.blocks = []
        self._placers = []
        self.bars, self.todo_rows, self.more_buttons = [], [], []
        self._occurrences = {(o.schedule.id, o.date): o for o in occurrences}

        banners = [o for o in occurrences if o.all_day or o.is_multiday]
        hidden = [0] * len(days)
        for col, day in enumerate(days):
            self._add_header(col, day)

        top = HEAD_H
        rows = 0
        for seg in CalendarGrid.plan_week(0, self.days, banners):
            if seg.slot >= MAX_BAR_ROWS:
                for col in range(seg.col_start, seg.col_end + 1):
                    hidden[col] += 1
                continue
            rows = max(rows, seg.slot + 1)
            self._add_bar(seg, top + seg.slot * CHIP_STEP)
        label_y = top
        top += max(rows, 1) * CHIP_STEP + 4
        self._add_axis_label("종일", label_y)

        todo_limit = 3 if len(days) > 1 else 6
        todo_rows = 0
        self._add_axis_label("할 일", top)
        for col, day in enumerate(days):
            items = [t for t in todos if t.day == day]
            shown = items if len(items) <= todo_limit else items[:todo_limit - 1]
            hidden[col] += len(items) - len(shown)
            for k, todo in enumerate(shown):
                self._add_todo(col, todo, top + k * CHIP_STEP)
            todo_rows = max(todo_rows, len(shown))
        top += max(todo_rows, 1) * CHIP_STEP

        if any(hidden):
            for col, count in enumerate(hidden):
                if count:
                    self._add_more(col, count, top)
            top += CHIP_STEP
        self.top.setFixedHeight(top + 4)

        self.canvas.columns = len(days)
        self.canvas.today_col = days.index(today) if today in days else None
        for col, day in enumerate(days):
            timed = [o for o in occurrences if not (o.all_day or o.is_multiday) and o.date == day]
            for occ, lane, lanes in layout_lanes(timed):
                block = EventBlock(occ, lambda pos, d=day: d, self.canvas)
                block.clicked.connect(lambda _=False, o=occ: self.occurrence_clicked.emit(o))
                block.show()
                self.canvas.blocks.append((block, col, lane, lanes))
        self.canvas.place()
        self.canvas.update()
        self._place_head()

    def _column(self, col: int) -> tuple[int, int]:
        """머리글 영역에서 col 번째 칸의 (왼쪽, 너비). 시간표와 같은 폭을 쓴다."""
        width = self.canvas.column_width()
        left = round(AXIS_W + col * width)
        return left, round(AXIS_W + (col + 1) * width) - left

    def _add(self, widget: QWidget, placer) -> QWidget:
        self._head.append(widget)
        self._placers.append(placer)
        widget.show()
        return widget

    def _add_header(self, col: int, day: date) -> None:
        weekday = (day.weekday() + 1) % 7
        label = QLabel(f"{WEEKDAYS[weekday]} {day.day}", self.top)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if day == self._today:
            style = f"color: {tokens.ON_ACCENT}; background: {tokens.ACCENT}; border-radius: 12px;"
        else:
            color = {0: tokens.SUNDAY, 6: tokens.SATURDAY}.get(weekday, tokens.TEXT)
            style = f"color: {color}; background: transparent;"
        label.setStyleSheet(style + " font-weight: 600;")
        plus = QPushButton("+", self.top)
        plus.setObjectName("cellPlus")
        plus.setFixedSize(22, 22)
        plus.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        plus.setCursor(Qt.CursorShape.PointingHandCursor)
        plus.setToolTip("일정 / 할 일 추가")
        plus.clicked.connect(lambda _=False, d=day: self.add_clicked.emit(d))

        def place_label():
            left, width = self._column(col)
            w = min(width - 30, 70)
            label.setGeometry(left + (width - w) // 2, 5, w, 24)

        def place_plus():
            left, width = self._column(col)
            plus.move(left + width - 25, 6)

        self._add(label, place_label)
        self._add(plus, place_plus)

    def _add_axis_label(self, text: str, y: int) -> None:
        label = QLabel(text, self.top)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setStyleSheet(f"color: {tokens.TEXT_SOFT}; background: transparent; font-size: 11px;")
        self._add(label, lambda: label.setGeometry(0, y, AXIS_W - 8, CHIP_H))

    def _add_bar(self, seg, y: int) -> None:
        occ = seg.occ
        bar = OccurrenceButton(occ, lambda pos: self._day_at_bar(bar, pos), self.top)
        bar.setStyleSheet(_chip_style(occ.color, not seg.continues_left, not seg.continues_right))
        bar.setCursor(Qt.CursorShape.PointingHandCursor)
        bar.setToolTip(DayCell._tooltip(occ))
        bar.clicked.connect(lambda _=False, o=occ: self.occurrence_clicked.emit(o))
        title = occ.title
        if len(self.days) == 1 and occ.is_multiday:
            nth = (self.days[0] - occ.first_day).days + 1
            title += f" ({nth}/{(occ.last_day - occ.first_day).days + 1}일째)"
        self.bars.append(bar)

        def place():
            first_left, _ = self._column(seg.col_start)
            last_left, last_width = self._column(seg.col_end)
            left = first_left + (0 if seg.continues_left else 4)
            right = last_left + last_width - (0 if seg.continues_right else 4)
            bar.setGeometry(left, y, max(right - left, 1), CHIP_H)
            bar.setText(bar.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, bar.width() - 20))

        self._add(bar, place)

    def _add_todo(self, col: int, todo: Todo, y: int) -> None:
        row = TodoRow(todo, compact=True, parent=self.top)
        row.action.connect(self.todo_action)
        self.todo_rows.append(row)

        def place():
            left, width = self._column(col)
            row.setGeometry(left + 4, y, width - 8, CHIP_H)

        self._add(row, place)

    def _add_more(self, col: int, count: int, y: int) -> None:
        more = QPushButton(f"+{count}개", self.top)
        more.setObjectName("more")
        more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        more.clicked.connect(lambda _=False, d=self.days[col]: self.overflow_clicked.emit(d))
        self.more_buttons.append(more)

        def place():
            left, width = self._column(col)
            more.setGeometry(left + 4, y, width - 8, CHIP_H)

        self._add(more, place)

    def _place_head(self) -> None:
        if self.days:
            for place in self._placers:
                place()

    def _sync_layout(self) -> None:
        self.layout().activate()
        self.canvas.place()
        self._place_head()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_layout()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync_layout()

    def scroll_to_start(self) -> None:
        """처음 열 때는 09시 근처가 보이게 한다. 스크롤 범위가 잡힌 뒤에 옮겨야 해서 한 번 미룬다."""
        def move():
            self._sync_layout()
            self.scroll.verticalScrollBar().setValue(FIRST_HOUR * HOUR_H - 8)

        move()
        QTimer.singleShot(0, self, move)

    # ---- 클릭, 끌어서 옮기기 --------------------------------------------------------------------

    def _on_time_clicked(self, col: int, minutes: int) -> None:
        self.slot_clicked.emit(datetime.combine(self.days[col], time(minutes // 60, minutes % 60)))

    def _day_at_bar(self, bar: QWidget, pos: QPoint) -> date:
        col = self.canvas.column_at(bar.x() + pos.x())
        return self.days[col if col is not None else 0]

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(OCCURRENCE_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if not event.mimeData().hasFormat(OCCURRENCE_MIME):
            return
        viewport = self.scroll.viewport()
        y = viewport.mapFrom(self, event.position().toPoint()).y()
        bar = self.scroll.verticalScrollBar()
        if 0 <= y < 32:  # 가장자리로 끌면 시간표가 따라 움직인다
            bar.setValue(bar.value() - 12)
        elif viewport.height() - 32 < y <= viewport.height():
            bar.setValue(bar.value() + 12)
        event.acceptProposedAction()

    def dropEvent(self, event):
        if not event.mimeData().hasFormat(OCCURRENCE_MIME):
            return
        pos = event.position().toPoint()
        canvas_pos = self.canvas.mapFrom(self, pos)
        col = self.canvas.column_at(canvas_pos.x())
        if col is None:
            return
        try:
            data = json.loads(bytes(event.mimeData().data(OCCURRENCE_MIME)).decode("utf-8"))
            press = date.fromisoformat(data["press"])
            occ_date = date.fromisoformat(data["date"])
            schedule_id = int(data["id"])
            grab_y = int(data.get("y", 0))
        except (ValueError, KeyError, TypeError):
            return
        minutes = 0
        occ = self._occurrences.get((schedule_id, occ_date))
        in_timetable = self.scroll.viewport().rect().contains(self.scroll.viewport().mapFrom(self, pos))
        if in_timetable and occ is not None and not (occ.all_day or occ.is_multiday):
            minutes = self.minutes_moved(occ, canvas_pos.y() - grab_y)
        copy = event.proposedAction() == Qt.DropAction.CopyAction
        event.setDropAction(Qt.DropAction.CopyAction if copy else Qt.DropAction.MoveAction)
        event.accept()
        self.occurrence_dropped.emit(schedule_id, occ_date, (self.days[col] - press).days, copy, minutes)

    @staticmethod
    def minutes_moved(occ: Occurrence, top_y: int) -> int:
        """칸의 위쪽 끝을 top_y(시간표 좌표)에 놓았을 때 옮겨지는 분. 하루를 넘어가지 않게 자른다."""
        old = occ.start_at.hour * 60 + occ.start_at.minute
        length = int((occ.end_at - occ.start_at).total_seconds() // 60) if occ.end_at else 0
        new = round((top_y - 4) * 60 / HOUR_H / DRAG_STEP) * DRAG_STEP
        latest = max(DAY_MINUTES - max(length, DRAG_STEP), 0)
        return min(max(new, 0), latest) - old

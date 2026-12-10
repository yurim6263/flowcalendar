from datetime import date, datetime, time

import pytest
from PySide6.QtWidgets import QApplication

from flowcalendar.data import db
from flowcalendar.data.memo_repo import MemoRepository
from flowcalendar.data.schedule_repo import ScheduleRepository
from flowcalendar.data.todo_repo import TodoRepository
from flowcalendar.domain.models import Occurrence, Schedule, Todo
from flowcalendar.ui import tokens
from flowcalendar.ui.dialogs import ScheduleDialog
from flowcalendar.ui.main_window import MainWindow
from flowcalendar.ui.timeline_view import HOUR_H, TimelineView, layout_lanes, week_start

TODAY = date(2026, 10, 28)  # 수요일


@pytest.fixture(scope="module")
def app():
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(tokens.STYLESHEET)
    return app


@pytest.fixture
def window(app):
    conn = db.connect(":memory:")
    repo, todos = ScheduleRepository(conn), TodoRepository(conn)
    repo.add(Schedule("팀 회의", datetime(2026, 10, 28, 10), datetime(2026, 10, 28, 11)))
    repo.add(Schedule("발표 준비", datetime(2026, 10, 26), datetime(2026, 10, 30), all_day=True))
    todos.add(Todo("자료 정리", day=TODAY))
    w = MainWindow(repo, todos, MemoRepository(conn), today=TODAY)
    w.resize(1280, 800)
    w.show()
    return w


def _block(window, title):
    return next(b for b, *_ in window.timeline.canvas.blocks if b.occ.title == title)


def _occ(title, start, end):
    s = Schedule(title, datetime(2026, 10, 28, *start), datetime(2026, 10, 28, *end))
    return Occurrence(s, TODAY, s.start_at, s.end_at)


def test_week_starts_on_sunday():
    assert week_start(TODAY) == date(2026, 10, 25)
    assert week_start(date(2026, 10, 25)) == date(2026, 10, 25)


def test_overlapping_events_share_the_width():
    lanes = {o.title: (lane, count) for o, lane, count in layout_lanes(
        [_occ("a", (14, 0), (16, 0)), _occ("b", (15, 0), (16, 0)), _occ("c", (16, 0), (17, 0))])}
    assert lanes == {"a": (0, 2), "b": (1, 2), "c": (0, 1)}


def test_view_switch_changes_button_title_and_range(window):
    assert window.view_btn.text() == "M"
    window.set_view("week")
    assert window.view_btn.text() == "W"
    assert window.title.text() == "2026년 10월 25일 – 31일"
    assert window.views.currentWidget() is window.timeline
    assert [b.occ.title for b, *_ in window.timeline.canvas.blocks] == ["팀 회의"]
    assert len(window.timeline.bars) == 1 and len(window.timeline.todo_rows) == 1
    window.set_view("day")
    assert window.view_btn.text() == "D"
    assert window.title.text() == "2026년 10월 28일 (수)"
    assert window.timeline.bars[0].text() == "발표 준비 (3/5일째)"
    window.set_view("month")
    assert window.view_btn.text() == "M" and window.title.text() == "2026년 10월"


def test_navigation_moves_by_the_current_unit(window):
    window.set_view("week")
    window.shift(1)
    assert window.title.text() == "2026년 11월 1일 – 7일"
    window.set_view("month")
    assert (window.year, window.month) == (2026, 11)
    window.go_today()
    window.set_view("day")
    window.shift(-1)
    assert window.anchor == date(2026, 10, 27)
    window.go_today()
    assert window.anchor == TODAY


def test_week_title_across_years(window):
    window.set_view("week")
    window.show_date(date(2026, 12, 30))
    assert window.title.text() == "2026년 12월 27일 – 2027년 1월 2일"


def test_timetable_opens_near_nine_and_places_by_time(window):
    window.set_view("week")
    QApplication.processEvents()
    assert window.timeline.scroll.verticalScrollBar().value() == 9 * HOUR_H - 8
    block = _block(window, "팀 회의")
    assert block.y() == 4 + 10 * HOUR_H + 1 and block.height() == HOUR_H - 2


def test_dragging_changes_time_and_day_and_can_be_undone(window):
    window.set_view("week")
    occ = _block(window, "팀 회의").occ
    minutes = TimelineView.minutes_moved(occ, 4 + int(13.5 * HOUR_H))
    assert minutes == 210
    window.on_occurrence_dropped(occ.schedule.id, occ.date, 1, False, minutes)
    moved = window.repo.get(occ.schedule.id)
    assert (moved.start_at, moved.end_at) == (datetime(2026, 10, 29, 13, 30), datetime(2026, 10, 29, 14, 30))
    window.on_occurrence_dropped(occ.schedule.id, date(2026, 10, 29), 0, False, 60)  # 같은 날 시각만
    assert window.repo.get(occ.schedule.id).start_at == datetime(2026, 10, 29, 14, 30)


def test_drag_does_not_leave_the_day():
    occ = _occ("a", (10, 0), (12, 0))
    assert TimelineView.minutes_moved(occ, -500) == -600
    assert TimelineView.minutes_moved(occ, 99999) == 12 * 60  # 22:00 에 시작해야 자정에 끝난다


def test_clicked_time_prefills_the_dialog(app):
    dialog = ScheduleDialog(day=TODAY, start=time(14, 30))
    dialog.title_edit.setText("x")
    s = dialog.schedule()
    assert (s.start_at, s.end_at) == (datetime(2026, 10, 28, 14, 30), datetime(2026, 10, 28, 15, 30))
    late = ScheduleDialog(day=TODAY, start=time(23, 30))
    assert late.schedule().end_at == datetime(2026, 10, 28, 23, 59)


def test_clicking_empty_slot_reports_date_and_time(window):
    window.set_view("week")
    got = []
    window.timeline.slot_clicked.disconnect()
    window.timeline.slot_clicked.connect(got.append)
    window.timeline._on_time_clicked(4, 15 * 60 + 30)
    assert got == [datetime(2026, 10, 29, 15, 30)]


def test_view_menu_offers_all_three(window):
    window.open_view_menu(window.view_btn)
    assert all(window._menu.items[k].isEnabled() for k in ("month", "week", "day"))
    window._menu.items["week"].click()
    assert window.view == "week"


def test_many_todos_collapse(window):
    for i in range(6):
        window.todo_repo.add(Todo(f"t{i}", day=TODAY))
    window.set_view("week")
    assert len(window.timeline.todo_rows) == 2
    assert [m.text() for m in window.timeline.more_buttons] == ["+5개"]

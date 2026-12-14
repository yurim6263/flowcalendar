"""머리글의 년·월 제목은 달력 카드의 가로 중앙에 놓인다."""

from datetime import date

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from flowcalendar.data import db
from flowcalendar.data.memo_repo import MemoRepository
from flowcalendar.data.schedule_repo import ScheduleRepository
from flowcalendar.data.todo_repo import TodoRepository
from flowcalendar.ui import tokens
from flowcalendar.ui.main_window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(tokens.STYLESHEET)
    return app


def _center_x(widget, ref):
    return ref.mapFromGlobal(widget.mapToGlobal(QPoint(0, 0))).x() + widget.width() / 2


@pytest.mark.parametrize("size", [(1280, 820), (1000, 700)])
def test_title_is_centered_over_calendar_card(qapp, size):
    conn = db.connect(":memory:")
    w = MainWindow(ScheduleRepository(conn), TodoRepository(conn), MemoRepository(conn), today=date(2026, 12, 14))
    w.resize(*size)
    w.show()
    qapp.processEvents()
    assert w.title.text() == "2026년 12월"
    assert abs(_center_x(w.title, w.header_bar) - _center_x(w._grid_card, w.header_bar)) <= 1
    w.view = "week"
    w.refresh()
    qapp.processEvents()
    assert abs(_center_x(w.title, w.header_bar) - _center_x(w._grid_card, w.header_bar)) <= 1

from datetime import date, datetime

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from flowcalendar.data import db
from flowcalendar.data.schedule_repo import ScheduleRepository
from flowcalendar.domain.models import Occurrence, Schedule
from flowcalendar.services import backup
from flowcalendar.ui import calendar_view
from flowcalendar.ui.calendar_view import DayCell, OccurrenceButton
from flowcalendar.ui.dialogs import ScheduleDialog
from flowcalendar.ui.note_edit import NoteEdit, find_links

START = datetime(2026, 12, 30, 9, 0)
APP = QApplication.instance() or QApplication([])


def urls(line):
    return [url for _, _, url in find_links(line)]


def test_find_links():
    assert urls("보기 https://a.com/x?q=1.") == ["https://a.com/x?q=1"]
    assert urls("www.ncs.go.kr에서 확인 (http://b.co.kr)") == ["https://www.ncs.go.kr", "http://b.co.kr"]
    assert urls("https://ko.wikipedia.org/wiki/달력") == ["https://ko.wikipedia.org/wiki/달력"]
    assert urls("https://en.wikipedia.org/wiki/A_(b)") == ["https://en.wikipedia.org/wiki/A_(b)"]
    assert urls(r"file:///c:/a.exe C:\a.exe ftp://x javascript:alert(1) https:// www.") == []


def test_note_is_saved_searched_and_backed_up(tmp_path):
    conn = db.connect(tmp_path / "a.db")
    repo = ScheduleRepository(conn)
    schedule_id = repo.add(Schedule(title="마감", start_at=START, note="  자소서 2번\nhttps://a.com \n"))
    assert repo.get(schedule_id).note == "자소서 2번\nhttps://a.com"
    assert [s.id for s in repo.search("자소서", date(2026, 12, 30))] == [schedule_id]
    path = tmp_path / "out.json"
    backup.export_to_file(conn, path)
    other = db.connect(tmp_path / "b.db")
    backup.import_from_file(other, path, tmp_path / "backups")
    assert ScheduleRepository(other).get(schedule_id).note == "자소서 2번\nhttps://a.com"


def test_upgrade_keeps_schedules_with_empty_note(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    with monkeypatch.context() as m:
        m.setattr(db, "MIGRATIONS", db.MIGRATIONS[:3])
        old = db.connect(path)
        old.execute("INSERT INTO schedules (title, start_at) VALUES ('옛 일정', '2026-12-30T09:00')")
        old.commit()
        old.close()
    repo = ScheduleRepository(db.connect(path))
    assert repo.get(1).title == "옛 일정" and repo.get(1).note == ""
    assert list((tmp_path / "backups").glob("before-schema3to4-*.db"))


def test_dialog_roundtrip_and_link_button(monkeypatch):
    schedule = Schedule(id=1, title="마감", start_at=START, note="😀 https://a.com 뒤의 글")
    dialog = ScheduleDialog(occurrence=Occurrence(schedule, START.date(), START, None))
    dialog.show()
    assert dialog.schedule().note == schedule.note
    note = dialog.note_edit
    shown = [b for b in note.link_buttons if b.isVisible()]
    assert len(shown) == 1
    opened = []
    monkeypatch.setattr(NoteEdit, "open_link", lambda self, url: opened.append(url))
    QTest.mouseClick(shown[0], Qt.MouseButton.LeftButton)
    assert opened == ["https://a.com"] and dialog.isVisible()
    note.setPlainText("링크 없음")
    assert not any(b.isVisible() for b in note.link_buttons)


def test_note_height_grows_from_two_to_four_lines():
    dialog = ScheduleDialog(day=START.date())
    dialog.show()
    short = dialog.note_edit.height()
    dialog.note_edit.setPlainText("\n".join("abcdefgh"))
    tall = dialog.note_edit.height()
    assert short < tall
    dialog.note_edit.setPlainText("")
    assert dialog.note_edit.height() == short


def test_tooltip_shows_note_after_one_second(monkeypatch):
    schedule = Schedule(id=1, title="마감", start_at=START, note="메모 첫 줄\n" + "\n".join("abcdefgh"))
    occ = Occurrence(schedule, START.date(), START, None)
    text = DayCell._tooltip(occ)
    assert "메모 첫 줄" in text and text.endswith("…")
    shown = []
    monkeypatch.setattr(calendar_view.QToolTip, "showText", lambda pos, t, w=None: shown.append(t))
    button = OccurrenceButton(occ, lambda pos: START.date())
    button.setToolTip(text)
    assert button.tooltip_timer.interval() == 1000
    center = button.rect().center()
    assert button.event(QHelpEvent(QEvent.Type.ToolTip, center, center))  # Qt 기본 말풍선은 막는다
    button.tooltip_timer.start()
    QTest.qWait(500)
    assert not shown
    QTest.qWait(800)
    assert shown == [text]

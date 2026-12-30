"""일정 메모칸. 메모에 적은 웹 주소 바로 오른쪽에 '열기' 버튼을 붙인다.

버튼은 글 위에 얹은 위젯이라 메모 내용에는 저장되지 않는다. 주소 마지막 글자의 자간을 넓혀
버튼이 들어갈 자리를 비워 두므로 뒤에 이어 쓴 글을 가리지 않는다.
"""

import re

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QPlainTextEdit, QPushButton

from flowcalendar.ui import tokens
from flowcalendar.ui.icons import external_link_icon

# http/https/www 로 시작하는 웹 주소만 연다 (파일·프로그램 경로는 열지 않는다).
# 주소 뒤에 바로 붙여 쓴 한글("…com에서")은 빼고, / = ? 같은 기호 뒤의 한글은 주소로 본다.
_URL = re.compile(
    r"(?<![A-Za-z0-9])(?:https?://|www\.)"
    r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]|(?<=[/=?&#])[가-힣]+)+",
    re.IGNORECASE,
)
_TRAILING = ".,;:!?'"
MIN_LINES, MAX_LINES = 2, 4
BUTTON = 20
GAP = BUTTON + 4  # 주소 뒤에 비워 두는 너비


def find_links(line: str) -> list[tuple[int, int, str]]:
    """한 줄에서 (시작, 끝, 열 주소) 목록."""
    links = []
    for match in _URL.finditer(line):
        text = match.group().rstrip(_TRAILING)
        while text and text[-1] in ")]" and text.count(text[-1]) > text.count("(" if text[-1] == ")" else "["):
            text = text[:-1].rstrip(_TRAILING)  # 문장의 괄호가 딸려 온 것
        rest = text.split("://", 1)[1] if "://" in text else text[4:]
        if not rest.strip("/"):
            continue
        url = text if "://" in text else "https://" + text
        links.append((match.start(), match.start() + len(text), url))
    return links


def _utf16(text: str) -> int:
    """Qt 가 세는 글자 위치(UTF-16). 이모지가 있으면 파이썬 위치와 다르다."""
    return len(text.encode("utf-16-le")) // 2


class _LinkHighlighter(QSyntaxHighlighter):
    def highlightBlock(self, text: str) -> None:
        for start, end, _ in find_links(text):
            link = QTextCharFormat()
            link.setForeground(QColor(tokens.ACCENT))
            link.setFontUnderline(True)
            first, last = _utf16(text[:start]), _utf16(text[:end]) - 1
            self.setFormat(first, last - first, link)
            room = QTextCharFormat(link)
            room.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
            room.setFontLetterSpacing(GAP)
            self.setFormat(last, 1, room)


class NoteEdit(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("note")
        self.setPlaceholderText("메모를 적어 두세요 (링크도 가능)")
        self.setTabChangesFocus(True)  # Tab 은 다음 칸으로, Enter 는 줄바꿈
        self.link_buttons: list[QPushButton] = []
        self._highlighter = _LinkHighlighter(self.document())
        self.textChanged.connect(self._refresh)
        self.updateRequest.connect(lambda *_: self._place_buttons())  # 스크롤·다시 그리기
        self._refresh()

    def _refresh(self) -> None:
        self._fit_height()
        self._place_buttons()

    def _fit_height(self) -> None:
        """내용에 따라 2~4줄. 그보다 길면 스크롤한다."""
        lines = int(self.document().size().height())  # QPlainTextEdit 의 문서 높이는 줄 수다
        lines = max(MIN_LINES, min(MAX_LINES, lines))
        margins = self.contentsMargins()
        height = int(lines * max(self.fontMetrics().lineSpacing(), BUTTON)
                     + 2 * self.document().documentMargin() + margins.top() + margins.bottom() + 2)
        if height != self.height() or height != self.minimumHeight():
            self.setFixedHeight(height)
            if self.isVisible():
                self.window().adjustSize()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self._refresh()  # 스타일(여백·글꼴)이 적용된 뒤의 크기로 다시 맞춘다

    def _links_with_position(self):
        """(열 주소, 버튼을 놓을 x, y). 좌표는 글이 그려지는 영역(viewport) 기준."""
        block = self.document().firstBlock()
        while block.isValid():
            text = block.text()
            layout = block.layout()
            origin = self.blockBoundingGeometry(block).translated(self.contentOffset()).topLeft()
            for _, end, url in find_links(text):
                last = _utf16(text[:end]) - 1
                line = layout.lineForTextPosition(last)
                if line.isValid():
                    right = line.cursorToX(last + 1)
                    right = right[0] if isinstance(right, tuple) else right
                    yield (url, int(origin.x() + right - GAP + 2),
                           int(origin.y() + line.y() + (line.height() - BUTTON) / 2))
            block = block.next()

    def _place_buttons(self) -> None:
        found = list(self._links_with_position())
        while len(self.link_buttons) < len(found):
            self.link_buttons.append(self._make_button())
        for button, (url, x, y) in zip(self.link_buttons, found):
            button.setProperty("url", url)
            button.setToolTip(f"링크 열기\n{url}")
            button.move(x, y)
            button.setVisible(-BUTTON < y < self.viewport().height())
        for button in self.link_buttons[len(found):]:
            button.hide()

    def _make_button(self) -> QPushButton:
        button = QPushButton(self.viewport())
        button.setObjectName("noteLink")
        button.setIcon(external_link_icon(tokens.ACCENT))
        button.setIconSize(QSize(14, 14))
        button.setFixedSize(BUTTON, BUTTON)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setAutoDefault(False)
        button.clicked.connect(lambda _=False, b=button: self.open_link(b.property("url")))
        return button

    def open_link(self, url: str) -> None:
        QDesktopServices.openUrl(QUrl(url))

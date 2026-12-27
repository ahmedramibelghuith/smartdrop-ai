"""Main window and entry point."""

import sys

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import client
from .pages import DownloadsPage, DuplicatesPage, HistoryPage, OrganizePage, SettingsPage
from .tasks import Tasks

ACCENT = "#0f766e"
STYLE = """
QWidget { font-size: 10pt; }
QLabel#title { font-size: 16pt; font-weight: 600; }
QLabel#heading { font-weight: 600; margin-top: 12px; }
QLabel#note, QLabel#status { color: palette(placeholder-text); }
QListWidget#navigation { border: none; background: transparent; outline: 0; }
QListWidget#navigation::item { padding: 9px 12px; border-radius: 6px; color: palette(text); }
QListWidget#navigation::item:selected { background: #0f766e; color: white; }
QPushButton { padding: 6px 14px; }
QPushButton#primary { background: #0f766e; color: white; border: none; border-radius: 5px;
    padding: 8px 18px; font-weight: 600; }
QPushButton#primary:hover { background: #115e59; }
QPushButton#primary:focus { border: 2px solid palette(text); }
QPushButton#primary:disabled { background: palette(mid); color: palette(placeholder-text); }
"""


def draw_icon(size: int) -> QPixmap:
    """A file dropping into a tray. Also used to export the extension's icons."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 16, size / 16)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(ACCENT))
    painter.drawRoundedRect(0, 0, 16, 16, 3.5, 3.5)
    painter.setBrush(QColor("white"))
    arrow = QPainterPath()
    arrow.addRect(7, 2.5, 2, 4)
    arrow.moveTo(4.5, 6)
    arrow.lineTo(11.5, 6)
    arrow.lineTo(8, 9.8)
    arrow.closeSubpath()
    painter.drawPath(arrow.simplified())
    painter.drawRect(3, 9, 1.6, 4)
    painter.drawRect(11.4, 9, 1.6, 4)
    painter.drawRect(3, 11.5, 10, 1.6)
    painter.end()
    return pixmap


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SmartDrop AI")
        self.resize(1120, 700)
        self._tasks = Tasks(self, threads=1)

        self.organize = OrganizePage()
        self.downloads = DownloadsPage()
        self.duplicates = DuplicatesPage()
        self.history = HistoryPage()
        self.settings = SettingsPage()
        pages = [
            ("Organize", self.organize),
            ("Downloads", self.downloads),
            ("Duplicates", self.duplicates),
            ("History", self.history),
            ("Settings", self.settings),
        ]
        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.stack = QStackedWidget()
        for label, page in pages:
            self.navigation.addItem(label)
            self.stack.addWidget(page)
        self.navigation.currentRowChanged.connect(self._show_page)
        self.status = QLabel("Starting…")
        self.status.setObjectName("status")
        self.status.setWordWrap(True)

        side = QWidget()
        side.setFixedWidth(180)
        side_layout = QVBoxLayout(side)
        side_layout.addWidget(self.navigation, 1)
        side_layout.addWidget(self.status)
        central = QWidget()
        layout = QHBoxLayout(central)
        layout.addWidget(side)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.navigation.setCurrentRow(0)

        self.downloads.review.changed.connect(self._count_downloads)
        self.settings.saved.connect(self._settings_changed)
        self.settings.load()

        # Also keeps the service from shutting down for inactivity while the app is open.
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(5_000)
        self._poll()

    def _show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        if self.stack.currentWidget() is self.history:
            self.history.refresh()

    def _count_downloads(self) -> None:
        count = self.downloads.review.table.rowCount()
        self.navigation.item(1).setText(f"Downloads ({count})" if count else "Downloads")

    def _settings_changed(self, settings: dict) -> None:
        for picker in (self.organize.picker, self.duplicates.picker):
            if not picker.path():
                picker.edit.setText(settings["downloads_dir"])
        self.downloads.watch(settings["downloads_dir"], settings["watch_downloads"])
        self._poll()

    def _poll(self) -> None:
        self._tasks.run(
            lambda: client.call("GET", "/health", timeout=20), self._healthy, self.status.setText
        )

    def _healthy(self, health: dict) -> None:
        self.status.setText(
            f"{health['folders']} folders indexed\n"
            f"Matching by {'meaning' if health['matching'] == 'semantic' else 'words'}\n"
            f"OpenAI {'on' if health['ai'] else 'off'}"
        )

    def closeEvent(self, event) -> None:
        self.downloads.stop()
        super().closeEvent(event)


def create_application(arguments: list[str]) -> QApplication:
    application = QApplication(arguments)
    application.setStyle("Fusion")
    application.setApplicationName("SmartDrop AI")
    application.setStyleSheet(STYLE)
    icon = QIcon()
    for size in (16, 32, 48, 128):
        icon.addPixmap(draw_icon(size))
    application.setWindowIcon(icon)
    return application


def main() -> None:
    application = create_application(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(application.exec())


if __name__ == "__main__":
    main()

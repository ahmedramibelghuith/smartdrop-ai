"""The five pages of the main window."""

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import client
from ..watcher import DownloadWatcher
from .review import ReviewPanel
from .tasks import Tasks


def title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("title")
    return label


def note(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("note")
    label.setWordWrap(True)
    return label


def file_size(size: float) -> str:
    for unit in ("bytes", "KB", "MB"):
        if size < 1024:
            return f"{size:.0f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class FolderPicker(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Folder path")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(browse)

    def _browse(self) -> None:
        if folder := QFileDialog.getExistingDirectory(self, "Choose a folder", self.path()):
            self.edit.setText(str(Path(folder)))

    def path(self) -> str:
        return self.edit.text().strip()


class OrganizePage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._tasks = Tasks(self, threads=1)
        self.picker = FolderPicker()
        self.recursive = QCheckBox("Include subfolders")
        self.load_button = QPushButton("List files")
        self.load_button.clicked.connect(self.load)
        self.review = ReviewPanel("Choose a folder, then list its files. Nothing moves until you apply.")
        row = QHBoxLayout()
        row.addWidget(self.picker, 1)
        row.addWidget(self.recursive)
        row.addWidget(self.load_button)
        layout = QVBoxLayout(self)
        layout.addWidget(title("Organize a folder"))
        layout.addLayout(row)
        layout.addWidget(self.review, 1)

    def load(self) -> None:
        body = {"folder": self.picker.path(), "recursive": self.recursive.isChecked()}
        self.load_button.setEnabled(False)
        self._tasks.run(
            lambda: client.call("POST", "/files", body), self._loaded, self._failed
        )

    def _loaded(self, result: dict) -> None:
        self.load_button.setEnabled(True)
        self.review.clear()
        self.review.add_files(result["files"])
        count = len(result["files"])
        if not count:
            self.review.message.setText("There are no files to organize in this folder.")
        elif result["truncated"]:
            self.review.message.setText(f"Showing the first {count} files. Do the rest afterwards.")
        else:
            self.review.message.setText(f"{count} file(s) found. Analyze them to get suggestions.")

    def _failed(self, error: str) -> None:
        self.load_button.setEnabled(True)
        self.review.message.setText(error)


class DownloadsPage(QWidget):
    found = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._watcher: DownloadWatcher | None = None
        self._watched = ""
        self.state = note("")
        self.review = ReviewPanel("Files that arrive while SmartDrop is open are listed here.")
        layout = QVBoxLayout(self)
        layout.addWidget(title("New downloads"))
        layout.addWidget(self.state)
        layout.addWidget(self.review, 1)
        self.found.connect(self._add, Qt.ConnectionType.QueuedConnection)

    def watch(self, folder: str, enabled: bool) -> None:
        wanted = folder if enabled else ""
        if self._watcher and wanted == self._watched:
            return
        self.stop()
        if not enabled:
            self.state.setText("Watching is off. Turn it on in Settings.")
            return
        watcher = DownloadWatcher(Path(folder), lambda path: self.found.emit(str(path)))
        try:
            watcher.start()
        except OSError:
            self.state.setText(f"{folder} cannot be watched. Check the folder in Settings.")
            return
        self._watcher, self._watched = watcher, folder
        self.state.setText(f"Watching {folder}")

    def _add(self, path: str) -> None:
        self.review.add_files([path])

    def stop(self) -> None:
        if self._watcher:
            self._watcher.stop()
        self._watcher, self._watched = None, ""


class DuplicatesPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._tasks = Tasks(self, threads=1)
        self._folder = ""
        self.picker = FolderPicker()
        self.scan_button = QPushButton("Find duplicates")
        self.scan_button.clicked.connect(self.scan)
        self.message = note(
            "Finds files with identical content, including in subfolders. Checked copies move to a "
            "“_SmartDrop Duplicates” folder that you can review and delete yourself."
        )
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.move_button = QPushButton("Set checked copies aside")
        self.move_button.setObjectName("primary")
        self.move_button.setEnabled(False)
        self.move_button.clicked.connect(self.set_aside)
        row = QHBoxLayout()
        row.addWidget(self.picker, 1)
        row.addWidget(self.scan_button)
        layout = QVBoxLayout(self)
        layout.addWidget(title("Duplicates"))
        layout.addLayout(row)
        layout.addWidget(self.message)
        layout.addWidget(self.tree, 1)
        layout.addWidget(self.move_button, 0, Qt.AlignmentFlag.AlignRight)

    def scan(self) -> None:
        folder = self._folder = self.picker.path()
        self._busy(True, "Comparing files…")
        self._tasks.run(
            lambda: client.call("POST", "/duplicates", {"folder": folder}, timeout=3600),
            self._scanned,
            lambda error: self._busy(False, error),
        )

    def _busy(self, busy: bool, message: str) -> None:
        self.scan_button.setEnabled(not busy)
        self.move_button.setEnabled(not busy and self.tree.topLevelItemCount() > 0)
        self.message.setText(message)

    def _scanned(self, result: dict) -> None:
        self.tree.clear()
        wasted = 0
        for group in result["groups"]:
            try:
                size = Path(group[0]).stat().st_size
            except OSError:
                size = 0
            wasted += size * (len(group) - 1)
            parent = QTreeWidgetItem(
                [f"{Path(group[0]).name}: {len(group)} copies, {file_size(size)} each"]
            )
            self.tree.addTopLevelItem(parent)
            for position, path in enumerate(group):
                child = QTreeWidgetItem([path])
                child.setFlags(FIXED_CHECKABLE)
                checked = Qt.CheckState.Checked if position else Qt.CheckState.Unchecked
                child.setCheckState(0, checked)
                parent.addChild(child)
            parent.setExpanded(True)
        if result["groups"]:
            text = (
                f"{len(result['groups'])} set(s) of duplicates use {file_size(wasted)} more than "
                "needed. The oldest file in each set starts unchecked and stays where it is."
            )
        else:
            text = "No duplicates found."
        if result["truncated"]:
            text += " The folder is very large, so only part of it was checked."
        self._busy(False, text)

    def set_aside(self) -> None:
        groups = []
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            children = [parent.child(i) for i in range(parent.childCount())]
            extras = [c.text(0) for c in children if c.checkState(0) == Qt.CheckState.Checked]
            keep = [c.text(0) for c in children if c.checkState(0) != Qt.CheckState.Checked]
            if extras and not keep:
                self.message.setText(f"Leave at least one copy unchecked: {parent.text(0)}")
                return
            if extras:
                groups.append({"keep": keep[0], "extras": extras})
        if not groups:
            self.message.setText("Check the copies you want to set aside.")
            return
        body = {"folder": self._folder, "groups": groups}
        self._busy(True, "Moving copies…")
        self._tasks.run(
            lambda: client.call("POST", "/duplicates/set-aside", body, timeout=3600),
            self._moved,
            lambda error: self._busy(False, error),
        )

    def _moved(self, results: list[dict]) -> None:
        self.tree.clear()
        failures = [result for result in results if not result["ok"]]
        text = f"Set aside {len(results) - len(failures)} file(s). You can undo this in History."
        if failures:
            first = failures[0]
            text += f" {len(failures)} stayed in place. {Path(first['path']).name}: {first['error']}"
        self._busy(False, text)


FIXED_CHECKABLE = (
    Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable
)


class HistoryPage(QWidget):
    ORIGINS = {"desktop": "Desktop app", "extension": "Browser", "duplicates": "Duplicates"}

    def __init__(self) -> None:
        super().__init__()
        self._tasks = Tasks(self, threads=1)
        self._entries: list[dict] = []
        self.message = note("")
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["When", "From", "To", "Made by", "Status"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setWordWrap(False)  # Wrapping would cut paths at the first backslash.
        header = self.table.horizontalHeader()
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 130)
        self.undo_button = QPushButton("Undo selected")
        self.batch_button = QPushButton("Undo whole batch")
        self.batch_button.setToolTip("Undoes everything applied together with the selected row")
        self.undo_button.clicked.connect(self.undo_selected)
        self.batch_button.clicked.connect(self.undo_batch)
        self.table.itemSelectionChanged.connect(self._refresh_buttons)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.batch_button)
        buttons.addWidget(self.undo_button)
        layout = QVBoxLayout(self)
        layout.addWidget(title("History"))
        layout.addWidget(self.message)
        layout.addWidget(self.table, 1)
        layout.addLayout(buttons)
        self._refresh_buttons()

    def refresh(self) -> None:
        self._tasks.run(
            lambda: client.call("GET", "/history"), self._loaded, self.message.setText
        )

    def _loaded(self, entries: list[dict]) -> None:
        self._entries = entries
        self.table.setRowCount(len(entries))
        for row, entry in enumerate(entries):
            values = (
                datetime.fromtimestamp(entry["created"]).strftime("%Y-%m-%d %H:%M"),
                entry["old_path"],
                entry["new_path"],
                self.ORIGINS.get(entry["source"], entry["source"]),
                "Undone" if entry["status"] == "undone" else "Applied",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(row, column, item)
        if not entries:
            self.message.setText("Changes you apply are listed here, and can be undone.")
        self._refresh_buttons()

    def _selected(self) -> list[dict]:
        rows = sorted({index.row() for index in self.table.selectedIndexes()})
        return [self._entries[row] for row in rows if self._entries[row]["status"] == "done"]

    def _refresh_buttons(self) -> None:
        count = len(self._selected())
        self.undo_button.setEnabled(count > 0)
        self.batch_button.setEnabled(count == 1)

    def undo_selected(self) -> None:
        identifiers = [entry["id"] for entry in self._selected()]  # Newest first.

        def work() -> list[dict]:
            results = []
            for identifier in identifiers:
                try:
                    client.call("POST", "/undo", {"op_id": identifier})
                    results.append({"ok": True})
                except client.ServiceError as error:
                    results.append({"ok": False, "error": str(error)})
            return results

        self._tasks.run(work, self._undone, self.message.setText)

    def undo_batch(self) -> None:
        batch = self._selected()[0]["batch"]
        self._tasks.run(
            lambda: client.call("POST", "/undo-batch", {"batch": batch}, timeout=3600),
            self._undone,
            self.message.setText,
        )

    def _undone(self, results: list[dict]) -> None:
        failures = [result for result in results if not result["ok"]]
        text = f"Undid {len(results) - len(failures)} change(s)."
        if failures:
            text += f" {len(failures)} could not be undone: {failures[0]['error']}"
        self.message.setText(text)
        self.refresh()


class SettingsPage(QWidget):
    saved = Signal(dict)

    STYLES = [
        ("Quarterly Budget Review", "spaces"),
        ("quarterly_budget_review", "snake"),
        ("quarterly-budget-review", "kebab"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._tasks = Tasks(self, threads=1)

        self.ai_enabled = QCheckBox("Use OpenAI to name files and choose folders")
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_save = QPushButton("Save key")
        self.key_test = QPushButton("Test")
        self.key_state = note("")
        self.model = QLineEdit()
        self.key_save.clicked.connect(self.save_key)
        self.key_test.clicked.connect(self.test_key)
        key_row = QHBoxLayout()
        key_row.addWidget(self.key, 1)
        key_row.addWidget(self.key_save)
        key_row.addWidget(self.key_test)

        self.style = QComboBox()
        for label, value in self.STYLES:
            self.style.addItem(label, value)
        self.date_prefix = QCheckBox("Start names with the document's date (needs OpenAI)")
        self.language = QLineEdit()
        self.instructions = QPlainTextEdit()
        self.instructions.setPlaceholderText(
            "For example: Invoices are named “Company - Invoice number”."
        )
        self.instructions.setFixedHeight(76)

        self.roots = QListWidget()
        self.roots.setFixedHeight(96)
        self.roots.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        add, remove = QPushButton("Add folder…"), QPushButton("Remove")
        add.clicked.connect(self._add_root)
        remove.clicked.connect(self._remove_roots)
        root_buttons = QHBoxLayout()
        root_buttons.addWidget(add)
        root_buttons.addWidget(remove)
        root_buttons.addStretch()
        self.depth = QSpinBox()
        self.depth.setRange(1, 10)

        self.watch = QCheckBox("List new files from this folder while SmartDrop is open")
        self.downloads = FolderPicker()
        self.forget = QPushButton("Forget what SmartDrop learned")
        self.forget.clicked.connect(self._forget)

        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        form.addRow(self._heading("Suggestions"))
        form.addRow(self.ai_enabled)
        form.addRow(
            note(
                "Sends each analyzed file's name, up to 6,000 characters of its text, the website "
                "it came from, your closest folder names and recent name corrections to OpenAI. "
                "When this is off, everything stays on this computer."
            )
        )
        form.addRow("API key", key_row)
        form.addRow("", self.key_state)
        form.addRow("Model", self.model)
        form.addRow(self._heading("Names"))
        form.addRow("Style", self.style)
        form.addRow(self.date_prefix)
        form.addRow("Language", self.language)
        form.addRow("Your rules", self.instructions)
        form.addRow(self._heading("Folders SmartDrop may suggest"))
        form.addRow(self.roots)
        form.addRow(root_buttons)
        form.addRow("Levels deep", self.depth)
        form.addRow(self._heading("Downloads"))
        form.addRow(self.downloads)
        form.addRow(self.watch)
        form.addRow(self._heading("Learning"))
        form.addRow(self.forget)

        content = QWidget()
        content.setLayout(form)
        content.setMaximumWidth(760)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(content)

        self.message = note("")
        self.save_button = QPushButton("Save settings")
        self.save_button.setObjectName("primary")
        self.save_button.setEnabled(False)
        self.save_button.clicked.connect(self.save)
        footer = QHBoxLayout()
        footer.addWidget(self.message, 1)
        footer.addWidget(self.save_button)
        layout = QVBoxLayout(self)
        layout.addWidget(title("Settings"))
        layout.addWidget(scroll, 1)
        layout.addLayout(footer)

    @staticmethod
    def _heading(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("heading")
        return label

    def load(self) -> None:
        self._tasks.run(
            lambda: (client.call("GET", "/settings"), client.call("GET", "/api-key")),
            self._loaded,
            self.message.setText,
        )

    def _loaded(self, result: tuple[dict, dict]) -> None:
        settings, key = result
        self.ai_enabled.setChecked(settings["ai_enabled"])
        self.model.setText(settings["model"])
        self.style.setCurrentIndex(self.style.findData(settings["naming_style"]))
        self.date_prefix.setChecked(settings["date_prefix"])
        self.language.setText(settings["language"])
        self.instructions.setPlainText(settings["instructions"])
        self.roots.clear()
        self.roots.addItems(settings["roots"])
        self.depth.setValue(settings["max_depth"])
        self.downloads.edit.setText(settings["downloads_dir"])
        self.watch.setChecked(settings["watch_downloads"])
        self._show_key(key)
        self.save_button.setEnabled(True)
        self.saved.emit(settings)

    def _show_key(self, status: dict) -> None:
        self.key.clear()
        if status["from_environment"]:
            text = "Using the OPENAI_API_KEY environment variable."
        elif status["configured"]:
            text = "A key is saved in Windows Credential Manager. Save an empty key to remove it."
        else:
            text = "No key is saved, so suggestions are made on this computer only."
        self.key_state.setText(text)
        self.key_test.setEnabled(status["configured"])

    def save_key(self) -> None:
        key = self.key.text()
        self._tasks.run(
            lambda: client.call("PUT", "/api-key", {"key": key}),
            self._show_key,
            self.key_state.setText,
        )

    def test_key(self) -> None:
        self.key_state.setText("Contacting OpenAI…")
        self._tasks.run(
            lambda: client.call("POST", "/api-key/test"),
            lambda r: self.key_state.setText("The key and model work." if r["ok"] else r["error"]),
            self.key_state.setText,
        )

    def _add_root(self) -> None:
        if folder := QFileDialog.getExistingDirectory(self, "Choose a folder"):
            folder = str(Path(folder))
            if not self.roots.findItems(folder, Qt.MatchFlag.MatchFixedString):
                self.roots.addItem(folder)

    def _remove_roots(self) -> None:
        for item in self.roots.selectedItems():
            self.roots.takeItem(self.roots.row(item))

    def _forget(self) -> None:
        self._tasks.run(
            lambda: client.call("POST", "/learning/forget"),
            lambda _result: self.message.setText("Learned folders and corrections were removed."),
            self.message.setText,
        )

    def save(self) -> None:
        settings = {
            "ai_enabled": self.ai_enabled.isChecked(),
            "model": self.model.text().strip(),
            "roots": [self.roots.item(i).text() for i in range(self.roots.count())],
            "downloads_dir": self.downloads.path(),
            "max_depth": self.depth.value(),
            "naming_style": self.style.currentData(),
            "date_prefix": self.date_prefix.isChecked(),
            "language": self.language.text().strip() or "same as the document",
            "instructions": self.instructions.toPlainText()[:1000],
            "watch_downloads": self.watch.isChecked(),
        }
        self.message.setText("Saving…")
        self.save_button.setEnabled(False)

        def done(status: dict) -> None:
            self.save_button.setEnabled(True)
            self.message.setText(f"Saved. {status['folders']} folders can be suggested.")
            self.saved.emit(settings)

        def failed(error: str) -> None:
            self.save_button.setEnabled(True)
            self.message.setText(error)

        self._tasks.run(
            lambda: client.call("PUT", "/settings", settings, timeout=600), done, failed
        )

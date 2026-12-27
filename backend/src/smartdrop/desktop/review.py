"""The table where suggestions are checked, edited and applied."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import client
from .tasks import Tasks

NAME, NEW_NAME, DESTINATION, CATEGORY, STATUS = range(5)
CHOOSE = "\0choose"
FIXED = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable


class ReviewPanel(QWidget):
    changed = Signal()

    def __init__(self, empty_text: str):
        super().__init__()
        self._analysis = Tasks(self, threads=3)
        self._actions = Tasks(self, threads=1)
        self._analyses: dict[str, dict] = {}
        self._outstanding: set[str] = set()
        self._total = 0
        self._applying = False

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Current name", "New name", "Destination", "Category", "Status"]
        )
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        for column in (NAME, NEW_NAME, DESTINATION):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column, width in ((CATEGORY, 130), (STATUS, 150)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(column, width)
        self.table.itemChanged.connect(self._refresh_buttons)

        self.message = QLabel(empty_text)
        self.message.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.hide()

        self.analyze_button = QPushButton("Analyze")
        self.stop_button = QPushButton("Stop")
        self.clear_button = QPushButton("Clear list")
        self.apply_button = QPushButton("Apply checked")
        self.apply_button.setObjectName("primary")
        self.analyze_button.clicked.connect(self.analyze)
        self.stop_button.clicked.connect(self.stop)
        self.clear_button.clicked.connect(self.clear)
        self.apply_button.clicked.connect(self.apply)

        buttons = QHBoxLayout()
        buttons.addWidget(self.analyze_button)
        buttons.addWidget(self.stop_button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch()
        buttons.addWidget(self.apply_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.message)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.progress)
        layout.addLayout(buttons)
        self._refresh_buttons()

    # Rows ----------------------------------------------------------------------------------

    def _row(self, path: str) -> int | None:
        for row in range(self.table.rowCount()):
            if self.table.item(row, NAME).data(Qt.ItemDataRole.UserRole) == path:
                return row
        return None

    def _path(self, row: int) -> str:
        return self.table.item(row, NAME).data(Qt.ItemDataRole.UserRole)

    def add_files(self, paths: list[str]) -> None:
        known = {self._path(row) for row in range(self.table.rowCount())}
        self.table.blockSignals(True)
        for path in paths:
            if path in known:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            name = QTableWidgetItem(Path(path).name)
            name.setData(Qt.ItemDataRole.UserRole, path)
            name.setToolTip(path)
            name.setFlags(FIXED)
            self.table.setItem(row, NAME, name)
            for column, text in ((NEW_NAME, ""), (DESTINATION, ""), (CATEGORY, ""), (STATUS, "Waiting")):
                item = QTableWidgetItem(text)
                item.setFlags(FIXED)
                self.table.setItem(row, column, item)
        self.table.blockSignals(False)
        self._refresh_buttons()
        self.changed.emit()

    def clear(self) -> None:
        self.stop()
        self.table.setRowCount(0)
        self._analyses.clear()
        self._refresh_buttons()
        self.changed.emit()

    def _set_status(self, row: int, text: str, tooltip: str = "") -> None:
        item = self.table.item(row, STATUS)
        item.setText(text)
        item.setToolTip(tooltip)

    def _refresh_buttons(self) -> None:
        busy = bool(self._outstanding)
        rows = self.table.rowCount()
        waiting = any(self._path(row) not in self._analyses for row in range(rows))
        self.analyze_button.setEnabled(waiting and not busy and not self._applying)
        self.stop_button.setEnabled(busy)
        self.clear_button.setEnabled(rows > 0 and not self._applying)
        checked = len(self._checked_rows())
        self.apply_button.setText(f"Apply checked ({checked})" if checked else "Apply checked")
        self.apply_button.setEnabled(checked > 0 and not busy and not self._applying)

    # Analysis ------------------------------------------------------------------------------

    def analyze(self) -> None:
        paths = [
            self._path(row)
            for row in range(self.table.rowCount())
            if self._path(row) not in self._analyses
        ]
        self._outstanding = set(paths)
        self._total = len(paths)
        self.progress.setRange(0, self._total)
        self.progress.setValue(0)
        self.progress.setVisible(bool(paths))
        self.message.setText("Reading files and choosing names and folders…")
        for path in paths:
            self._set_status(self._row(path), "Queued")
            self._analysis.run(
                lambda path=path: client.call("POST", "/analyze", {"path": path}),
                lambda result, path=path: self._analyzed(path, result),
                lambda error, path=path: self._failed(path, error),
            )
        self._refresh_buttons()

    def stop(self) -> None:
        self._analysis.cancel_waiting()
        for path in self._outstanding:
            row = self._row(path)
            if row is not None:
                self._set_status(row, "Waiting")
        self._outstanding.clear()
        self._finish_analysis("Stopped.")

    def _advance(self, path: str) -> None:
        if path not in self._outstanding:
            return
        self._outstanding.discard(path)
        self.progress.setValue(self._total - len(self._outstanding))
        if not self._outstanding:
            self._finish_analysis(
                "Check the suggestions. Double-click a new name to edit it. "
                "Uncertain suggestions start unchecked."
            )

    def _finish_analysis(self, message: str) -> None:
        self.progress.hide()
        self.message.setText(message)
        self._refresh_buttons()

    def _failed(self, path: str, error: str) -> None:
        row = self._row(path)
        if row is not None:
            self._set_status(row, "Failed", error)
        self._advance(path)

    def _analyzed(self, path: str, analysis: dict) -> None:
        row = self._row(path)
        if row is None:
            return
        self._analyses[path] = analysis
        self.table.blockSignals(True)
        name = self.table.item(row, NEW_NAME)
        name.setText(analysis["suggested_name"])
        name.setFlags(FIXED | Qt.ItemFlag.ItemIsEditable)
        name.setToolTip(analysis["summary"])
        self.table.item(row, CATEGORY).setText(analysis["category"])

        choice = QComboBox()
        choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        for option in analysis["destinations"]:
            choice.addItem(option["label"], option["path"])
            tooltip = "\n".join(filter(None, (option["path"], option["reason"])))
            choice.setItemData(choice.count() - 1, tooltip, Qt.ItemDataRole.ToolTipRole)
        choice.addItem("Choose another folder…", CHOOSE)
        choice.setProperty("previous", 0)
        choice.activated.connect(lambda index: self._destination_chosen(choice, index))
        self.table.setCellWidget(row, DESTINATION, choice)

        first = analysis["destinations"][0]["path"]
        useful = analysis["suggested_name"] != analysis["original_name"] or first != str(
            Path(path).parent
        )
        sure = analysis["confidence"] != "low"
        check = self.table.item(row, NAME)
        check.setFlags(FIXED | Qt.ItemFlag.ItemIsUserCheckable)
        check.setCheckState(
            Qt.CheckState.Checked if useful and sure else Qt.CheckState.Unchecked
        )
        label = f"{analysis['confidence'].capitalize()} confidence"
        self._set_status(
            row, f"{label} ⚠" if analysis["warning"] else label, analysis["warning"] or ""
        )
        self.table.blockSignals(False)
        self._advance(path)
        self._refresh_buttons()
        if analysis["warning"] and not self._outstanding:
            self.message.setText(analysis["warning"])

    def _destination_chosen(self, choice: QComboBox, index: int) -> None:
        if choice.itemData(index) != CHOOSE:
            choice.setProperty("previous", index)
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder")
        if not folder:
            choice.setCurrentIndex(choice.property("previous"))
            return
        folder = str(Path(folder))
        choice.insertItem(index, folder, folder)
        choice.setCurrentIndex(index)
        choice.setProperty("previous", index)

    # Applying ------------------------------------------------------------------------------

    def _checked_rows(self) -> list[int]:
        return [
            row
            for row in range(self.table.rowCount())
            if self._path(row) in self._analyses
            and self.table.item(row, NAME).checkState() == Qt.CheckState.Checked
        ]

    def apply(self) -> None:
        items = [
            {
                "path": self._path(row),
                "new_name": self.table.item(row, NEW_NAME).text(),
                "destination": self.table.cellWidget(row, DESTINATION).currentData(),
                "analysis_id": self._analyses[self._path(row)]["id"],
            }
            for row in self._checked_rows()
        ]
        if not items:
            return
        self._applying = True
        self.message.setText(f"Moving {len(items)} file(s)…")
        self._refresh_buttons()
        self._actions.run(
            lambda: client.call("POST", "/apply", {"items": items}, timeout=3600),
            self._applied,
            self._apply_failed,
        )

    def _apply_failed(self, error: str) -> None:
        self._applying = False
        self.message.setText(error)
        self._refresh_buttons()

    def _applied(self, results: list[dict]) -> None:
        self._applying = False
        failures = 0
        for result in results:
            row = self._row(result["path"])
            if row is None:
                continue
            if result["ok"]:
                self.table.removeRow(row)
                self._analyses.pop(result["path"], None)
            else:
                failures += 1
                self._set_status(row, "Not moved", result["error"])
        moved = len(results) - failures
        text = f"Organized {moved} file(s). You can undo this in History."
        if failures:
            text += f" {failures} could not be moved. Hover over the status to see why."
        self.message.setText(text)
        self._refresh_buttons()
        self.changed.emit()

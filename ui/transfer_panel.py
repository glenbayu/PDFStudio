"""UI panel & mapping preview dialog for Smart Scan & Header-Matched Transfer."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox,
                               QHBoxLayout, QHeaderView, QLabel, QListWidget,
                               QListWidgetItem, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from core.transfer import ExtractedData, FillPlacement
from ui.dialogs import BaseDialog, FONTS, _buttons


class TransferPanel(QWidget):
    """Right-Inspector panel showing scanned summary + Click-to-Paste & Auto-Fill actions."""

    scanRequested = Signal()
    fillTemplateRequested = Signal()
    pasteModeToggled = Signal(bool)
    pasteTextChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: ExtractedData | None = None
        self._guard = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(8)

        top_row = QHBoxLayout()
        top_row.setSpacing(6)
        self.btn_scan = QPushButton("Scan Halaman Ini")
        self.btn_scan.setObjectName("primary")
        self.btn_scan.clicked.connect(self.scanRequested.emit)
        top_row.addWidget(self.btn_scan, 1)

        self.btn_copy_all = QPushButton("Salin")
        self.btn_copy_all.setToolTip("Salin seluruh ringkasan ke clipboard")
        self.btn_copy_all.setEnabled(False)
        self.btn_copy_all.clicked.connect(self._copy_summary)
        top_row.addWidget(self.btn_copy_all)
        lay.addLayout(top_row)

        self.summary_label = QLabel(
            "Klik 'Scan Halaman Ini' pada dokumen sumber (scan/PDF), lalu buka template kosong dan tempel."
        )
        self.summary_label.setObjectName("hint")
        self.summary_label.setWordWrap(True)
        lay.addWidget(self.summary_label)

        self.tabs = QTabWidget()

        # Tab 1: Key-Value Summary (editable)
        self.kv_table = QTableWidget(0, 2)
        self.kv_table.setHorizontalHeaderLabels(["Label", "Nilai"])
        self.kv_table.horizontalHeader().setStretchLastSection(True)
        self.kv_table.verticalHeader().setVisible(False)
        self.kv_table.itemChanged.connect(self._on_kv_edited)
        self.tabs.addTab(self.kv_table, "Ringkasan")

        # Tab 2: Table Data (editable)
        self.data_table = QTableWidget(0, 0)
        self.data_table.verticalHeader().setVisible(True)
        self.data_table.itemChanged.connect(self._on_table_edited)
        self.tabs.addTab(self.data_table, "Tabel")

        # Tab 3: Flat Paste Items (for Click-to-Paste Auto-Advance)
        self.paste_list = QListWidget()
        self.paste_list.setWordWrap(True)
        self.paste_list.currentRowChanged.connect(self._on_paste_row_changed)
        self.tabs.addTab(self.paste_list, "Salinan")

        lay.addWidget(self.tabs, 1)

        self.btn_paste_mode = QPushButton("Mode Tempel Klik (Auto-Lanjut)")
        self.btn_paste_mode.setCheckable(True)
        self.btn_paste_mode.setEnabled(False)
        self.btn_paste_mode.setToolTip(
            "Aktifkan lalu klik kotak kosong di halaman untuk menempel item terpilih dan otomatis lanjut ke item berikutnya"
        )
        self.btn_paste_mode.toggled.connect(self._on_paste_mode_toggled)
        lay.addWidget(self.btn_paste_mode)

        self.btn_fill = QPushButton("Analisis && Tempel ke Template…")
        self.btn_fill.setEnabled(False)
        self.btn_fill.clicked.connect(self.fillTemplateRequested.emit)
        lay.addWidget(self.btn_fill)

    def data(self) -> ExtractedData | None:
        return self._data

    def set_data(self, data: ExtractedData | None) -> None:
        self._data = data
        self._guard = True
        try:
            self.kv_table.setRowCount(0)
            self.data_table.clear()
            self.data_table.setRowCount(0)
            self.data_table.setColumnCount(0)
            self.paste_list.clear()

            if data is None:
                self.summary_label.setText(
                    "Klik 'Scan Halaman Ini' pada dokumen sumber (scan/PDF), lalu buka template kosong dan tempel."
                )
                self.btn_copy_all.setEnabled(False)
                self.btn_paste_mode.setEnabled(False)
                self.btn_paste_mode.setChecked(False)
                self.btn_fill.setEnabled(False)
                return

            via = "OCR" if data.used_ocr else "teks PDF"
            if data.key_values or data.table_headers or data.table_rows:
                self.summary_label.setText(
                    f"Sumber: {data.source_name} (hal {data.page + 1}, {via}) · "
                    f"{len(data.key_values)} header · {len(data.table_headers)} kolom · {len(data.table_rows)} baris."
                )
            else:
                self.summary_label.setText(
                    f"Sumber: {data.source_name} (hal {data.page + 1}, {via}) · "
                    f"{len(data.raw_lines)} baris teks terbaca (lihat tab Salinan)."
                )

            # Populate Key-Value table
            self.kv_table.setRowCount(len(data.key_values))
            for r, (k, v) in enumerate(data.key_values):
                it_k = QTableWidgetItem(k)
                it_k.setFlags(it_k.flags() & ~Qt.ItemIsEditable)
                self.kv_table.setItem(r, 0, it_k)
                self.kv_table.setItem(r, 1, QTableWidgetItem(v))

            # Populate Table Data
            if data.table_headers:
                self.data_table.setColumnCount(len(data.table_headers))
                self.data_table.setHorizontalHeaderLabels(data.table_headers)
                self.data_table.setRowCount(len(data.table_rows))
                for r, row in enumerate(data.table_rows):
                    for c, h in enumerate(data.table_headers):
                        self.data_table.setItem(r, c, QTableWidgetItem(row.get(h, "")))

            self._rebuild_paste_list()
            has_items = self.paste_list.count() > 0
            self.btn_copy_all.setEnabled(has_items)
            self.btn_paste_mode.setEnabled(has_items)
            self.btn_fill.setEnabled(bool(data.key_values or data.table_rows))

            if data.key_values:
                self.tabs.setCurrentIndex(0)
            elif data.table_rows:
                self.tabs.setCurrentIndex(1)
            elif has_items:
                self.tabs.setCurrentIndex(2)
        finally:
            self._guard = False

    def _rebuild_paste_list(self):
        self.paste_list.clear()
        if not self._data:
            return
        for lbl, val in self._data.all_paste_items():
            it = QListWidgetItem(f"{lbl}: {val}")
            it.setData(Qt.UserRole, val)
            it.setToolTip(val)
            self.paste_list.addItem(it)
        if self.paste_list.count() > 0:
            self.paste_list.setCurrentRow(0)

    def _on_kv_edited(self, item: QTableWidgetItem):
        if self._guard or not self._data or item.column() != 1:
            return
        r = item.row()
        if 0 <= r < len(self._data.key_values):
            k = self._data.key_values[r][0]
            self._data.key_values[r] = (k, item.text())
            self._guard = True
            self._rebuild_paste_list()
            self._guard = False

    def _on_table_edited(self, item: QTableWidgetItem):
        if self._guard or not self._data:
            return
        r, c = item.row(), item.column()
        if 0 <= r < len(self._data.table_rows) and 0 <= c < len(self._data.table_headers):
            h = self._data.table_headers[c]
            self._data.table_rows[r][h] = item.text()
            self._guard = True
            self._rebuild_paste_list()
            self._guard = False

    def current_paste_text(self) -> str:
        it = self.paste_list.currentItem()
        return str(it.data(Qt.UserRole) or "") if it is not None else ""

    def advance_paste_item(self) -> str:
        if self.paste_list.count() == 0:
            return ""
        nxt = self.paste_list.currentRow() + 1
        if nxt < self.paste_list.count():
            self.paste_list.setCurrentRow(nxt)
            return self.current_paste_text()
        self.btn_paste_mode.setChecked(False)
        return ""

    def _on_paste_row_changed(self, row: int):
        if row >= 0:
            self.pasteTextChanged.emit(self.current_paste_text())

    def _on_paste_mode_toggled(self, on: bool):
        if on and self.paste_list.currentRow() < 0 and self.paste_list.count() > 0:
            self.paste_list.setCurrentRow(0)
        self.pasteModeToggled.emit(bool(on))
        if on:
            self.pasteTextChanged.emit(self.current_paste_text())

    def _copy_summary(self):
        if not self._data:
            return
        QGuiApplication.clipboard().setText(self._data.summary_text())


class TemplateFillDialog(BaseDialog):
    """Preview column-matched placements before writing onto the target PDF."""

    def __init__(self, parent, placements: list[FillPlacement]):
        super().__init__(parent, "Preview Mapping & Tempel ke Template", 780)
        self._placements = list(placements)
        matched_n = sum(1 for p in self._placements if p.kind != "unmatched" and p.enabled)
        unmatched_cols = [p.target_header for p in self._placements if p.kind == "unmatched"]
        note = f"{matched_n} nilai siap ditempel ke posisi kolom tujuan."
        if unmatched_cols:
            note += f"  ·  {len(unmatched_cols)} kolom dilewati (tidak ada di sumber): {', '.join(unmatched_cols[:5])}"
        self.header("Preview Mapping Kolom", note)

        self.table = QTableWidget(len(self._placements), 6)
        self.table.setHorizontalHeaderLabels(
            ["Tempel", "Bagian", "Kolom Asal", "Kolom Tujuan", "Nilai (bisa edit)", "Status"]
        )
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Interactive)
        hdr.setSectionResizeMode(3, QHeaderView.Interactive)
        hdr.setSectionResizeMode(4, QHeaderView.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(340)

        for r, pl in enumerate(self._placements):
            chk = QTableWidgetItem()
            if pl.kind == "unmatched":
                chk.setFlags(Qt.ItemIsEnabled)
                chk.setCheckState(Qt.Unchecked)
            else:
                chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                chk.setCheckState(Qt.Checked if pl.enabled else Qt.Unchecked)
            self.table.setItem(r, 0, chk)

            for c, val, editable in (
                (1, pl.row_label, False),
                (2, pl.source_header, False),
                (3, pl.target_header, False),
                (4, pl.text, pl.kind != "unmatched"),
                (5, pl.status, False),
            ):
                it = QTableWidgetItem(val)
                if not editable:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if pl.kind == "unmatched":
                    it.setForeground(QColor("#8b9099"))
                self.table.setItem(r, c, it)

        self.root.addWidget(self.table)

        opt = QHBoxLayout()
        opt.addWidget(QLabel("Font:"))
        self.font_box = QComboBox()
        self.font_box.addItems(FONTS)
        opt.addWidget(self.font_box)
        self.chk_auto_size = QCheckBox("Ukuran font otomatis pas kolom")
        self.chk_auto_size.setChecked(True)
        opt.addWidget(self.chk_auto_size)
        self.size_spin = QDoubleSpinBox()
        self.size_spin.setRange(5.0, 24.0)
        self.size_spin.setValue(9.0)
        self.size_spin.setSuffix(" pt")
        self.size_spin.setEnabled(False)
        self.chk_auto_size.toggled.connect(lambda on: self.size_spin.setEnabled(not on))
        opt.addWidget(self.size_spin)
        opt.addStretch(1)
        self.root.addLayout(opt)

        box, _ = _buttons(self, "Tempel ke PDF", "Batal")
        self.root.addWidget(box)

    def result_placements(self) -> tuple[list[FillPlacement], str]:
        auto_sz = self.chk_auto_size.isChecked()
        fixed_sz = float(self.size_spin.value())
        out: list[FillPlacement] = []
        for r, pl in enumerate(self._placements):
            if pl.kind == "unmatched":
                continue
            chk_item = self.table.item(r, 0)
            val_item = self.table.item(r, 4)
            pl.enabled = chk_item is not None and chk_item.checkState() == Qt.Checked
            pl.text = val_item.text() if val_item is not None else pl.text
            if not auto_sz:
                pl.fontsize = fixed_sz
            out.append(pl)
        return out, self.font_box.currentText()

"""Gerar uma imagem do mapa (JPEG/PNG) para fundo de ecrã ou para imprimir."""
from __future__ import annotations

from pathlib import Path

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                             QMessageBox, QPushButton, QVBoxLayout)

from . import mapcore as mc
from .tasks import Task


class PosterDialog(QDialog):
    PREVIEW_W = 440

    def __init__(self, photos, selected_photos=None, subtitle="", parent=None):
        """photos: [Photo] de todas as fotos com localização; selected_photos: o subconjunto selecionado (ou None)."""
        super().__init__(parent)
        self.setWindowTitle("Imagem do mapa")
        self.photos, self.sel_photos = photos, selected_photos
        for proj in ("mercator", "equalearth"):
            mc.basemap(proj).preload_hi()          # costa a 10m pronta quando for precisa
        self._task = None

        form = QFormLayout()
        self.size_box = QComboBox()
        self.size_box.addItems(mc.POSTER_SIZES)
        self.preset = QComboBox()
        self.preset.addItems(list(mc.PRESETS))
        self.preset.setCurrentText(mc.DEFAULT_PRESET)
        self.focus = QComboBox()
        self.focus.addItems(["Todas as fotos", "Zona principal (ignora viagens longínquas)"])
        self.title = QLineEdit("As minhas fotos pelo mundo")
        self.subtitle = QLineEdit(subtitle)
        self.labels = QCheckBox("Nomes dos locais")
        self.labels.setChecked(True)
        self.counts = QCheckBox("Número de fotos em cada bolha")
        self.counts.setChecked(True)
        self.only_sel = QCheckBox("Só as fotos selecionadas")
        self.only_sel.setEnabled(bool(selected_photos))
        for label, w in (("Formato", self.size_box), ("Estilo", self.preset), ("Enquadramento", self.focus),
                         ("Título", self.title), ("Subtítulo", self.subtitle)):
            form.addRow(label, w)
        for c in (self.labels, self.counts, self.only_sel):
            form.addRow("", c)

        self.preview = QLabel(alignment=Qt.AlignCenter)
        self.preview.setFixedWidth(self.PREVIEW_W)
        self.preview.setMinimumHeight(300)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.save_btn = QPushButton("Guardar imagem…")
        self.save_btn.setObjectName("primary")
        self.save_btn.clicked.connect(self._save)
        close = QPushButton("Fechar")
        close.clicked.connect(self.reject)
        btns = QHBoxLayout()
        btns.addWidget(self.status, 1)
        btns.addWidget(close)
        btns.addWidget(self.save_btn)

        left = QVBoxLayout()
        left.addLayout(form)
        left.addStretch(1)
        left.addLayout(btns)
        root = QHBoxLayout(self)
        root.addLayout(left, 1)
        root.addWidget(self.preview)
        self.setMinimumWidth(920)

        self._debounce = QTimer(self, singleShot=True, interval=120)
        self._debounce.timeout.connect(self._update_preview)
        for w in (self.size_box, self.preset, self.focus):
            w.currentIndexChanged.connect(self._changed)
        for w in (self.title, self.subtitle):
            w.textChanged.connect(self._changed)
        for w in (self.labels, self.counts, self.only_sel):
            w.toggled.connect(self._changed)
        self._changed()

    # -- opções ---------------------------------------------------------------------------
    def _spec(self):
        size, dpi = mc.POSTER_SIZES[self.size_box.currentText()]
        photos = self.sel_photos if (self.only_sel.isChecked() and self.sel_photos) else self.photos
        return dict(photos=photos, size=size, preset_name=self.preset.currentText(), title=self.title.text().strip(),
                    subtitle=self.subtitle.text().strip(), focus="principal" if self.focus.currentIndex() else "tudo",
                    counts=self.counts.isChecked(), place_names=self.labels.isChecked(), dpi=dpi)

    def _changed(self, *_):
        self._debounce.start()

    def _update_preview(self):
        spec = self._spec()
        w, h = spec["size"]
        pw = self.PREVIEW_W
        ph = int(pw * h / w)
        small = dict(spec, size=(pw * 2, ph * 2))               # 2x para ficar nítida
        img = mc.render_poster(**small)
        pm = QPixmap.fromImage(img).scaled(pw, ph, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.preview.setPixmap(pm)
        self.preview.setFixedHeight(ph)
        self.status.setText(f"{w}×{h} px · {spec['dpi']} dpi")

    # -- guardar --------------------------------------------------------------------------
    def _save(self):
        path, _ = QFileDialog.getSaveFileName(self, "Guardar imagem", str(Path.home() / "mapa_fotos.jpg"),
                                              "JPEG (*.jpg *.jpeg);;PNG (*.png)")
        if not path:
            return
        if not Path(path).suffix:
            path += ".jpg"
        spec = self._spec()

        def job(_t):
            img = mc.render_poster(**spec)
            ok = img.save(path, "PNG" if path.lower().endswith(".png") else "JPEG", 95)
            if not ok:
                raise RuntimeError("Não consegui gravar a imagem.")
            return path
        self.save_btn.setEnabled(False)
        self.status.setText("A gerar a imagem…")
        t = self._task = Task(job, self)
        t.succeeded.connect(self._saved)
        t.failed.connect(self._failed)
        t.start()

    def _saved(self, path):
        self.save_btn.setEnabled(True)
        self.status.setText(f"Guardada: {path}")

    def _failed(self, msg):
        self.save_btn.setEnabled(True)
        self.status.setText("")
        QMessageBox.warning(self, "Imagem do mapa", msg)

    def done(self, r):
        if self._task and self._task.isRunning():
            self._task.wait(20000)
        super().done(r)

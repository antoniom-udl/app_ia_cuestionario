from __future__ import annotations

import os
import json
from dataclasses import dataclass
from typing import List, Dict, Tuple

from PySide6.QtCore import (
    Qt, QThread, Signal, QUrl, QTimer,
    QPropertyAnimation, QEasingCurve, QPoint, QParallelAnimationGroup
)
from PySide6.QtGui import QPainter, QImage
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QLabel, QPushButton, QTextEdit,
    QHBoxLayout, QStackedLayout, QFileDialog, QListWidget, QListWidgetItem,
    QScrollArea, QButtonGroup, QRadioButton, QFrame, QMessageBox,
    QStackedWidget, QGraphicsOpacityEffect
)
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink

from ai.pdf_reader import leer_pdfs_a_texto
from ai.openrouter_client import preguntar_openrouter


# =======================
# Worker genérico
# =======================
class Worker(QThread):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn = fn
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            result = self.fn(*self.args, **self.kwargs)
            self.finished.emit(result)
        except Exception as e:
            self.failed.emit(str(e))


# =======================
# Video background
# =======================
class VideoBackground(QWidget):
    def __init__(self, video_path: str, parent=None):
        super().__init__(parent)

        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

        self._img: QImage | None = None

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.audio.setVolume(0.0)
        self.player.setAudioOutput(self.audio)

        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self._on_frame)

        self.player.setSource(QUrl.fromLocalFile(video_path))
        self.player.mediaStatusChanged.connect(self._loop_video)
        self.player.play()

    def _loop_video(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self.player.setPosition(0)
            self.player.play()

    def _on_frame(self, frame):
        if frame is None or not frame.isValid():
            return
        img = frame.toImage()
        if img.isNull():
            return
        self._img = img
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), Qt.black)

        if not self._img:
            return

        w, h = self.width(), self.height()
        iw, ih = self._img.width(), self._img.height()
        if iw <= 0 or ih <= 0:
            return

        scale = max(w / iw, h / ih)  # cover
        sw, sh = int(iw * scale), int(ih * scale)
        x, y = (w - sw) // 2, (h - sh) // 2

        painter.drawImage(
            x, y,
            self._img.scaled(sw, sh, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )


# =======================
# Modelo del examen
# =======================
@dataclass
class Question:
    text: str
    options: Dict[str, str]
    correct: str
    explanation: str = ""


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Generador de Exámenes con IA")
        self.resize(1200, 720)

        self.selected_pdfs: List[str] = []
        self.questions: List[Question] = []
        self.answer_groups: List[QButtonGroup] = []

        # holder para evitar que animaciones mueran por GC
        self._last_page_anim: QParallelAnimationGroup | None = None

        # ===== Root + stack de fondo =====
        root = QWidget(self)
        self.setCentralWidget(root)

        root_stack = QStackedLayout(root)
        root_stack.setStackingMode(QStackedLayout.StackAll)

        self.bg = VideoBackground("assets/fondo.mp4", parent=root)
        root_stack.addWidget(self.bg)

        self.overlay = QWidget(root)
        self.overlay.setStyleSheet("background: transparent;")
        root_stack.addWidget(self.overlay)

        QTimer.singleShot(0, self.overlay.raise_)

        overlay_layout = QVBoxLayout(self.overlay)
        overlay_layout.setContentsMargins(26, 22, 26, 22)
        overlay_layout.setSpacing(12)

        title = QLabel("Generador de Exámenes con IA")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color: white; font-size: 28px; font-weight: 900;")
        overlay_layout.addWidget(title)

        card = QWidget()
        card.setStyleSheet("""
            QWidget {
                background: rgba(0,0,0,0.45);
                border-radius: 18px;
                border: 1px solid rgba(255,255,255,0.08);
            }
        """)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(18, 16, 18, 16)
        card_layout.setSpacing(12)
        overlay_layout.addWidget(card, 1)

        self.pages = QStackedWidget()
        self.pages.setStyleSheet("background: transparent;")
        card_layout.addWidget(self.pages, 1)

        self.page_upload = self._build_page_upload()
        self.page_exam = self._build_page_exam()
        self.page_results = self._build_page_results()

        self.pages.addWidget(self.page_upload)
        self.pages.addWidget(self.page_exam)
        self.pages.addWidget(self.page_results)

        self.pages.setCurrentWidget(self.page_upload)

    # ======================
    # Animaciones de páginas
    # ======================
    def _ensure_opacity_effect(self, w: QWidget) -> QGraphicsOpacityEffect:
        eff = w.graphicsEffect()
        if not isinstance(eff, QGraphicsOpacityEffect):
            eff = QGraphicsOpacityEffect(w)
            eff.setOpacity(1.0)
            w.setGraphicsEffect(eff)
        return eff

    def _animate_page_in(self, page: QWidget, duration: int = 260, slide_px: int = 18):
        """
        Fade + slide suave al entrar a una page del QStackedWidget.
        """
        eff = self._ensure_opacity_effect(page)
        eff.setOpacity(0.0)

        fade = QPropertyAnimation(eff, b"opacity", self)
        fade.setDuration(duration)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)

        # slide pequeño
        start_pos = page.pos() + QPoint(slide_px, 0)
        end_pos = page.pos()
        page.move(start_pos)

        slide = QPropertyAnimation(page, b"pos", self)
        slide.setDuration(duration)
        slide.setStartValue(start_pos)
        slide.setEndValue(end_pos)
        slide.setEasingCurve(QEasingCurve.OutCubic)

        group = QParallelAnimationGroup(self)
        group.addAnimation(fade)
        group.addAnimation(slide)

        self._last_page_anim = group
        group.start()

    def _set_page_animated(self, page: QWidget):
        self.pages.setCurrentWidget(page)
        self._animate_page_in(page)

    # ======================
    # PAGE 1: Upload PDFs (SIN preview)
    # ======================
    def _build_page_upload(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(12)

        header = QFrame()
        header.setStyleSheet("""
            QFrame {
                background: rgba(0,0,0,0.30);
                border-radius: 14px;
                border: 1px solid rgba(255,255,255,0.07);
            }
        """)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 12, 14, 12)
        hl.setSpacing(12)

        left = QVBoxLayout()
        t = QLabel("Sube tus PDFs y genera un examen automáticamente")
        t.setStyleSheet("color: white; font-size: 16px; font-weight: 900;")
        d = QLabel("El sistema leerá el contenido y creará 10 preguntas con 4 opciones cada una.")
        d.setStyleSheet("color: rgba(255,255,255,0.70); font-size: 12px;")
        d.setWordWrap(True)
        left.addWidget(t)
        left.addWidget(d)
        hl.addLayout(left, 1)

        self.status = QLabel("Estado: listo.")
        self.status.setStyleSheet("""
            QLabel {
                color: rgba(255,255,255,0.85);
                font-size: 12px;
                padding: 8px 12px;
                border-radius: 12px;
                background: rgba(255,255,255,0.06);
                border: 1px solid rgba(255,255,255,0.08);
            }
        """)
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setMinimumWidth(260)
        hl.addWidget(self.status)

        v.addWidget(header)

        body = QHBoxLayout()
        body.setSpacing(12)

        left_box, left_layout = self._group_box("1) PDFs a evaluar")
        right_box, right_layout = self._group_box("2) Generar examen")

        self.pdf_list = QListWidget()
        self.pdf_list.setStyleSheet(self._list_style())
        self.pdf_list.setMinimumHeight(280)
        left_layout.addWidget(self.pdf_list, 1)

        btns = QHBoxLayout()
        self.btn_add_pdf = QPushButton("Agregar PDFs")
        self.btn_clear_pdf = QPushButton("Limpiar")
        for b in (self.btn_add_pdf, self.btn_clear_pdf):
            b.setFixedHeight(38)
            b.setStyleSheet(self._btn_style())
        btns.addWidget(self.btn_add_pdf)
        btns.addWidget(self.btn_clear_pdf)
        btns.addStretch()
        left_layout.addLayout(btns)

        self.btn_generate = QPushButton("Generar examen")
        self.btn_generate.setFixedHeight(48)
        self.btn_generate.setStyleSheet(self._btn_primary_style())

        hint = QLabel("Puedes subir 1 o varios PDFs.")
        hint.setStyleSheet("color: rgba(255,255,255,0.70); font-size: 12px;")
        hint.setWordWrap(True)

        right_layout.addWidget(self.btn_generate)
        right_layout.addWidget(hint)
        right_layout.addStretch(1)

        body.addWidget(left_box, 3)
        body.addWidget(right_box, 2)
        v.addLayout(body, 1)

        self.btn_add_pdf.clicked.connect(self.add_pdfs)
        self.btn_clear_pdf.clicked.connect(self.clear_pdfs)
        self.btn_generate.clicked.connect(self.generate_exam)

        return page

    # ======================
    # PAGE 2: Exam
    # ======================
    def _build_page_exam(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(12)

        top = QHBoxLayout()
        self.btn_back_upload = QPushButton("Volver")
        self.btn_back_upload.setFixedHeight(36)
        self.btn_back_upload.setStyleSheet(self._btn_style())

        self.exam_title = QLabel("Examen")
        self.exam_title.setAlignment(Qt.AlignCenter)
        self.exam_title.setStyleSheet("color: white; font-size: 16px; font-weight: 800;")

        top.addWidget(self.btn_back_upload)
        top.addWidget(self.exam_title, 1)
        top.addSpacing(10)
        v.addLayout(top)

        self.exam_scroll = QScrollArea()
        self.exam_scroll.setWidgetResizable(True)
        self.exam_scroll.setStyleSheet("""
            QScrollArea { border: none; background: transparent; }
            QScrollBar:vertical { width: 10px; background: rgba(255,255,255,0.06); }
            QScrollBar::handle:vertical { background: rgba(255,255,255,0.16); border-radius: 5px; }
        """)

        self.exam_container = QWidget()
        self.exam_v = QVBoxLayout(self.exam_container)
        self.exam_v.setContentsMargins(0, 0, 0, 0)
        self.exam_v.setSpacing(14)
        self.exam_v.addWidget(self._hint_widget())
        self.exam_v.addStretch()

        self.exam_scroll.setWidget(self.exam_container)
        v.addWidget(self.exam_scroll, 1)

        bottom = QHBoxLayout()
        bottom.addStretch()

        self.btn_finish = QPushButton("Terminar y calificar")
        self.btn_finish.setFixedHeight(44)
        self.btn_finish.setFixedWidth(280)
        self.btn_finish.setStyleSheet(self._btn_primary_style())
        bottom.addWidget(self.btn_finish)

        bottom.addStretch()
        v.addLayout(bottom)

        # ahora con animación al volver
        self.btn_back_upload.clicked.connect(lambda: self._set_page_animated(self.page_upload))
        self.btn_finish.clicked.connect(self.grade_exam)

        return page

    # ======================
    # PAGE 3: Results
    # ======================
    def _build_page_results(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(12)

        top = QHBoxLayout()
        self.btn_back_home = QPushButton("Volver al inicio")
        self.btn_back_home.setFixedHeight(36)
        self.btn_back_home.setStyleSheet(self._btn_style())

        lbl = QLabel("Resultados")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet("color: white; font-size: 16px; font-weight: 900;")

        self.score_box = QFrame()
        self.score_box.setFixedSize(150, 105)
        self.score_box.setStyleSheet("""
            QFrame {
                background: rgba(120,90,255,0.22);
                border: 1px solid rgba(180,160,255,0.28);
                border-radius: 16px;
            }
        """)
        sb = QVBoxLayout(self.score_box)
        sb.setContentsMargins(10, 10, 10, 10)
        sb.setSpacing(2)

        self.score_big = QLabel("0%\n0/10")
        self.score_big.setAlignment(Qt.AlignCenter)
        self.score_big.setStyleSheet("color: white; font-size: 22px; font-weight: 900;")

        self.score_small = QLabel("Puntuación")
        self.score_small.setAlignment(Qt.AlignCenter)
        self.score_small.setStyleSheet("color: rgba(255,255,255,0.80); font-size: 12px; font-weight: 700;")

        sb.addWidget(self.score_small)
        sb.addWidget(self.score_big, 1)

        top.addWidget(self.btn_back_home)
        top.addWidget(lbl, 1)
        top.addWidget(self.score_box)
        v.addLayout(top)

        box, box_layout = self._group_box("Tu calificación y corrección")
        self.results = QTextEdit()
        self.results.setReadOnly(True)
        self.results.setStyleSheet(self._text_style())
        self.results.setMinimumHeight(360)
        box_layout.addWidget(self.results)

        v.addWidget(box, 1)
        self.btn_back_home.clicked.connect(self._go_home_reset)

        return page

    # ========= UI helpers =========
    def _group_box(self, title: str) -> Tuple[QFrame, QVBoxLayout]:
        box = QFrame()
        box.setStyleSheet("""
            QFrame {
                background: rgba(0,0,0,0.35);
                border-radius: 14px;
                border: 1px solid rgba(255,255,255,0.07);
            }
        """)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        label = QLabel(title)
        label.setStyleSheet("color: white; font-size: 14px; font-weight: 800; padding: 10px 12px;")
        layout.addWidget(label)

        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(14, 14, 14, 14)
        inner_layout.setSpacing(10)
        layout.addWidget(inner)

        return box, inner_layout

    def _btn_style(self) -> str:
        return """
            QPushButton {
                border-radius: 12px;
                background: rgba(255,255,255,0.10);
                color: white;
                font-size: 12px;
                font-weight: 700;
                border: 1px solid rgba(255,255,255,0.14);
                padding: 8px 14px;
            }
            QPushButton:hover { background: rgba(255,255,255,0.16); }
            QPushButton:disabled { background: rgba(255,255,255,0.06); color: rgba(255,255,255,0.5); }
        """

    def _btn_primary_style(self) -> str:
        return """
            QPushButton {
                border-radius: 14px;
                background: rgba(120,90,255,0.30);
                color: white;
                font-size: 13px;
                font-weight: 900;
                border: 1px solid rgba(255,255,255,0.14);
                padding: 10px 14px;
            }
            QPushButton:hover { background: rgba(120,90,255,0.42); }
            QPushButton:pressed { background: rgba(120,90,255,0.52); }
            QPushButton:disabled { background: rgba(255,255,255,0.06); color: rgba(255,255,255,0.5); }
        """

    def _text_style(self) -> str:
        return """
            QTextEdit {
                padding: 12px;
                border-radius: 14px;
                background: rgba(0,0,0,0.55);
                color: white;
                font-size: 12px;
                border: 1px solid rgba(255,255,255,0.10);
            }
        """

    def _list_style(self) -> str:
        return """
            QListWidget {
                padding: 10px;
                border-radius: 14px;
                background: rgba(0,0,0,0.55);
                color: white;
                font-size: 12px;
                border: 1px solid rgba(255,255,255,0.10);
            }
            QListWidget::item { padding: 8px; border-radius: 10px; }
            QListWidget::item:selected { background: rgba(120,90,255,0.22); }
        """

    def _hint_widget(self) -> QWidget:
        w = QLabel("Aquí aparecerán las preguntas cuando generes el examen.")
        w.setWordWrap(True)
        w.setStyleSheet("color: rgba(255,255,255,0.75); font-size: 12px; padding: 10px;")
        return w

    # ======================
    # Acciones
    # ======================
    def add_pdfs(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "Selecciona uno o más PDFs", "", "PDF Files (*.pdf)"
        )
        if not files:
            return

        for f in files:
            if f not in self.selected_pdfs:
                self.selected_pdfs.append(f)

        self._refresh_pdf_list()
        self.status.setText(f"Estado: {len(self.selected_pdfs)} PDF(s) cargados.")

    def clear_pdfs(self):
        self.selected_pdfs.clear()
        self._refresh_pdf_list()
        self.status.setText("Estado: lista de PDFs limpia.")
        self._clear_exam_ui()

    def _refresh_pdf_list(self):
        self.pdf_list.clear()
        for path in self.selected_pdfs:
            item = QListWidgetItem(os.path.basename(path))
            item.setToolTip(path)
            self.pdf_list.addItem(item)

    def generate_exam(self):
        if not self.selected_pdfs:
            QMessageBox.information(self, "Falta PDF", "Primero agrega uno o más archivos PDF.")
            return

        self.status.setText("Estado: leyendo PDFs y generando examen con IA...")
        self.btn_generate.setEnabled(False)
        self._clear_exam_ui()

        self.worker = Worker(self._leer_pdfs_y_generar_con_ia)
        self.worker.finished.connect(self._on_exam_ready)
        self.worker.failed.connect(self._on_worker_error)
        self.worker.start()

    # -------- Parser resistente (codefences / truncado) --------
    def _extract_json_array_candidate(self, raw: str) -> str:
        s = raw.strip()
        s = s.replace("```json", "").replace("```JSON", "").replace("```", "").strip()

        start = s.find("[")
        if start != -1:
            s = s[start:].strip()

        end = s.rfind("]")
        if end != -1:
            return s[:end + 1].strip()

        last_obj = s.rfind("}")
        if last_obj != -1:
            repaired = s[:last_obj + 1].rstrip()
            if repaired.endswith(","):
                repaired = repaired[:-1]
            return repaired + "\n]"
        return s

    def _parse_ai_questions(self, raw: str):
        candidate = self._extract_json_array_candidate(raw)
        try:
            data = json.loads(candidate)
        except Exception as e:
            raise Exception(
                "La IA no devolvió JSON válido.\n"
                f"Error JSON: {e}\n\n"
                "Intenté parsear:\n" + candidate[:1400]
            )
        return data

    # ======================
    # IA: prompt por lote (para completar faltantes)
    # ======================
    def _build_questions_prompt(self, contexto: str, n: int, already_texts: List[str]) -> str:
        avoid = "\n".join(f"- {t[:140]}" for t in already_texts[:25])

        return f"""
DEVUELVE SOLO JSON VÁLIDO. NO markdown. NO triple backticks. NO texto extra.
Debes devolver EXACTAMENTE {n} preguntas en un ARREGLO JSON.

Formato EXACTO:
[
  {{
    "text": "...",
    "options": {{"A":"...","B":"...","C":"...","D":"..."}},
    "correct": "A",
    "explanation": "..."
  }}
]

REGLAS ESTRICTAS:
- JSON válido (comillas dobles), sin comentarios, sin trailing commas.
- "text" <= 140 caracteres.
- options A/B/C/D <= 60 caracteres cada una.
- "correct" SOLO "A" / "B" / "C" / "D".
- "explanation" <= 1 línea (<= 120 caracteres).
- Basado ÚNICAMENTE en el texto dado.
- NO inventes datos que no estén en el texto.
- NO repitas preguntas ya generadas.

Preguntas ya generadas (NO repetir):
{avoid if avoid else "- (ninguna)"}

TEXTO:
\"\"\"{contexto}\"\"\"
""".strip()

    def _call_ai_questions_batch(self, contexto: str, n: int, already_texts: List[str]) -> List[Question]:
        prompt = self._build_questions_prompt(contexto=contexto, n=n, already_texts=already_texts)
        raw = preguntar_openrouter(prompt)
        data = self._parse_ai_questions(raw)

        if not isinstance(data, list):
            raise Exception("La IA no devolvió una lista.\nRespuesta:\n" + str(raw)[:1200])

        data = data[:n]

        batch: List[Question] = []
        for item in data:
            if not isinstance(item, dict):
                continue

            text = str(item.get("text", "")).strip()
            options = item.get("options", {})
            correct = str(item.get("correct", "")).strip().upper()
            explanation = str(item.get("explanation", "")).strip()

            if not text:
                continue
            if not isinstance(options, dict):
                continue
            if correct not in ["A", "B", "C", "D"]:
                continue

            for k in ["A", "B", "C", "D"]:
                if k not in options or not str(options[k]).strip():
                    break
            else:
                batch.append(Question(
                    text=text,
                    options={k: str(options[k]).strip() for k in ["A", "B", "C", "D"]},
                    correct=correct,
                    explanation=explanation
                ))

        return batch

    # ======= IA REAL (con reintentos / completar faltantes) =======
    def _leer_pdfs_y_generar_con_ia(self) -> List[Question]:
        texto = leer_pdfs_a_texto(self.selected_pdfs)
        if not texto.strip():
            raise Exception("No pude extraer texto del PDF. (Si es escaneado, no trae texto).")

        contexto = texto[:7500]

        target = 5
        questions: List[Question] = []
        seen = set()

        for attempt in range(1, 5):
            remaining = target - len(questions)
            if remaining <= 0:
                break

            already_texts = [q.text for q in questions]

            try:
                batch = self._call_ai_questions_batch(contexto=contexto, n=remaining, already_texts=already_texts)
            except Exception:
                if attempt < 4:
                    continue
                raise

            for q in batch:
                key = q.text.strip().lower()
                if key in seen:
                    continue
                seen.add(key)
                questions.append(q)

        if len(questions) < target:
            raise Exception(
                f"La IA no devolvió exactamente 5 preguntas (solo {len(questions)}). "
                f"Intenta de nuevo o reduce el tamaño del PDF."
            )

        return questions[:10]

    def _on_exam_ready(self, questions: List[Question]):
        self.questions = questions
        self._build_exam_ui()

        self.status.setText("Estado: examen generado. Pasando a la pantalla de examen...")
        self.btn_generate.setEnabled(True)

        #cambio con animación
        self._set_page_animated(self.page_exam)

    def _on_worker_error(self, msg: str):
        self.status.setText("Estado: error.")
        QMessageBox.critical(self, "Error", f" Error: {msg}")
        self.btn_generate.setEnabled(True)

    def _clear_exam_ui(self):
        while self.exam_v.count():
            item = self.exam_v.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.answer_groups = []
        self.exam_v.addWidget(self._hint_widget())
        self.exam_v.addStretch()

    # ======================
    # EXAM UI (Forms style + opción marcada completa)
    # ======================
    def _build_exam_ui(self):
        self._clear_exam_ui()

        while self.exam_v.count():
            item = self.exam_v.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

        self.answer_groups = []

        for idx, q in enumerate(self.questions, start=1):
            block = QFrame()
            block.setObjectName("qBlock")
            block.setStyleSheet("""
                QFrame#qBlock {
                    background: rgba(0,0,0,0.42);
                    border-radius: 16px;
                    border: 1px solid rgba(255,255,255,0.09);
                }
                QFrame#qBlock:hover {
                    border: 1px solid rgba(180,160,255,0.22);
                    background: rgba(0,0,0,0.46);
                }

                QLabel#qTitle {
                    color: white;
                    font-size: 14px;
                    font-weight: 900;
                }
                QLabel#qMeta {
                    color: rgba(255,255,255,0.60);
                    font-size: 11px;
                }

                /* Opciones tipo tarjeta */
                QRadioButton {
                    color: rgba(255,255,255,0.93);
                    font-size: 12px;
                    padding: 10px 12px;
                    border-radius: 12px;
                    background: rgba(255,255,255,0.03);
                    border: 1px solid rgba(255,255,255,0.08);
                }
                QRadioButton:hover {
                    background: rgba(255,255,255,0.06);
                    border: 1px solid rgba(255,255,255,0.14);
                }

                /* Seleccionada: se pinta completa */
                QRadioButton:checked {
                    background: rgba(120,90,255,0.22);
                    border: 1px solid rgba(170,140,255,0.55);
                }

                /* Radio morado */
                QRadioButton::indicator {
                    width: 16px;
                    height: 16px;
                    border-radius: 8px;
                    border: 2px solid rgba(180,160,255,0.55);
                    background: rgba(0,0,0,0.35);
                }
                QRadioButton::indicator:hover {
                    border: 2px solid rgba(180,160,255,0.85);
                }
                QRadioButton::indicator:checked {
                    border: 2px solid rgba(170,140,255,1.0);
                    background: rgba(120,90,255,0.95);
                }
            """)

            bl = QVBoxLayout(block)
            bl.setContentsMargins(18, 16, 18, 16)
            bl.setSpacing(12)

            header = QHBoxLayout()
            header.setSpacing(10)

            qlbl = QLabel(f"{idx}) {q.text}")
            qlbl.setObjectName("qTitle")
            qlbl.setWordWrap(True)

            meta = QLabel("Selecciona una opción")
            meta.setObjectName("qMeta")
            meta.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

            header.addWidget(qlbl, 1)
            header.addWidget(meta)
            bl.addLayout(header)

            sep = QFrame()
            sep.setFixedHeight(1)
            sep.setStyleSheet("background: rgba(255,255,255,0.08); border: none;")
            bl.addWidget(sep)

            group = QButtonGroup(self)
            group.setExclusive(True)

            for key in ["A", "B", "C", "D"]:
                rb = QRadioButton(f"{key}) {q.options.get(key, '')}")
                group.addButton(rb)
                group.setId(rb, ord(key))
                bl.addWidget(rb)

            self.answer_groups.append(group)
            self.exam_v.addWidget(block)

        self.exam_v.addStretch()

    def grade_exam(self):
        if not self.questions:
            QMessageBox.information(self, "Sin examen", "Primero genera el examen.")
            return

        answers = []
        for group in self.answer_groups:
            checked = group.checkedButton()
            if not checked:
                QMessageBox.information(self, "Faltan respuestas", "Contesta todas las preguntas antes de calificar.")
                return
            answers.append(chr(group.id(checked)))

        correct = 0
        lines = []
        for i, (q, a) in enumerate(zip(self.questions, answers), start=1):
            ok = (a == q.correct)
            if ok:
                correct += 1
            exp = f"\n    {q.explanation}" if q.explanation else ""
            lines.append(f"{i}) Tu respuesta: {a} | Correcta: {q.correct} -> {' Bien' if ok else ' Mal'}{exp}")

        percent = round((correct / len(self.questions)) * 100)
        self.score_big.setText(f"{percent}%\n{correct}/{len(self.questions)}")

        self.results.setPlainText(
            f" Calificación: {correct}/{len(self.questions)} ({percent}%)\n\n" + "\n\n".join(lines)
        )

        #  cambio con animación
        self._set_page_animated(self.page_results)

    def _go_home_reset(self):
        #  cambio con animación
        self._set_page_animated(self.page_upload)

"""Seleção na tela, em dois modos (uma janela por monitor, com a tela congelada):

- "regiao": arraste um retângulo, como na Ferramenta de Captura do Windows.
- "linha":  o OCR encontra as linhas de texto; a linha sob o mouse fica destacada.
            Clique para pegar uma linha, ou arraste para pegar várias. Se você
            arrastar fora de uma linha, vira seleção de região normal.

Esc ou clique direito cancela.
"""
from __future__ import annotations

import re
import threading

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

import ocr

ESCALA_OCR = 1.5   # ampliar a tela antes do OCR: letra pequena (11 px) passa de 5/6 para 6/6 linhas certas


def _cor(css: str, alfa: int | None = None) -> QColor:
    if css.startswith("rgba"):
        r, g, b, a = (int(x) for x in css[5:-1].split(","))
        c = QColor(r, g, b, a)
    else:
        c = QColor(css)
    if alfa is not None:
        c.setAlpha(alfa)
    return c


def _juntar(linhas: list[str]) -> str:
    texto = " ".join(t.strip() for t in linhas)
    return re.sub(r"(\w)- (\w)", r"\1\2", texto)   # junta palavras hifenizadas na quebra de linha


class _Emissor(QObject):
    linhas_prontas = Signal(object)


class _TelaCongelada(QWidget):
    def __init__(self, dono: "Recortador", screen, foto: QPixmap, p: dict, modo: str):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.dono = dono
        self.tela = screen
        self.foto = foto
        self.p = p
        self.modo = modo
        self.ini: QPoint | None = None          # seleção de região
        self.fim: QPoint | None = None
        self.linhas: list[tuple[str, QRect]] | None = None   # None = OCR ainda lendo
        self.hover = -1
        self.sel_ini: int | None = None
        self.sel_fim: int | None = None
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setCursor(Qt.IBeamCursor if modo == "linha" else Qt.CrossCursor)
        self.setGeometry(screen.geometry())
        self.setMouseTracking(True)
        if modo == "linha":
            self._ler_linhas()

    # ------------------------------------------------------------ OCR (modo linha)
    def _ler_linhas(self) -> None:
        img: QImage = self.foto.toImage()      # QImage pode ser usada fora da thread principal
        dpr = self.foto.devicePixelRatio()
        emissor = _Emissor()
        emissor.linhas_prontas.connect(self._receber_linhas)
        self._emissor = emissor                 # mantém vivo até a thread terminar

        def trabalho():
            try:
                escala = ESCALA_OCR
                limite = ocr.dimensao_maxima()
                if limite:
                    escala = min(escala, limite / max(img.width(), img.height()))
                grande = img.scaled(int(img.width() * escala), int(img.height() * escala),
                                    Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                ba = QByteArray()
                buf = QBuffer(ba)
                buf.open(QIODevice.WriteOnly)
                grande.save(buf, "PNG")
                achadas = ocr.linhas(bytes(ba), escala)
                res = [(l.texto, QRect(int(l.caixa[0] / dpr), int(l.caixa[1] / dpr),
                                       max(1, int(l.caixa[2] / dpr)), max(1, int(l.caixa[3] / dpr))))
                       for l in achadas if l.texto.strip()]
            except Exception:  # noqa: BLE001
                res = []
            emissor.linhas_prontas.emit(res)

        threading.Thread(target=trabalho, daemon=True).start()

    def _receber_linhas(self, linhas) -> None:
        self.linhas = linhas
        self.hover = self._linha_em(self.mapFromGlobal(QCursor.pos()))
        self.update()

    def _linha_em(self, pt: QPoint) -> int:
        if not self.linhas:
            return -1
        for i, (_t, r) in enumerate(self.linhas):
            if r.adjusted(-6, -4, 6, 4).contains(pt):
                return i
        return -1

    def _faixa(self) -> list[int]:
        if self.sel_ini is None:
            return [self.hover] if self.hover >= 0 else []
        a, b = sorted((self.sel_ini, self.sel_fim if self.sel_fim is not None else self.sel_ini))
        return list(range(a, b + 1))

    # ------------------------------------------------------------ desenho
    def _ret(self) -> QRect:
        return QRect(self.ini, self.fim).normalized() if self.ini and self.fim else QRect()

    def _comprimido(self, p: QPainter, texto: str) -> None:
        p.setFont(QFont("Segoe UI", 11, QFont.DemiBold))
        w = p.fontMetrics().horizontalAdvance(texto) + 40
        caixa = QRectF((self.width() - w) / 2, 36, w, 40)
        caminho = QPainterPath()
        caminho.addRoundedRect(caixa, 20, 20)
        p.fillPath(caminho, QColor(self.p["primario"]))
        p.setPen(QColor(self.p["primario_txt"]))
        p.drawText(caixa, Qt.AlignCenter, texto)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(self.rect(), self.foto)
        p.fillRect(self.rect(), _cor(self.p["sombra_recorte"]))
        dpr = self.foto.devicePixelRatio()

        def revelar(r: QRect):
            fonte = QRect(int(r.x() * dpr), int(r.y() * dpr), int(r.width() * dpr), int(r.height() * dpr))
            p.drawPixmap(r, self.foto, fonte)

        r = self._ret()
        if not r.isEmpty():
            revelar(r)
            p.setPen(QPen(QColor(self.p["primario"]), 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(r), 6, 6)
            return

        if self.modo == "linha":
            if self.linhas is None:
                self._comprimido(p, "Lendo as linhas da tela…")
                return
            if not self.linhas:
                self._comprimido(p, "Nenhuma linha de texto encontrada  ·  arraste para recortar  ·  Esc cancela")
                return
            # todas as linhas com um contorno discreto: mostra o que dá para selecionar
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(_cor(self.p["primario"], 110), 1))
            for _t, lr in self.linhas:
                revelar(lr.adjusted(-3, -2, 3, 2))
                p.drawRoundedRect(QRectF(lr.adjusted(-3, -2, 3, 2)), 4, 4)
            # linha(s) em destaque
            p.setPen(QPen(QColor(self.p["foco"]), 2.5))
            p.setBrush(_cor(self.p["primario"], 110))
            for i in self._faixa():
                p.drawRoundedRect(QRectF(self.linhas[i][1].adjusted(-5, -3, 5, 3)), 6, 6)
            self._comprimido(p, "Clique numa linha  ·  arraste para várias  ·  Esc cancela")
        else:
            self._comprimido(p, "Arraste para selecionar o trecho   ·   Esc cancela")

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.dono.cancelar()
            return
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position().toPoint()
        if self.modo == "linha" and self.linhas:
            i = self._linha_em(pos)
            if i >= 0:
                self.sel_ini = self.sel_fim = i
                self.update()
                return
        self.ini = self.fim = pos   # fora de uma linha: seleção de região
        self.update()

    def mouseMoveEvent(self, ev):
        pos = ev.position().toPoint()
        if self.ini:
            self.fim = pos
            self.update()
            return
        if self.modo == "linha" and self.linhas:
            i = self._linha_em(pos)
            if self.sel_ini is not None:
                if i >= 0:
                    self.sel_fim = i
            else:
                self.hover = i
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        dpr = self.foto.devicePixelRatio()
        if self.sel_ini is not None and self.linhas:
            faixa = self._faixa()
            textos = [self.linhas[i][0] for i in faixa]
            uniao = self.linhas[faixa[0]][1]
            for i in faixa[1:]:
                uniao = uniao.united(self.linhas[i][1])
            uniao = uniao.adjusted(-6, -4, 6, 4).intersected(self.rect())
            img = self.foto.copy(QRect(int(uniao.x() * dpr), int(uniao.y() * dpr),
                                       int(uniao.width() * dpr), int(uniao.height() * dpr)))
            img.setDevicePixelRatio(1.0)
            self.dono.concluir(img, self.tela, _juntar(textos))
            return
        if not self.ini:
            return
        self.fim = ev.position().toPoint()
        r = self._ret()
        if r.width() < 6 or r.height() < 6:
            self.ini = self.fim = None
            self.update()
            return
        recorte = self.foto.copy(QRect(int(r.x() * dpr), int(r.y() * dpr),
                                       int(r.width() * dpr), int(r.height() * dpr)))
        recorte.setDevicePixelRatio(1.0)
        self.dono.concluir(recorte, self.tela, None)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.dono.cancelar()


class Recortador(QObject):
    # imagem, QScreen onde foi feito, texto (str no modo linha; None no recorte de região)
    recortado = Signal(QPixmap, object, object)
    cancelado = Signal()

    def __init__(self):
        super().__init__()
        self._janelas: list[_TelaCongelada] = []

    @property
    def ativo(self) -> bool:
        return bool(self._janelas)

    def iniciar(self, paleta: dict, modo: str = "regiao") -> None:
        if self._janelas:
            return
        for screen in QGuiApplication.screens():
            foto = screen.grabWindow(0)
            w = _TelaCongelada(self, screen, foto, paleta, modo)
            self._janelas.append(w)
            w.show()
        # dá o foco do teclado à tela onde está o mouse (para o Esc funcionar)
        tela_mouse = QGuiApplication.screenAt(QCursor.pos())
        for w in self._janelas:
            if w.tela is tela_mouse:
                w.activateWindow()
                w.raise_()
                w.setFocus()

    def _fechar(self) -> None:
        for w in self._janelas:
            w.close()
        self._janelas = []

    def concluir(self, img: QPixmap, screen, texto: str | None) -> None:
        self._fechar()
        self.recortado.emit(img, screen, texto)

    def cancelar(self) -> None:
        self._fechar()
        self.cancelado.emit()

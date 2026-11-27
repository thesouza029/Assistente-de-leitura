"""Recorte de tela no estilo da Ferramenta de Captura do Windows.

Congela a tela (uma janela por monitor), escurece tudo e deixa você arrastar um
retângulo. Esc ou clique direito cancela.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget


def _cor(css: str) -> QColor:
    if css.startswith("rgba"):
        r, g, b, a = (int(x) for x in css[5:-1].split(","))
        return QColor(r, g, b, a)
    return QColor(css)


class _TelaCongelada(QWidget):
    def __init__(self, dono: "Recortador", screen, foto: QPixmap, p: dict):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.dono = dono
        self.tela = screen
        self.foto = foto
        self.p = p
        self.ini: QPoint | None = None
        self.fim: QPoint | None = None
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setCursor(Qt.CrossCursor)
        self.setGeometry(screen.geometry())
        self.setMouseTracking(True)

    def _ret(self) -> QRect:
        return QRect(self.ini, self.fim).normalized() if self.ini and self.fim else QRect()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(self.rect(), self.foto)
        p.fillRect(self.rect(), _cor(self.p["sombra_recorte"]))
        r = self._ret()
        if not r.isEmpty():
            dpr = self.foto.devicePixelRatio()
            fonte = QRect(int(r.x() * dpr), int(r.y() * dpr), int(r.width() * dpr), int(r.height() * dpr))
            p.drawPixmap(r, self.foto, fonte)
            p.setPen(QPen(QColor(self.p["primario"]), 2.5))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(r), 6, 6)
        else:
            # dica num "comprimido" arredondado no topo
            p.setFont(QFont("Segoe UI", 11, QFont.DemiBold))
            texto = "Arraste para selecionar o trecho   ·   Esc cancela"
            w = p.fontMetrics().horizontalAdvance(texto) + 40
            caixa = QRectF((self.width() - w) / 2, 36, w, 40)
            caminho = QPainterPath()
            caminho.addRoundedRect(caixa, 20, 20)
            p.fillPath(caminho, QColor(self.p["primario"]))
            p.setPen(QColor(self.p["primario_txt"]))
            p.drawText(caixa, Qt.AlignCenter, texto)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.dono.cancelar()
            return
        self.ini = self.fim = ev.position().toPoint()
        self.update()

    def mouseMoveEvent(self, ev):
        if self.ini:
            self.fim = ev.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or not self.ini:
            return
        self.fim = ev.position().toPoint()
        r = self._ret()
        if r.width() < 6 or r.height() < 6:
            self.ini = self.fim = None
            self.update()
            return
        dpr = self.foto.devicePixelRatio()
        recorte = self.foto.copy(QRect(int(r.x() * dpr), int(r.y() * dpr),
                                       int(r.width() * dpr), int(r.height() * dpr)))
        recorte.setDevicePixelRatio(1.0)
        self.dono.concluir(recorte, self.tela)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.dono.cancelar()


class Recortador(QObject):
    recortado = Signal(QPixmap, object)   # imagem, QScreen onde foi feito
    cancelado = Signal()

    def __init__(self):
        super().__init__()
        self._janelas: list[_TelaCongelada] = []

    @property
    def ativo(self) -> bool:
        return bool(self._janelas)

    def iniciar(self, paleta: dict) -> None:
        if self._janelas:
            return
        for screen in QGuiApplication.screens():
            foto = screen.grabWindow(0)
            w = _TelaCongelada(self, screen, foto, paleta)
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

    def concluir(self, img: QPixmap, screen) -> None:
        self._fechar()
        self.recortado.emit(img, screen)

    def cancelar(self) -> None:
        self._fechar()
        self.cancelado.emit()

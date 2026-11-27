"""Seleção na tela, em dois modos (uma janela por monitor, com a tela congelada):

- "regiao": arraste um retângulo, como na Ferramenta de Captura do Windows.
- "linha":  funciona como selecionar texto com o mouse. O OCR encontra as
            palavras da tela; clique com o botão esquerdo num ponto do texto e
            arraste para a esquerda/direita (ou para outras linhas) para estender
            a seleção, palavra por palavra. Um clique simples pega só a palavra.
            Arrastar fora do texto vira seleção de região normal.

Esc ou clique direito cancela.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

import captura
import ocr

ESCALA_OCR = 1.5   # ampliar a tela antes do OCR: letra pequena (11 px) passa de 5/6 para 6/6 linhas certas


@dataclass
class SelecaoTexto:
    """Resultado do modo linha: texto lido + um recorte por linha (para reler com mais precisão)."""
    texto: str
    segmentos: list[bytes]


@dataclass
class _LinhaTela:
    texto: str
    caixa: QRect
    palavras: list[tuple[str, QRect]]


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
    texto = " ".join(t.strip() for t in linhas if t.strip())
    return re.sub(r"(\w)- (\w)", r"\1\2", texto)   # junta palavras hifenizadas na quebra de linha


def _png(pm: QPixmap) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(ba)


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
        self.linhas: list[_LinhaTela] | None = None   # None = OCR ainda lendo
        self.hover: tuple[int, int] | None = None     # (linha, palavra) sob o mouse
        self.ancora: tuple[int, int] | None = None    # onde o clique começou
        self.foco: tuple[int, int] | None = None      # até onde o arraste chegou
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setCursor(Qt.CrossCursor)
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

        def q(c) -> QRect:
            return QRect(int(c[0] / dpr), int(c[1] / dpr), max(1, int(c[2] / dpr)), max(1, int(c[3] / dpr)))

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
                res = [_LinhaTela(l.texto, q(l.caixa), [(pw.texto, q(pw.caixa)) for pw in l.palavras])
                       for l in ocr.linhas(bytes(ba), escala) if l.texto.strip() and l.palavras]
            except Exception:  # noqa: BLE001
                res = []
            emissor.linhas_prontas.emit(res)

        threading.Thread(target=trabalho, daemon=True).start()

    def _receber_linhas(self, linhas) -> None:
        self.linhas = linhas
        self._atualizar_hover(self.mapFromGlobal(QCursor.pos()))
        self.update()

    def _linha_em(self, pt: QPoint, permitir_fora: bool = False) -> int:
        if not self.linhas:
            return -1
        for i, l in enumerate(self.linhas):
            if l.caixa.adjusted(-6, -4, 6, 4).contains(pt):
                return i
        if not permitir_fora:
            return -1
        # arrastando entre/fora das linhas: usa a linha mais próxima na vertical
        return min(range(len(self.linhas)), key=lambda i: abs(self.linhas[i].caixa.center().y() - pt.y()))

    def _pos_em(self, pt: QPoint, permitir_fora: bool = False) -> tuple[int, int] | None:
        i = self._linha_em(pt, permitir_fora)
        if i < 0:
            return None
        palavras = self.linhas[i].palavras
        for j, (_t, r) in enumerate(palavras):
            if r.left() - 3 <= pt.x() <= r.right() + 3:
                return i, j
        # entre palavras ou além das pontas: a palavra mais próxima na horizontal
        j = min(range(len(palavras)), key=lambda k: min(abs(palavras[k][1].left() - pt.x()),
                                                        abs(palavras[k][1].right() - pt.x())))
        return i, j

    def _selecionadas(self) -> list[tuple[int, list[int]]]:
        """[(linha, [índices das palavras])] do ponto inicial ao final, como num editor de texto."""
        if self.ancora is None:
            return []
        a, b = sorted((self.ancora, self.foco or self.ancora))
        out = []
        for li in range(a[0], b[0] + 1):
            n = len(self.linhas[li].palavras)
            ini = a[1] if li == a[0] else 0
            fim = b[1] if li == b[0] else n - 1
            out.append((li, list(range(ini, fim + 1))))
        return out

    def _atualizar_hover(self, pt: QPoint) -> None:
        self.hover = self._pos_em(pt) if self.linhas else None
        sobre_texto = self.hover is not None or self.ancora is not None
        self.setCursor(Qt.IBeamCursor if sobre_texto else Qt.CrossCursor)

    @staticmethod
    def _uniao(rects: list[QRect]) -> QRect:
        u = QRect(rects[0])
        for r in rects[1:]:
            u = u.united(r)
        return u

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

        if self.modo != "linha":
            self._comprimido(p, "Arraste para selecionar o trecho   ·   Esc cancela")
            return
        if self.linhas is None:
            self._comprimido(p, "Lendo o texto da tela…")
            return
        if not self.linhas:
            self._comprimido(p, "Nenhum texto encontrado  ·  arraste para recortar  ·  Esc cancela")
            return

        # o texto da tela fica aceso (mostra o que dá para selecionar)
        for l in self.linhas:
            revelar(l.caixa.adjusted(-3, -2, 3, 2))

        # seleção, como o destaque de texto de um editor
        p.setPen(Qt.NoPen)
        p.setBrush(_cor(self.p["foco"], 125))
        for li, idx in self._selecionadas():
            if idx:
                u = self._uniao([self.linhas[li].palavras[j][1] for j in idx])
                p.drawRoundedRect(QRectF(u.adjusted(-3, -2, 3, 2)), 4, 4)

        # palavra sob o mouse (antes de clicar)
        if self.ancora is None and self.hover is not None:
            li, j = self.hover
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(self.p["foco"]), 1.5))
            p.drawRoundedRect(QRectF(self.linhas[li].palavras[j][1].adjusted(-3, -2, 3, 2)), 4, 4)

        self._comprimido(p, "Clique e arraste sobre o texto  ·  clique numa palavra traduz só ela  ·  Esc cancela")

    # ------------------------------------------------------------ mouse
    def mousePressEvent(self, ev):
        if ev.button() == Qt.RightButton:
            self.dono.cancelar()
            return
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position().toPoint()
        if self.modo == "linha" and self.linhas:
            alvo = self._pos_em(pos)
            if alvo is not None:
                self.ancora = self.foco = alvo
                self.update()
                return
        self.ini = self.fim = pos   # fora do texto: seleção de região
        self.update()

    def mouseMoveEvent(self, ev):
        pos = ev.position().toPoint()
        if self.ini:
            self.fim = pos
            self.update()
            return
        if self.modo == "linha" and self.linhas:
            if self.ancora is not None:
                novo = self._pos_em(pos, permitir_fora=True)
                if novo is not None and novo != self.foco:
                    self.foco = novo
                    self.update()
            else:
                antes = self.hover
                self._atualizar_hover(pos)
                if self.hover != antes:
                    self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        dpr = self.foto.devicePixelRatio()

        def recortar(r: QRect) -> QPixmap:
            r = r.intersected(self.rect())
            pm = self.foto.copy(QRect(int(r.x() * dpr), int(r.y() * dpr), int(r.width() * dpr), int(r.height() * dpr)))
            pm.setDevicePixelRatio(1.0)
            return pm

        if self.ancora is not None and self.linhas:
            sel = self._selecionadas()
            textos, segmentos, caixas = [], [], []
            for li, idx in sel:
                palavras = self.linhas[li].palavras
                textos.append(" ".join(palavras[j][0] for j in idx))
                caixa = self._uniao([palavras[j][1] for j in idx]).adjusted(-4, -3, 4, 3)
                caixas.append(caixa)
                segmentos.append(_png(recortar(caixa)))
            miniatura = recortar(self._uniao(caixas))
            self.dono.concluir(miniatura, self.tela, SelecaoTexto(_juntar(textos), segmentos))
            return
        if not self.ini:
            return
        self.fim = ev.position().toPoint()
        r = self._ret()
        if r.width() < 6 or r.height() < 6:
            self.ini = self.fim = None
            self.update()
            return
        self.dono.concluir(recortar(r), self.tela, None)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.dono.cancelar()


class Recortador(QObject):
    # imagem, QScreen onde foi feito, SelecaoTexto (modo linha) ou None (recorte de região)
    recortado = Signal(QPixmap, object, object)
    cancelado = Signal()
    falhou = Signal(str)   # não deu para fotografar a tela (ex.: Wayland sem portal)

    def __init__(self):
        super().__init__()
        self._janelas: list[_TelaCongelada] = []

    @property
    def ativo(self) -> bool:
        return bool(self._janelas)

    def iniciar(self, paleta: dict, modo: str = "regiao") -> None:
        if self._janelas:
            return
        telas = QGuiApplication.screens()
        try:
            todas = captura.fotos(telas)
        except Exception as e:  # noqa: BLE001
            self.falhou.emit(str(e))
            return
        for screen in telas:
            foto = todas[screen]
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

    def concluir(self, img: QPixmap, screen, selecao: SelecaoTexto | None) -> None:
        self._fechar()
        self.recortado.emit(img, screen, selecao)

    def cancelar(self) -> None:
        self._fechar()
        self.cancelado.emit()

"""Painel lateral flutuante, com cantos arredondados, perto da borda direita da tela.

Primeiro mostra só a TRADUÇÃO. O botão "Explicar" (Ctrl+E) pede a explicação,
e a caixa de texto aceita perguntas livres sobre o recorte. Enquanto a IA
responde, no lugar do "Explicar" aparece "Cancelar" (Esc).
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

import tema

MARCA_CANCELADO = "\n\n*(cancelado)*"   # * = itálico (no Qt, _texto_ sai sublinhado)

MODOS = [("auto", "Automático"), ("local", "Só local"), ("claude", "Preferir Claude")]
# Modelos locais que dá para escolher no painel: (nome no Ollama, nome curto, tipo, download, dica)
MODELOS = [
    ("qwen3-vl:4b-instruct", "4b", "leve", "3,3 GB",
     "Mais rápida e usa menos memória. Boa para computadores mais fracos."),
    ("qwen3-vl:8b-instruct", "8b", "precisa", "6,2 GB",
     "Erra menos conceitos, mas é mais lenta e precisa de mais memória (ideal: placa de vídeo com 8 GB)."),
]


def info_modelo(modelo: str) -> tuple[str, str, str, str]:
    """(nome curto, tipo, tamanho do download, dica) de um modelo, mesmo fora da lista."""
    for m, curto, tipo, tam, dica in MODELOS:
        if m == modelo:
            return curto, tipo, tam, dica
    return modelo, "", "", modelo
TEMAS = {"sistema": ("Auto", "Tema: igual ao Windows"), "claro": ("Claro", "Tema claro"), "escuro": ("Escuro", "Tema escuro")}


def _curto(atalho: str) -> str:
    """'ctrl+shift+x' -> 'Ctrl+Shift+X' (por extenso: símbolos como ⇧ ficam pequenos demais)."""
    return atalho.title()


def arredondar(pm: QPixmap, raio: int) -> QPixmap:
    out = QPixmap(pm.size())
    out.setDevicePixelRatio(pm.devicePixelRatio())
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    caminho = QPainterPath()
    w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
    caminho.addRoundedRect(QRectF(0, 0, w, h), raio, raio)
    p.setClipPath(caminho)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


class RotuloCurto(QLabel):
    """Rótulo de uma linha que corta o texto com "…" em vez de alargar o painel.

    O texto inteiro aparece na dica (tooltip) quando não cabe.
    """

    def __init__(self, texto: str = "", **kw):
        super().__init__(**kw)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self._cheio = ""
        self.setText(texto)

    def setText(self, texto: str) -> None:  # noqa: N802 (nome do Qt)
        self._cheio = texto
        self._ajustar()

    def text(self) -> str:
        return self._cheio

    def _ajustar(self) -> None:
        curto = self.fontMetrics().elidedText(self._cheio, Qt.ElideRight, max(self.width(), 10))
        super().setText(curto)
        self.setToolTip(self._cheio if curto != self._cheio else "")

    def resizeEvent(self, ev):  # noqa: N802
        super().resizeEvent(ev)
        self._ajustar()

    def changeEvent(self, ev):  # noqa: N802 (a fonte muda com o tema e com Ctrl +/-)
        super().changeEvent(ev)
        if ev.type() in (QEvent.FontChange, QEvent.StyleChange):
            self._ajustar()


class Bloco(QFrame):
    """Cartão arredondado com título e corpo em markdown (texto selecionável)."""

    def __init__(self, tipo: str, titulo: str):
        super().__init__(objectName=f"bloco_{tipo}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(6)
        self.titulo = QLabel(titulo, objectName=f"tit_{tipo}")
        self.titulo.setWordWrap(True)
        lay.addWidget(self.titulo)
        self.corpo = QLabel(objectName="corpo")
        self.corpo.setTextFormat(Qt.MarkdownText)
        self.corpo.setWordWrap(True)
        self.corpo.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.LinksAccessibleByMouse)
        self.corpo.setOpenExternalLinks(True)
        self.corpo.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        lay.addWidget(self.corpo)
        self.extra = QLabel(objectName="chip_contexto")
        self.extra.setWordWrap(True)
        self.extra.hide()
        lay.addWidget(self.extra)
        self.texto = ""

    def set_texto(self, md: str) -> None:
        self.texto = md
        self.corpo.setText(md or "…")


class Painel(QWidget):
    pedirRecorte = Signal()
    pedirLinha = Signal()
    pedirExplicacao = Signal()
    pedirCancelar = Signal()
    pergunta = Signal(str)
    modoMudou = Signal(str)
    modeloMudou = Signal(str)
    temaMudou = Signal(str)
    fonteMudou = Signal(int)
    anexarPdf = Signal()
    removerPdf = Signal()
    usarContextoMudou = Signal(bool)

    def __init__(self, largura: int, atalho: str, atalho_linha: str, modo: str, tema_cfg: str,
                 margem: int = 24, modelo: str = MODELOS[0][0]):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.largura = largura
        self.margem = max(0, margem)   # distância até a borda direita da tela
        self._tela = None
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Explicador")

        externo = QVBoxLayout(self)
        externo.setContentsMargins(0, 10, 10, 10)   # "flutua", afastado da borda da tela
        cartao = QFrame(objectName="cartao")
        externo.addWidget(cartao)
        lay = QVBoxLayout(cartao)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(10)

        # ---- cabeçalho
        cab = QVBoxLayout()
        cab.setSpacing(0)
        topo = QHBoxLayout()
        topo.addWidget(QLabel("Σ  Explicador", objectName="titulo"), 1)
        self.bt_tema = QPushButton(objectName="icone")
        self.bt_tema.clicked.connect(self._ciclar_tema)
        self._tema = tema_cfg
        self._atualizar_bt_tema()
        topo.addWidget(self.bt_tema)
        bt_fechar = QPushButton("×", objectName="fechar")
        bt_fechar.setToolTip("Fechar (Esc)")
        bt_fechar.clicked.connect(self.hide)
        topo.addWidget(bt_fechar)
        cab.addLayout(topo)
        # status numa linha própria, com a largura toda; texto longo demais ganha "…" em vez de alargar o painel
        self.status = RotuloCurto("Pronto", objectName="subtitulo")
        cab.addWidget(self.status)
        lay.addLayout(cab)

        # ---- qual IA usar e qual modelo local
        ias = QHBoxLayout()
        self.cb_modo = QComboBox()
        self.cb_modo.setToolTip("Qual IA usar")
        for k, rot in MODOS:
            self.cb_modo.addItem(rot, k)
        self.cb_modo.setCurrentIndex(max(0, [k for k, _ in MODOS].index(modo)))
        self.cb_modo.currentIndexChanged.connect(lambda i: self.modoMudou.emit(self.cb_modo.itemData(i)))
        ias.addWidget(self.cb_modo, 1)
        self.cb_modelo = QComboBox()
        self.cb_modelo.setToolTip("Modelo da IA local (offline). Use o 4b em computadores mais fracos.")
        self._instalados: set[str] | None = None
        self._preencher_modelos(modelo)
        self.cb_modelo.currentIndexChanged.connect(
            lambda i: i >= 0 and self.modeloMudou.emit(self.cb_modelo.itemData(i)))
        ias.addWidget(self.cb_modelo, 1)
        lay.addLayout(ias)

        # ---- miniatura do recorte
        self.miniatura = QLabel(objectName="miniatura")
        self.miniatura.setAlignment(Qt.AlignCenter)
        self.miniatura.hide()
        lay.addWidget(self.miniatura)

        # ---- respostas (rolagem)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        conteudo = QWidget()
        self.lista = QVBoxLayout(conteudo)
        self.lista.setContentsMargins(0, 0, 4, 0)
        self.lista.setSpacing(10)
        self.lista.addStretch()
        self.area.setWidget(conteudo)
        lay.addWidget(self.area, 1)
        self.vazio = QLabel(f"<b>{atalho.title()}</b>: recorte um trecho da tela<br>"
                            f"<b>{atalho_linha.title()}</b>: selecione texto como com o mouse<br><br>"
                            "A tradução aparece aqui; peça a explicação só se precisar.", objectName="dica")
        self.vazio.setWordWrap(True)
        self.vazio.setAlignment(Qt.AlignCenter)
        self.lista.insertWidget(0, self.vazio)

        # ---- ações
        acoes = QHBoxLayout()
        self.bt_explicar = QPushButton("Explicar   (Ctrl+E)", objectName="primario")
        self.bt_explicar.setToolTip("Gerar a explicação deste trecho")
        self.bt_explicar.clicked.connect(self.pedirExplicacao.emit)
        self.bt_explicar.setEnabled(False)
        acoes.addWidget(self.bt_explicar, 1)
        # aparece no lugar do "Explicar" enquanto a IA responde
        self.bt_cancelar = QPushButton("Cancelar   (Esc)", objectName="cancelar")
        self.bt_cancelar.setToolTip("Parar a resposta agora (a IA para de processar na hora)")
        self.bt_cancelar.clicked.connect(self.pedirCancelar.emit)
        self.bt_cancelar.hide()
        acoes.addWidget(self.bt_cancelar, 1)
        self.bt_copiar = QPushButton("Copiar")
        self.bt_copiar.setToolTip("Copiar a tradução")
        self.bt_copiar.clicked.connect(self._copiar)
        self.bt_copiar.setEnabled(False)
        acoes.addWidget(self.bt_copiar)
        lay.addLayout(acoes)

        self.ed = QLineEdit(placeholderText="Pergunte algo sobre o trecho…  (Enter)")
        self.ed.returnPressed.connect(self._enviar)
        self.ed.setEnabled(False)
        lay.addWidget(self.ed)

        # ---- PDF de contexto (RAG)
        rag = QHBoxLayout()
        self.bt_anexar = QPushButton("Anexar PDF do livro")
        self.bt_anexar.setToolTip("O app passa a pesquisar no PDF para dar contexto às respostas (um pouco mais lento)")
        self.bt_anexar.clicked.connect(self.anexarPdf.emit)
        rag.addWidget(self.bt_anexar, 1)
        self.lb_pdf = QLabel(objectName="chip_contexto")
        self.lb_pdf.hide()
        rag.addWidget(self.lb_pdf, 1)
        self.ck_contexto = QCheckBox("Usar")
        self.ck_contexto.setToolTip("Usar o PDF anexado como contexto")
        self.ck_contexto.toggled.connect(self.usarContextoMudou.emit)
        self.ck_contexto.hide()
        rag.addWidget(self.ck_contexto)
        self.bt_remover_pdf = QPushButton("×", objectName="fechar")
        self.bt_remover_pdf.setToolTip("Remover PDF anexado")
        self.bt_remover_pdf.clicked.connect(self.removerPdf.emit)
        self.bt_remover_pdf.hide()
        rag.addWidget(self.bt_remover_pdf)
        lay.addLayout(rag)

        novos = QHBoxLayout()
        bt_rec = QPushButton(f"Recorte  {_curto(atalho)}")
        bt_rec.setToolTip(f"Recortar uma região da tela ({atalho.title()})")
        bt_rec.clicked.connect(self.pedirRecorte.emit)
        novos.addWidget(bt_rec, 1)
        bt_lin = QPushButton(f"Texto  {_curto(atalho_linha)}")
        bt_lin.setToolTip(f"Selecionar texto da tela como com o mouse ({atalho_linha.title()})")
        bt_lin.clicked.connect(self.pedirLinha.emit)
        novos.addWidget(bt_lin, 1)
        lay.addLayout(novos)
        lay.addWidget(QLabel("Esc cancela ou fecha  ·  Ctrl + / Ctrl − tamanho da letra", objectName="dica"))

        # Foco inicial no seletor de IA (sem isso cairia no botão de tema, com borda de foco ao abrir)
        self.cb_modo.setFocus()

        QShortcut(QKeySequence("Ctrl+E"), self, self._atalho_explicar)
        QShortcut(QKeySequence("Ctrl+="), self, lambda: self.fonteMudou.emit(+1))
        QShortcut(QKeySequence("Ctrl++"), self, lambda: self.fonteMudou.emit(+1))
        QShortcut(QKeySequence("Ctrl+-"), self, lambda: self.fonteMudou.emit(-1))

        self._alvo: Bloco | None = None
        self._traducao: Bloco | None = None
        self._timer = QTimer(self, singleShot=True, interval=50, timeout=self._render)

    # ------------------------------------------------------------ aparência
    def aplicar_tema(self, escuro: bool, fonte: int) -> None:
        self.setStyleSheet(tema.estilo(tema.paleta(escuro), fonte))

    def _atualizar_bt_tema(self):
        icone, dica = TEMAS.get(self._tema, TEMAS["sistema"])
        self.bt_tema.setText(icone)
        self.bt_tema.setToolTip(dica + " (clique para trocar)")

    def _ciclar_tema(self):
        ordem = ["sistema", "claro", "escuro"]
        self._tema = ordem[(ordem.index(self._tema) + 1) % 3] if self._tema in ordem else "sistema"
        self._atualizar_bt_tema()
        self.temaMudou.emit(self._tema)

    # ------------------------------------------------------------ modelo local
    def _preencher_modelos(self, atual: str) -> None:
        """Lista os modelos; os que não estão instalados neste computador aparecem como "baixar"."""
        self.cb_modelo.blockSignals(True)
        self.cb_modelo.clear()
        nomes = [m for m, *_ in MODELOS]
        for m in nomes + ([atual] if atual and atual not in nomes else []):
            curto, tipo, tam, dica = info_modelo(m)
            falta = self._instalados is not None and m not in self._instalados
            if falta:
                texto = f"IA local {curto} (baixar{' ' + tam if tam else ''})"
                dica = f"Não instalada neste computador. Escolha para baixar ({tam or 'tamanho desconhecido'}).\n{dica}"
            else:
                texto = f"IA local {curto}" + (f" ({tipo})" if tipo else "")
            self.cb_modelo.addItem(texto, m)
            self.cb_modelo.setItemData(self.cb_modelo.count() - 1, dica, Qt.ToolTipRole)
        i = self.cb_modelo.findData(atual)
        self.cb_modelo.setCurrentIndex(max(0, i))
        self.cb_modelo.blockSignals(False)

    def set_modelo(self, modelo: str) -> None:
        """Mostra qual modelo está em uso (sem avisar o app de novo)."""
        if self.cb_modelo.findData(modelo) < 0:
            self._preencher_modelos(modelo)
            return
        self.cb_modelo.blockSignals(True)
        self.cb_modelo.setCurrentIndex(self.cb_modelo.findData(modelo))
        self.cb_modelo.blockSignals(False)

    def set_instalados(self, instalados: set[str] | None) -> None:
        self._instalados = instalados
        self._preencher_modelos(self.cb_modelo.currentData())

    def encaixar(self, screen) -> None:
        """Põe o painel à direita da tela, afastado `margem` px da borda."""
        self._tela = screen
        g = screen.availableGeometry()
        largura = min(max(self.largura, self.minimumSizeHint().width()), g.width() - self.margem)
        self.setGeometry(g.right() - self.margem - largura + 1, g.top(), largura, g.height())

    def resizeEvent(self, ev):  # noqa: N802
        # Se o conteúdo obrigar o painel a crescer (letra maior, por exemplo), ele cresce
        # para a esquerda: a borda direita fica sempre no mesmo lugar, dentro da tela.
        super().resizeEvent(ev)
        if self._tela is not None:
            g = self._tela.availableGeometry()
            x = max(g.left(), g.right() - self.margem - self.width() + 1)
            if x != self.x():
                self.move(x, self.y())

    # ------------------------------------------------------------ conteúdo
    def _limpar(self) -> None:
        while self.lista.count() > 1:
            item = self.lista.takeAt(0)
            w = item.widget()
            if w and w is not self.vazio:
                w.deleteLater()
        self.vazio.hide()

    def _adicionar(self, bloco: Bloco) -> Bloco:
        self.lista.insertWidget(self.lista.count() - 1, bloco)
        self._alvo = bloco
        self._rolar_fim()
        return bloco

    def novo(self, img: QPixmap, screen) -> None:
        self.encaixar(screen)
        mini = img.scaled(self.largura - 80, 150, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.miniatura.setPixmap(arredondar(mini, 10))
        self.miniatura.show()
        self._limpar()
        self._traducao = self._adicionar(Bloco("traducao", "Tradução"))
        self._traducao.set_texto("_Traduzindo…_")
        self.status.setText("Analisando…")
        self.ocupado(True)
        self.show()
        self.raise_()
        self.activateWindow()

    def set_contexto(self, texto: str | None) -> None:
        if self._traducao is None:
            return
        if texto:
            self._traducao.extra.setText(texto)
            self._traducao.extra.show()
        else:
            self._traducao.extra.hide()

    def iniciar_explicacao(self) -> None:
        b = self._adicionar(Bloco("explicacao", "Explicação"))
        b.set_texto("_Explicando…_")
        self.bt_explicar.setEnabled(False)
        self.ocupado(True)

    def iniciar_pergunta(self, texto: str) -> None:
        b = self._adicionar(Bloco("pergunta", f"Você: {texto}"))
        b.set_texto("_Pensando…_")
        self.ocupado(True)

    def chunk(self, c: str) -> None:
        if self._alvo is None:
            return
        if not getattr(self._alvo, "_recebeu", False):
            self._alvo._recebeu = True
            self._alvo.texto = ""
        self._alvo.texto += c
        if not self._timer.isActive():
            self._timer.start()

    def _render(self) -> None:
        if self._alvo is not None:
            self._alvo.corpo.setText(self._alvo.texto or "…")
            self._rolar_fim()

    def _rolar_fim(self) -> None:
        sb = self.area.verticalScrollBar()
        if sb.value() >= sb.maximum() - 60:
            QTimer.singleShot(0, lambda: sb.setValue(sb.maximum()))

    def finalizar(self) -> None:
        self._render()
        self.ocupado(False)

    def erro(self, msg: str) -> None:
        if self._alvo is not None:
            self._alvo.texto = (self._alvo.texto if getattr(self._alvo, "_recebeu", False) else "") + \
                f"\n\n**Erro:** {msg}"
            self._alvo._recebeu = True
            self._render()
        self.ocupado(False)

    def cancelado(self) -> None:
        """A resposta em andamento foi cancelada: marca o bloco e libera os botões."""
        self._timer.stop()
        b = self._alvo
        if b is not None:
            if getattr(b, "_recebeu", False):
                b.texto += MARCA_CANCELADO
            else:
                b.texto = "*Cancelado.*"
                if b is self._traducao:
                    self._traducao = None   # não chegou tradução: nada para explicar ou copiar
            b._recebeu = True
            b._cancelado = True
            b.corpo.setText(b.texto)
            self._rolar_fim()
        self.status.setText("Cancelado")
        self.ocupado(False)

    def ocupado(self, sim: bool) -> None:
        foco = QApplication.focusWidget()   # antes de desabilitar (o Qt tira o foco de quem desabilita)
        tem_recorte = self._traducao is not None
        ja_explicou = any(isinstance(w := self.lista.itemAt(i).widget(), Bloco)
                          and w.objectName() == "bloco_explicacao" and not getattr(w, "_cancelado", False)
                          for i in range(self.lista.count()))
        self.bt_explicar.setEnabled(not sim and tem_recorte and not ja_explicou)
        self.ed.setEnabled(not sim and tem_recorte)
        self.bt_copiar.setEnabled(not sim and tem_recorte)
        # "Cancelar" ocupa o lugar do "Explicar" enquanto a IA responde
        if sim:
            self.bt_cancelar.show()
            if foco in (self.ed, self.bt_explicar, self.bt_copiar):
                self.bt_cancelar.setFocus()
            self.bt_explicar.hide()
        else:
            self.bt_explicar.show()
            if foco is self.bt_cancelar and self.ed.isEnabled():
                self.ed.setFocus()   # pronto para a próxima pergunta
            self.bt_cancelar.hide()

    def set_status(self, s: str) -> None:
        self.status.setText(s)

    # ------------------------------------------------------------ PDF (RAG)
    def set_pdf(self, nome: str | None, detalhe: str = "", usar: bool = True) -> None:
        if not nome:
            self.lb_pdf.hide()
            self.ck_contexto.hide()
            self.bt_remover_pdf.hide()
            self.bt_anexar.show()
            return
        self.bt_anexar.hide()
        curto = nome if len(nome) <= 28 else nome[:25] + "…"
        self.lb_pdf.setText(f"PDF: {curto}" + (f"  ·  {detalhe}" if detalhe else ""))
        self.lb_pdf.setToolTip(nome)
        self.lb_pdf.show()
        self.ck_contexto.blockSignals(True)
        self.ck_contexto.setChecked(usar)
        self.ck_contexto.blockSignals(False)
        self.ck_contexto.show()
        self.bt_remover_pdf.show()

    # ------------------------------------------------------------ ações
    def _atalho_explicar(self):
        if self.bt_explicar.isEnabled():
            self.pedirExplicacao.emit()

    def _copiar(self):
        if self._traducao:
            texto = re.sub(r"[*_`#>]", "", self._traducao.texto.replace(MARCA_CANCELADO, "")).strip()
            QGuiApplication.clipboard().setText(texto)
            self.status.setText("Tradução copiada")

    def _enviar(self) -> None:
        t = self.ed.text().strip()
        if t:
            self.ed.clear()
            self.pergunta.emit(t)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            if self.bt_cancelar.isVisible():
                self.pedirCancelar.emit()   # 1º Esc: para a resposta; o próximo fecha o painel
            else:
                self.hide()
            return
        super().keyPressEvent(ev)

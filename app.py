"""Explicador de tela: aperte o atalho, recorte um trecho e leia a tradução no painel.

Fica na bandeja do sistema (perto do relógio). Atalho padrão: Ctrl+Shift+X.
Fluxo: tradução primeiro (rápida) → "Explicar" só quando você pede.
Opcional: anexe o PDF do livro para respostas com o contexto dele (RAG).
"""
from __future__ import annotations

import getpass
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QLockFile, QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QCursor, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox, QSystemTrayIcon

import ocr
import tema
from config import APP_DIR, Config
from hotkey import AtalhoGlobal, motivo_sem_atalho, sessao_wayland
from motores import MotorErro, Roteador
from painel import MODELOS, MODOS, Painel, info_modelo
from rag import IndicePDF
from recorte import Recortador

WINDOWS = sys.platform == "win32"
# Canal para mandar comandos à cópia aberta ("mostrar", "recortar", "texto", "sair").
# No Linux é um arquivo de socket conhecido, que o iniciar.sh usa direto (bem mais rápido).
NOME_SERVIDOR = f"assistente_leitura_{getpass.getuser()}" if WINDOWS else str(APP_DIR / "app.sock")
COMANDOS = ("mostrar", "recortar", "texto", "sair")


class Sinais(QObject):
    chunk = Signal(str)
    info = Signal(str)
    motor = Signal(str)
    contexto = Signal(object)
    feito = Signal(object)
    erro = Signal(str)


class Tarefa(QRunnable):
    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.s = Sinais()
        self.parar = threading.Event()
        self.setAutoDelete(False)

    def run(self):
        try:
            try:
                self.s.feito.emit(self.fn(self.s, self.parar))
            except MotorErro as e:
                self.s.erro.emit(str(e))
            except RuntimeError as e:
                if "deleted" not in str(e):  # app fechando enquanto a tarefa terminava
                    raise
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                self.s.erro.emit(f"{type(e).__name__}: {e}")
        except RuntimeError:
            pass


def icone() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(tema.CLARO["primario"]))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)
    p.setPen(QColor(tema.CLARO["texto"]))
    p.setFont(QFont("Segoe UI", 30, QFont.Bold))
    p.drawText(pm.rect(), Qt.AlignCenter, "Σ")
    p.end()
    return QIcon(pm)


def png_bytes(img: QPixmap) -> bytes:
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


class App(QObject):
    def __init__(self, qapp: QApplication):
        super().__init__()
        self.qapp = qapp
        self.cfg = Config.load()
        self.rot = Roteador(self.cfg)
        self.pool = QThreadPool.globalInstance()
        self._tarefas: set[Tarefa] = set()
        self._atual: Tarefa | None = None      # pedido em andamento (cancelável)
        self._req = 0
        self.indice: IndicePDF | None = None

        self.painel = Painel(self.cfg.largura_painel, self.cfg.atalho, self.cfg.atalho_linha,
                             self.cfg.modo_ia, self.cfg.tema, margem=self.cfg.distancia_borda,
                             modelo=self.cfg.modelo_local)
        self._instalados: set[str] | None = None   # modelos locais já baixados neste computador
        self._baixando: Tarefa | None = None
        self.painel.modeloMudou.connect(self.escolher_modelo_local)
        self.painel.pedirRecorte.connect(self.recortar)
        self.painel.pedirLinha.connect(self.recortar_linha)
        self.painel.pedirExplicacao.connect(self.explicar)
        self.painel.pergunta.connect(self.perguntar)
        self.painel.modoMudou.connect(self.mudar_modo)
        self.painel.temaMudou.connect(self.mudar_tema)
        self.painel.fonteMudou.connect(self.mudar_fonte)
        self.painel.anexarPdf.connect(self.anexar_pdf)
        self.painel.removerPdf.connect(self.remover_pdf)
        self.painel.usarContextoMudou.connect(self.usar_contexto)
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda *_: self.aplicar_tema())
        self.aplicar_tema()

        self.recortador = Recortador()
        self.recortador.recortado.connect(self.ao_recortar)
        self.recortador.cancelado.connect(self._cancelado)
        self.recortador.falhou.connect(self._captura_falhou)
        self._painel_estava_visivel = False

        self.atalho = AtalhoGlobal(self.cfg.atalho, ident=0xA51)
        self.atalho_linha = AtalhoGlobal(self.cfg.atalho_linha, ident=0xA52)
        for a, slot in ((self.atalho, self.recortar), (self.atalho_linha, self.recortar_linha)):
            qapp.installNativeEventFilter(a)
            a.acionado.connect(slot)

        self._bandeja()
        if not QSystemTrayIcon.isSystemTrayAvailable():
            # sem bandeja (ex.: GNOME sem a extensão AppIndicator) não haveria como sair: o × fecha o app
            self.painel.ao_fechar = self.sair
        motivo = motivo_sem_atalho()
        ocupados = [] if motivo else [a.atalho for a in (self.atalho, self.atalho_linha) if not a.registrar()]
        if motivo:
            self.tray.showMessage(
                "Explicador", "Este sistema não deixa o app criar atalhos de teclado"
                + (" (Wayland)" if motivo == "wayland" else f" ({motivo})")
                + ". Use os botões do painel, ou crie atalhos do sistema para "
                "\"iniciar.sh recortar\" e \"iniciar.sh texto\" (veja o README).",
                QSystemTrayIcon.Warning, 8000)
        elif ocupados:
            self.tray.showMessage("Explicador", f"Atalho já em uso por outro programa: {', '.join(ocupados)}. "
                                  "Troque em ~/.assistente_pdf/config.json", QSystemTrayIcon.Warning)
        else:
            self.tray.showMessage("Explicador pronto",
                                  f"{self.cfg.atalho.title()}: recortar um trecho  ·  "
                                  f"{self.cfg.atalho_linha.title()}: selecionar texto",
                                  QSystemTrayIcon.Information, 4000)
        self._rodar(lambda s, parar: self.rot.aquecer())   # deixa os motores prontos
        self._rodar(lambda s, parar: self.rot.local.instalados(), feito=self._ao_ver_instalados)
        # Renova o prazo do modelo local enquanto o app está aberto. Fechou (de qualquer
        # jeito), parou de renovar: o Ollama libera a memória sozinho (motores.MANTER_CARREGADO).
        self._vivo = QTimer(self, interval=120_000, timeout=self._manter_local_vivo)
        self._vivo.start()
        self._encerrado = False
        qapp.aboutToQuit.connect(self._encerrar)
        if self.cfg.pdf_contexto and Path(self.cfg.pdf_contexto).exists():
            self._carregar_indice(self.cfg.pdf_contexto)

        # abrir o app de novo (iniciar.bat / iniciar.sh) manda comandos para esta cópia
        QLocalServer.removeServer(NOME_SERVIDOR)
        self.servidor = QLocalServer(self)
        self.servidor.newConnection.connect(self._nova_conexao)
        self.servidor.listen(NOME_SERVIDOR)
        self.mostrar_painel()   # ao abrir, o painel aparece (não fica só escondido na bandeja)

    def mostrar_painel(self, *_):
        if not self.painel.isVisible():
            self.painel.encaixar(QGuiApplication.screenAt(QCursor.pos()) or self.qapp.primaryScreen())
        self.painel.show()
        self.painel.raise_()
        self.painel.activateWindow()

    def _nova_conexao(self):
        con = self.servidor.nextPendingConnection()
        con.readyRead.connect(lambda: self.comando(bytes(con.readAll()).decode("utf-8", "ignore")))
        con.disconnected.connect(con.deleteLater)

    def comando(self, texto: str):
        """Comandos vindos de fora (iniciar.bat / iniciar.sh, ou atalhos do sistema no Linux)."""
        acoes = {"recortar": self.recortar, "texto": self.recortar_linha, "sair": self.sair}
        acoes.get(texto.strip().lower(), self.mostrar_painel)()

    def _captura_falhou(self, msg: str):
        self.mostrar_painel()
        self.painel.set_status(f"Erro: {msg}")

    # -------------------------------------------------------------- aparência
    def _escuro(self) -> bool:
        if self.cfg.tema == "escuro":
            return True
        if self.cfg.tema == "claro":
            return False
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark

    def aplicar_tema(self):
        self.painel.aplicar_tema(self._escuro(), self.cfg.tamanho_fonte)
        if hasattr(self, "_menu"):
            self._menu.setStyleSheet(tema.estilo(tema.paleta(self._escuro()), 14))

    def mudar_tema(self, t: str):
        self.cfg.tema = t
        self.cfg.save()
        self.aplicar_tema()

    def mudar_fonte(self, delta: int):
        self.cfg.tamanho_fonte = max(11, min(24, self.cfg.tamanho_fonte + delta))
        self.cfg.save()
        self.aplicar_tema()

    # -------------------------------------------------------------- bandeja
    def _bandeja(self):
        self.tray = QSystemTrayIcon(icone(), self.qapp)
        self.tray.setToolTip(f"Explicador — {self.cfg.atalho.title()} para recortar")
        menu = QMenu()
        menu.addAction(QAction(f"Recortar trecho   {self.cfg.atalho.title()}", menu, triggered=self.recortar))
        menu.addAction(QAction(f"Selecionar texto   {self.cfg.atalho_linha.title()}", menu,
                               triggered=self.recortar_linha))
        menu.addAction(QAction("Mostrar painel", menu, triggered=self.mostrar_painel))
        menu.addAction(QAction("Anexar PDF do livro…", menu, triggered=self.anexar_pdf))
        menu.addSeparator()
        grupo = QActionGroup(menu)
        self._acoes_modo = {}
        for k, rot in MODOS:
            a = QAction(rot, menu, checkable=True, checked=(k == self.cfg.modo_ia))
            a.triggered.connect(lambda _=False, k=k: self.mudar_modo(k))
            grupo.addAction(a)
            menu.addAction(a)
            self._acoes_modo[k] = a
        menu.addSeparator()
        sub = menu.addMenu("IA local")
        grupo_mod = QActionGroup(sub)
        self._acoes_modelo = {}
        for modelo, curto, tipo, tam, _dica in MODELOS:
            a = QAction(f"{curto} ({tipo}, {tam})", sub, checkable=True, checked=(modelo == self.cfg.modelo_local))
            a.triggered.connect(lambda _=False, m=modelo: self.escolher_modelo_local(m))
            grupo_mod.addAction(a)
            sub.addAction(a)
            self._acoes_modelo[modelo] = a
        menu.addSeparator()
        menu.addAction(QAction("Sair", menu, triggered=self.sair))
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda r: r == QSystemTrayIcon.Trigger and self.recortar())
        self.tray.show()
        self._menu = menu
        self.aplicar_tema()

    def mudar_modo(self, modo: str):
        self.cfg.modo_ia = modo
        self.cfg.save()
        self._acoes_modo[modo].setChecked(True)
        i = [k for k, _ in MODOS].index(modo)
        if self.painel.cb_modo.currentIndex() != i:
            self.painel.cb_modo.setCurrentIndex(i)
        self._rodar(lambda s, parar: self.rot.aquecer())

    # -------------------------------------------------------------- modelo local (4b / 8b)
    def _ao_ver_instalados(self, instalados):
        self._instalados = instalados
        self.painel.set_instalados(instalados)

    def _mostrar_modelo(self, modelo: str):
        """Marca o modelo em uso no painel e no menu da bandeja."""
        self.painel.set_modelo(modelo)
        if modelo in self._acoes_modelo:
            self._acoes_modelo[modelo].setChecked(True)
        else:
            for a in self._acoes_modelo.values():
                a.setChecked(False)

    def escolher_modelo_local(self, modelo: str):
        """O estudante escolheu um modelo no painel ou na bandeja."""
        if modelo == self.cfg.modelo_local:
            return
        curto = info_modelo(modelo)[0]
        if self._baixando is not None:
            self._mostrar_modelo(self.cfg.modelo_local)
            self.painel.set_status("Espere o download terminar para trocar de modelo")
            return
        instalados = self.rot.local.instalados()   # rápido: pergunta ao Ollama deste computador
        if instalados is not None:
            self._ao_ver_instalados(instalados)
            if modelo not in instalados:
                self._oferecer_download(modelo)
                return
        self.mudar_modelo_local(modelo)
        if instalados is None:
            self.painel.set_status(f"IA local {curto} escolhida, mas o Ollama não está rodando")

    def mudar_modelo_local(self, modelo: str):
        self._mostrar_modelo(modelo)
        if modelo == self.cfg.modelo_local:
            return
        antigo = self.cfg.modelo_local
        self.cfg.modelo_local = modelo
        self.cfg.save()
        curto = info_modelo(modelo)[0]
        carregar = self.cfg.modo_ia != "claude"

        def trocar(_s, _p):
            self.rot.local.descarregar(antigo)   # libera a memória do modelo antigo
            if carregar:
                self.rot.local.pre_carregar()

        self.painel.set_status(f"Carregando a IA local {curto}…" if carregar else f"IA local {curto} escolhida")
        t0 = time.perf_counter()
        self._rodar(trocar, feito=lambda _: carregar and self.painel.set_status(
            f"IA local {curto} pronta ({time.perf_counter() - t0:.0f} s)"))

    def _oferecer_download(self, modelo: str):
        curto, tipo, tam, dica = info_modelo(modelo)
        resp = QMessageBox.question(
            self.painel, "Explicador",
            f"A IA local {curto} ainda não está instalada neste computador.\n\n{dica}\n\n"
            f"Baixar agora? São {tam or 'alguns GB'} e precisa de internet. Você pode continuar "
            "usando o app enquanto baixa; quando terminar, ele passa a usar o modelo novo.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if resp != QMessageBox.Yes:
            self._mostrar_modelo(self.cfg.modelo_local)
            return
        self._baixar(modelo)

    def _baixar(self, modelo: str):
        curto = info_modelo(modelo)[0]
        self._mostrar_modelo(self.cfg.modelo_local)   # continua usando o atual até terminar
        self.painel.set_status(f"Baixando a IA local {curto}…")

        def ok(_):
            self._baixando = None
            self._ao_ver_instalados((self._instalados or set()) | {modelo})
            self.mudar_modelo_local(modelo)

        def falhou(msg):
            self._baixando = None
            self.painel.set_status(f"Não consegui baixar a IA local {curto}: {msg}")

        self._baixando = self._rodar(
            lambda s, parar: self.rot.local.baixar(modelo, s.info.emit, parar.is_set),
            info=lambda m: self.painel.set_status(f"Baixando a IA local {curto}: {m}"),
            feito=ok, erro=falhou)

    # -------------------------------------------------------------- PDF (RAG)
    def anexar_pdf(self):
        inicio = str(Path(self.cfg.pdf_contexto).parent) if self.cfg.pdf_contexto else str(Path.home())
        caminho, _ = QFileDialog.getOpenFileName(self.painel, "Anexar PDF do livro", inicio, "PDF (*.pdf)")
        if caminho:
            self.painel.show()
            self._carregar_indice(caminho)

    def _carregar_indice(self, caminho: str):
        idx = IndicePDF(caminho)
        self.painel.set_pdf(idx.nome, "indexando…", self.cfg.usar_contexto)

        def fn(s, _p):
            idx.construir(progresso=lambda i, n: s.info.emit(f"indexando {i}/{n}"))
            return idx

        def ok(i: IndicePDF):
            self.indice = i
            self.cfg.pdf_contexto = caminho
            self.cfg.save()
            detalhe = f"{i.paginas} págs" if i.tem_texto else "sem texto (escaneado)"
            self.painel.set_pdf(i.nome, detalhe, self.cfg.usar_contexto)

        def falhou(m):
            self.painel.set_pdf(None)
            self.painel.set_status(f"Não consegui ler o PDF: {m}")

        self._rodar(fn, feito=ok, erro=falhou,
                    info=lambda m: self.painel.set_pdf(idx.nome, m, self.cfg.usar_contexto))

    def remover_pdf(self):
        self.indice = None
        self.cfg.pdf_contexto = ""
        self.cfg.save()
        self.painel.set_pdf(None)

    def usar_contexto(self, sim: bool):
        self.cfg.usar_contexto = sim
        self.cfg.save()

    # -------------------------------------------------------------- recorte
    def recortar_linha(self, *_):
        self.recortar("linha")

    def recortar(self, modo: str = "regiao"):
        if self.recortador.ativo:
            return
        modo = modo if modo in ("regiao", "linha") else "regiao"
        p = tema.paleta(self._escuro())
        # esconde o painel para ele não sair na "foto" da tela
        self._painel_estava_visivel = self.painel.isVisible()
        if self._painel_estava_visivel:
            # opacidade 0 some na hora (o hide() do Windows tem animação e sairia na captura)
            self.painel.setWindowOpacity(0.0)
            self.painel.hide()

            def iniciar():
                self.painel.setWindowOpacity(1.0)
                self.recortador.iniciar(p, modo)

            QTimer.singleShot(180, iniciar)
        else:
            self.recortador.iniciar(p, modo)

    def _cancelado(self):
        if self._painel_estava_visivel:
            self.painel.show()

    def _novo_pedido(self) -> int:
        if self._atual is not None:
            self._atual.parar.set()   # cancela a resposta anterior (para de gastar GPU/rede)
        self._req += 1
        return self._req

    def ao_recortar(self, img: QPixmap, screen, selecao=None):
        rid = self._novo_pedido()
        self.painel.novo(img, screen)
        png = png_bytes(img)
        t0 = time.perf_counter()
        marca = {"primeiro": None, "motor": ""}
        usar_rag = bool(self.indice and self.cfg.usar_contexto)
        indice = self.indice

        def fn(s: Sinais, parar):
            # modo linha: relê só o texto selecionado, ampliado (mais preciso); recorte: lê agora
            lido = ocr.ler_selecao(selecao.segmentos, selecao.texto) if selecao is not None else ocr.ler(png)
            ctx_texto = None
            if usar_rag:
                s.info.emit("buscando no PDF…")
                ctx = indice.contexto(lido.texto) if lido.texto.strip() else None
                s.contexto.emit(ctx)
                ctx_texto = ctx.texto if ctx else None
            for c in self.rot.traduzir(png, lido, ctx_texto, s.info.emit, s.motor.emit, parar.is_set):
                if parar.is_set():
                    break
                s.chunk.emit(c)

        def vivo(f):
            return lambda *a: f(*a) if rid == self._req else None

        def on_chunk(c):
            if marca["primeiro"] is None:
                marca["primeiro"] = time.perf_counter() - t0
                self.painel.set_status(f"{marca['motor']} · 1ª palavra em {marca['primeiro']:.1f} s")
            self.painel.chunk(c)

        def on_motor(nome):
            marca["motor"] = nome
            self.painel.set_status(f"{nome} · traduzindo…")

        def on_contexto(ctx):
            if ctx is None:
                self.painel.set_contexto("Nada parecido encontrado no PDF anexado")
            else:
                pags = ", ".join(str(p) for p in ctx.paginas)
                self.painel.set_contexto(f"Contexto do PDF: pág. {ctx.pagina_provavel} (também {pags})"
                                         if len(ctx.paginas) > 1 else f"Contexto do PDF: pág. {ctx.pagina_provavel}")

        def on_feito(_):
            total = time.perf_counter() - t0
            self.painel.set_status(f"{marca['motor']} · tradução em {total:.1f} s")
            self.painel.finalizar()

        self._rodar(fn, chunk=vivo(on_chunk), info=vivo(lambda m: self.painel.set_status(f"{marca['motor']} · {m}")),
                    motor=vivo(on_motor), contexto=vivo(on_contexto), feito=vivo(on_feito),
                    erro=vivo(self.painel.erro), atual=True)

    def _continuar(self, gerar, rotulo: str):
        rid = self._novo_pedido()
        t0 = time.perf_counter()

        def fn(s: Sinais, parar):
            for c in gerar(s, parar):
                if parar.is_set():
                    break
                s.chunk.emit(c)

        def vivo(f):
            return lambda *a: f(*a) if rid == self._req else None

        def on_feito(_):
            nome = self.rot.ultimo.nome if self.rot.ultimo else ""
            self.painel.set_status(f"{nome} · {rotulo} em {time.perf_counter() - t0:.1f} s")
            self.painel.finalizar()

        self._rodar(fn, chunk=vivo(self.painel.chunk), info=vivo(self.painel.set_status),
                    feito=vivo(on_feito), erro=vivo(self.painel.erro), atual=True)

    def explicar(self):
        self.painel.iniciar_explicacao()
        self.painel.set_status("explicando…")
        self._continuar(lambda s, parar: self.rot.explicar(s.info.emit, s.motor.emit, parar.is_set), "explicação")

    def perguntar(self, texto: str):
        self.painel.iniciar_pergunta(texto)
        self.painel.set_status("respondendo…")
        self._continuar(lambda s, parar: self.rot.perguntar(texto, s.info.emit, s.motor.emit, parar.is_set),
                        "resposta")

    # -------------------------------------------------------------- threads
    def _rodar(self, fn, chunk=None, info=None, motor=None, contexto=None, feito=None, erro=None, atual=False):
        t = Tarefa(fn)
        self._tarefas.add(t)
        if atual:
            self._atual = t
        for sinal, slot in ((t.s.chunk, chunk), (t.s.info, info), (t.s.motor, motor),
                            (t.s.contexto, contexto), (t.s.feito, feito)):
            if slot:
                sinal.connect(slot)
        t.s.erro.connect(erro or (lambda m: print("erro:", m)))

        def fim(*_):
            self._tarefas.discard(t)
            if self._atual is t:
                self._atual = None

        t.s.feito.connect(fim)
        t.s.erro.connect(fim)
        self.pool.start(t)
        return t

    def _manter_local_vivo(self):
        if self.cfg.modo_ia != "claude":
            self._rodar(lambda s, parar: self.rot.local.manter_vivo())

    def _encerrar(self):
        """Libera atalhos, fecha o Claude e tira o modelo local da memória (uma vez só)."""
        if self._encerrado:
            return
        self._encerrado = True
        self._vivo.stop()
        for t in (self._atual, self._baixando):
            if t:
                t.parar.set()
        self.atalho.liberar()
        self.atalho_linha.liberar()
        self.rot.encerrar()
        self.tray.hide()

    def sair(self):
        self._encerrar()
        self.qapp.quit()


def _enviar_comando(cmd: str = "mostrar") -> bool:
    """Se já houver uma cópia aberta, manda o comando para ela (ex.: mostrar o painel)."""
    s = QLocalSocket()
    s.connectToServer(NOME_SERVIDOR)
    if not s.waitForConnected(800):
        return False
    s.write(cmd.encode())
    s.flush()
    s.waitForBytesWritten(800)
    s.disconnectFromServer()
    return True


def _fechar_processo(pid: int) -> None:
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass


def main():
    # comando opcional: app.py recortar | texto | sair | mostrar (usado pelos atalhos do sistema)
    cmd = next((a.lower() for a in sys.argv[1:] if a.lower() in COMANDOS), "mostrar")
    if sessao_wayland():
        # No Wayland o app não consegue se posicionar à direita nem ficar por cima das outras
        # janelas; pelo XWayland (xcb) consegue. A foto da tela vem do portal (captura.py).
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")
    qapp = QApplication(sys.argv)
    qapp.setQuitOnLastWindowClosed(False)
    APP_DIR.mkdir(parents=True, exist_ok=True)
    trava = QLockFile(str(APP_DIR / "app.lock"))
    if not trava.tryLock(100):
        if _enviar_comando(cmd):
            return   # a cópia aberta recebeu o comando
        if cmd == "sair":
            return
        # cópia antiga (sem esse recurso) ou travada: oferece fechar e abrir esta
        _ok, pid, _host, _nome = trava.getLockInfo()
        resp = QMessageBox.question(
            None, "Explicador",
            "Já existe outra cópia do Explicador aberta, mas ela não respondeu "
            "(provavelmente uma versão antiga).\n\nFechar a cópia antiga e abrir esta?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if resp != QMessageBox.Yes or not pid:
            return
        _fechar_processo(pid)
        trava.removeStaleLockFile()
        if not trava.tryLock(3000):
            onde = ("pelo Gerenciador de Tarefas (pythonw.exe)" if WINDOWS
                    else "pelo monitor do sistema (processo python com app.py)")
            QMessageBox.warning(None, "Explicador", f"Não consegui fechar a cópia antiga. "
                                f"Feche-a {onde} e tente de novo.")
            return
    elif cmd == "sair":
        return   # não havia cópia aberta para fechar
    app = App(qapp)
    if cmd in ("recortar", "texto"):
        QTimer.singleShot(600, lambda: app.comando(cmd))
    sys.exit(qapp.exec())


if __name__ == "__main__":
    main()

"""Motores de IA e o roteador que alterna entre eles, com foco em velocidade.

Cada motor sabe fazer três coisas na mesma conversa:
  traduzir(recorte)  -> primeira resposta, só a tradução (rápida)
  explicar()         -> só quando o estudante pede
  perguntar(texto)   -> perguntas livres sobre o recorte

- MotorClaude: Claude Code (`claude -p`) no seu plano. Um processo fica sempre
  pré-aquecido, então o recorte é enviado na hora.
- MotorClaudeAPI: SDK oficial `anthropic` (só se `claude_via = "api"`).
- MotorLocal: Ollama na RX 6600, offline. O modelo fica carregado na placa enquanto
  o app está aberto, e sai da memória quando o app fecha.
  Texto comum vai via OCR (rápido); fórmula/gráfico vai como imagem.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable, Iterator

import requests

import ocr
import prompts
from config import Config

Info = Callable[[str], None]


class MotorErro(RuntimeError):
    pass


# ------------------------------------------------------------ internet
class StatusRede:
    """Verifica a internet numa thread, para o recorte nunca esperar por isso."""

    def __init__(self):
        self.online = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            ok = False
            for host in (("api.anthropic.com", 443), ("1.1.1.1", 443)):
                try:
                    with socket.create_connection(host, timeout=2):
                        ok = True
                        break
                except OSError:
                    continue
            self.online = ok
            time.sleep(15)


def _conteudo(png: bytes, lido, contexto: str | None, b64):
    """O que mandar ao Claude: no modo linha (texto já lido e sem fórmula) só o texto,
    que é mais rápido; nos outros casos, a imagem do recorte."""
    if lido is not None and lido.origem == "linha" and not lido.parece_formula and lido.texto.strip():
        return prompts.traduzir_texto(lido.texto, contexto)
    return [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": b64(png).decode("utf-8")}},
        {"type": "text", "text": prompts.traduzir_imagem(contexto)},
    ]


# ------------------------------------------------------------ IA local
# Por quanto tempo o Ollama mantém o modelo na memória sem receber pedidos. Enquanto o
# app está aberto, ele renova esse prazo a cada 2 min (manter_vivo), então o modelo nunca
# sai da placa. Se o app fechar de qualquer outro jeito (travou, Gerenciador de Tarefas),
# o Ollama libera a memória sozinho e o llama-server.exe fecha em até 5 min.
MANTER_CARREGADO = "5m"


class MotorLocal:
    nome = "IA local"

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.conversa: list[dict] = []

    # Opções fixas: mudar num_ctx/num_batch faz o Ollama recarregar o modelo (+10 s).
    def _opcoes(self, num_predict: int, temperatura: float) -> dict:
        return {"num_ctx": self.cfg.contexto_tokens, "num_predict": num_predict, "temperature": temperatura}

    def _post(self, body: dict, stream: bool):
        try:
            r = requests.post(f"{self.cfg.ollama_url}/api/chat", json=body, stream=stream, timeout=(3, 600))
        except requests.ConnectionError as e:
            raise MotorErro("Ollama não está rodando. Abra o Ollama.") from e
        if r.status_code == 404:
            raise MotorErro(f"Modelo não instalado. Rode: ollama pull {self.cfg.modelo_local}")
        if r.status_code >= 400:
            raise MotorErro(f"Erro do Ollama: {r.text[:200]}")
        return r

    def disponivel(self) -> bool:
        try:
            requests.get(f"{self.cfg.ollama_url}/api/tags", timeout=1).raise_for_status()
            return True
        except Exception:
            return False

    def pre_carregar(self) -> None:
        """Carrega o modelo na placa e já deixa o prompt de sistema no cache."""
        try:
            self._post({
                "model": self.cfg.modelo_local, "stream": False, "keep_alive": MANTER_CARREGADO,
                "messages": [{"role": "system", "content": prompts.SYSTEM}, {"role": "user", "content": "ok"}],
                "options": self._opcoes(1, 0),
            }, False)
        except Exception:
            pass
        try:
            ocr.carregar()
        except Exception:
            pass

    def instalados(self) -> set[str] | None:
        """Modelos já baixados neste computador (None se o Ollama não estiver rodando)."""
        try:
            r = requests.get(f"{self.cfg.ollama_url}/api/tags", timeout=2)
            r.raise_for_status()
            return {n for m in r.json().get("models") or [] for n in (m.get("name"), m.get("model")) if n}
        except Exception:
            return None

    def baixar(self, modelo: str, info: Info, cancelado: Callable[[], bool]) -> None:
        """Baixa um modelo pelo Ollama (`ollama pull`), informando o progresso.

        Se o download for interrompido, o Ollama continua de onde parou na próxima vez.
        """
        try:
            r = requests.post(f"{self.cfg.ollama_url}/api/pull", json={"model": modelo, "stream": True},
                              stream=True, timeout=(3, 300))
        except requests.ConnectionError as e:
            raise MotorErro("Ollama não está rodando. Abra o Ollama.") from e
        fases = {"pulling manifest": "começando…", "verifying sha256 digest": "conferindo o arquivo…",
                 "writing manifest": "finalizando…"}
        ultimo = None
        try:
            if r.status_code >= 400:
                raise MotorErro(r.text[:200])
            for line in r.iter_lines():
                if cancelado():
                    raise MotorErro("download interrompido")
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise MotorErro(d["error"])
                status = d.get("status", "")
                if status == "success":
                    return
                total, feito = d.get("total") or 0, d.get("completed") or 0
                if total > 50_000_000:   # a parte grande (os pesos do modelo)
                    msg = f"{feito * 100 // total}% ({feito / 1e9:.1f} de {total / 1e9:.1f} GB)".replace(".", ",")
                else:
                    msg = fases.get(status, ultimo or "começando…")
                if msg != ultimo:
                    info(msg)
                    ultimo = msg
        finally:
            r.close()
        raise MotorErro("o download terminou sem confirmação do Ollama")

    def manter_vivo(self) -> None:
        """Renova o prazo do modelo na memória, só se ele já estiver carregado (não carrega à toa).

        Manda as mesmas opções (num_ctx) dos pedidos normais: opções diferentes fariam o
        Ollama recarregar o modelo.
        """
        try:
            ps = requests.get(f"{self.cfg.ollama_url}/api/ps", timeout=2).json().get("models") or []
            if any(self.cfg.modelo_local in (m.get("name"), m.get("model")) for m in ps):
                requests.post(f"{self.cfg.ollama_url}/api/chat",
                              json={"model": self.cfg.modelo_local, "messages": [],
                                    "keep_alive": MANTER_CARREGADO, "options": self._opcoes(1, 0)},
                              timeout=5)
        except Exception:
            pass

    def descarregar(self, modelo: str | None = None) -> None:
        """Tira o modelo da memória na hora (o llama-server.exe fecha)."""
        try:
            requests.post(f"{self.cfg.ollama_url}/api/chat",
                          json={"model": modelo or self.cfg.modelo_local, "messages": [], "keep_alive": 0},
                          timeout=5)
        except Exception:
            pass

    def _stream(self, num_predict: int, temperatura: float) -> Iterator[str]:
        body = {
            "model": self.cfg.modelo_local,
            "messages": [{"role": "system", "content": prompts.SYSTEM}] + self.conversa,
            "stream": True,
            "keep_alive": MANTER_CARREGADO,
            "options": self._opcoes(num_predict, temperatura),
        }
        r = self._post(body, True)
        partes = []
        try:
            for line in r.iter_lines():
                if not line:
                    continue
                data = json.loads(line)
                if "error" in data:
                    raise MotorErro(f"Erro do Ollama: {data['error']}")
                c = data.get("message", {}).get("content", "")
                if c:
                    partes.append(c)
                    yield c
                if data.get("done"):
                    break
        finally:
            r.close()  # se o pedido for cancelado (novo recorte), o Ollama para de gerar
            self.conversa.append({"role": "assistant", "content": "".join(partes)})

    def traduzir(self, png: bytes, lido: "ocr.ResultadoOCR", contexto: str | None, info: Info) -> Iterator[str]:
        if lido.parece_formula:
            info("fórmula/gráfico: lendo a imagem…")
            msg = {"role": "user", "content": prompts.traduzir_imagem(contexto),
                   "images": [base64.b64encode(png).decode()]}
            limite = 400
        else:
            info("texto: modo rápido")
            msg = {"role": "user", "content": prompts.traduzir_texto(lido.texto, contexto)}
            limite = min(900, len(lido.texto) // 2 + 80)   # a tradução tem ~o tamanho do original
        self.conversa = [msg]
        yield from self._stream(limite, 0)

    def explicar(self, info: Info) -> Iterator[str]:
        self.conversa.append({"role": "user", "content": prompts.EXPLICAR})
        yield from self._stream(self.cfg.max_tokens_resposta, 0.3)

    def perguntar(self, texto: str, info: Info) -> Iterator[str]:
        self.conversa.append({"role": "user", "content": texto})
        yield from self._stream(self.cfg.max_tokens_resposta, 0.3)


# ------------------------------------------------------- Claude (plano)
class MotorClaude:
    """Claude Code com um processo de reserva sempre aberto (sem esperar a inicialização)."""

    nome = "Claude"

    def __init__(self, cfg: Config, rede: StatusRede):
        self.cfg = cfg
        self.rede = rede
        self.exe = shutil.which("claude") or str(
            Path.home() / ".local" / "bin" / ("claude.exe" if os.name == "nt" else "claude"))
        self.pasta = Path(tempfile.gettempdir()) / "assistente_leitura"
        self.pasta.mkdir(exist_ok=True)
        self._reserva: subprocess.Popen | None = None
        self._atual: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def instalado(self) -> bool:
        return Path(self.exe).exists()

    def disponivel(self) -> bool:
        return self.instalado() and self.rede.online

    def _abrir(self) -> subprocess.Popen:
        args = [
            self.exe, "-p",
            "--input-format", "stream-json", "--output-format", "stream-json",
            "--verbose", "--include-partial-messages",
            "--no-session-persistence", "--strict-mcp-config", "--tools", "",
            "--append-system-prompt", prompts.SYSTEM,
        ]
        if self.cfg.claude_modelo_cli:
            args += ["--model", self.cfg.claude_modelo_cli]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.Popen(args, cwd=self.pasta, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", creationflags=flags)

    def aquecer(self) -> None:
        with self._lock:
            if self.instalado() and (self._reserva is None or self._reserva.poll() is not None):
                self._reserva = self._abrir()

    def encerrar(self) -> None:
        for p in (self._reserva, self._atual):
            if p and p.poll() is None:
                p.kill()

    def _enviar(self, proc: subprocess.Popen, content) -> Iterator[str]:
        msg = {"type": "user", "message": {"role": "user", "content": content}}
        try:
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()
        except OSError as e:
            raise MotorErro("O processo do Claude fechou.") from e
        recebeu = False
        for line in proc.stdout:
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            tipo = ev.get("type")
            if tipo == "stream_event":
                e = ev.get("event", {})
                if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    recebeu = True
                    yield e["delta"]["text"]
            elif tipo == "result":
                if ev.get("is_error"):
                    raise MotorErro(f"Claude: {str(ev.get('result') or 'erro')[:200]}")
                if not recebeu and ev.get("result"):
                    yield ev["result"]
                return
        raise MotorErro("O Claude não respondeu (verifique se o Claude Code está logado).")

    def traduzir(self, png: bytes, lido, contexto: str | None, info: Info) -> Iterator[str]:
        with self._lock:
            proc = self._reserva if self._reserva and self._reserva.poll() is None else self._abrir()
            self._reserva = None
            if self._atual and self._atual.poll() is None:
                self._atual.kill()
            self._atual = proc
        try:
            yield from self._enviar(proc, _conteudo(png, lido, contexto, base64.b64encode))
        finally:
            # prepara o próximo processo enquanto você lê a resposta
            threading.Thread(target=self.aquecer, daemon=True).start()

    def _continuar(self, texto: str) -> Iterator[str]:
        if not self._atual or self._atual.poll() is not None:
            raise MotorErro("A conversa com o Claude terminou. Faça um novo recorte.")
        yield from self._enviar(self._atual, texto)

    def explicar(self, info: Info) -> Iterator[str]:
        yield from self._continuar(prompts.EXPLICAR)

    def perguntar(self, texto: str, info: Info) -> Iterator[str]:
        yield from self._continuar(texto)


# ------------------------------------------------------- Claude (API)
class MotorClaudeAPI:
    nome = "Claude (API)"

    def __init__(self, cfg: Config, rede: StatusRede):
        self.cfg = cfg
        self.rede = rede
        self._client = None
        self.conversa: list[dict] = []

    def disponivel(self) -> bool:
        tem = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") \
            or (Path.home() / ".config" / "anthropic").exists()
        return bool(tem) and self.rede.online

    def aquecer(self) -> None:
        pass

    def encerrar(self) -> None:
        pass

    def _stream(self) -> Iterator[str]:
        import anthropic

        if self._client is None:
            self._client = anthropic.Anthropic()
        partes = []
        try:
            with self._client.beta.messages.stream(
                model=self.cfg.claude_modelo_api,
                max_tokens=4000,
                system=prompts.SYSTEM,
                messages=self.conversa,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                for t in stream.text_stream:
                    partes.append(t)
                    yield t
                if stream.get_final_message().stop_reason == "refusal":
                    yield "\n\n_(O Claude recusou responder este recorte.)_"
        except anthropic.AuthenticationError as e:
            raise MotorErro("Chave da API do Claude inválida.") from e
        except anthropic.RateLimitError as e:
            raise MotorErro("Limite da API do Claude atingido.") from e
        except anthropic.APIConnectionError as e:
            raise MotorErro("Sem conexão com a API do Claude.") from e
        except anthropic.APIStatusError as e:
            raise MotorErro(f"Erro da API do Claude ({e.status_code}).") from e
        finally:
            self.conversa.append({"role": "assistant", "content": "".join(partes) or "(sem resposta)"})

    def traduzir(self, png: bytes, lido, contexto: str | None, info: Info) -> Iterator[str]:
        self.conversa = [{"role": "user", "content": _conteudo(png, lido, contexto, base64.standard_b64encode)}]
        yield from self._stream()

    def explicar(self, info: Info) -> Iterator[str]:
        self.conversa.append({"role": "user", "content": prompts.EXPLICAR})
        yield from self._stream()

    def perguntar(self, texto: str, info: Info) -> Iterator[str]:
        self.conversa.append({"role": "user", "content": texto})
        yield from self._stream()


# ------------------------------------------------------------ roteador
class Roteador:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.rede = StatusRede()
        self.local = MotorLocal(cfg)
        self.claude = MotorClaudeAPI(cfg, self.rede) if cfg.claude_via == "api" else MotorClaude(cfg, self.rede)
        self.ultimo = None

    def aquecer(self) -> None:
        """Chamado ao abrir o app: deixa os motores prontos."""
        if self.cfg.modo_ia != "local":
            self.claude.aquecer()
        if self.cfg.modo_ia != "claude":
            self.local.pre_carregar()

    def encerrar(self) -> None:
        self.claude.encerrar()
        self.local.descarregar()

    def ordem(self) -> list:
        if self.cfg.modo_ia == "local":
            return [self.local]
        if self.cfg.modo_ia == "claude":
            return [self.claude, self.local]
        return ([self.claude] if self.claude.disponivel() else []) + [self.local]

    def _tentar(self, motores, fazer, info: Info, on_motor, cancelado) -> Iterator[str]:
        erros = []
        for m in motores:
            if cancelado():
                return
            on_motor(m.nome)
            gen = fazer(m)
            try:
                primeiro = next(gen)
            except StopIteration:
                self.ultimo = m
                return
            except MotorErro as e:
                erros.append(f"{m.nome}: {e}")
                info(f"{m.nome} falhou, tentando o próximo…")
                continue
            self.ultimo = m
            yield primeiro
            yield from gen
            return
        raise MotorErro("Nenhum motor respondeu.\n" + "\n".join(erros))

    def traduzir(self, png, lido, contexto, info, on_motor, cancelado) -> Iterator[str]:
        return self._tentar(self.ordem(), lambda m: m.traduzir(png, lido, contexto, info),
                            info, on_motor, cancelado)

    def explicar(self, info, on_motor, cancelado) -> Iterator[str]:
        motor = self.ultimo or self.ordem()[0]
        return self._tentar([motor], lambda m: m.explicar(info), info, on_motor, cancelado)

    def perguntar(self, texto, info, on_motor, cancelado) -> Iterator[str]:
        motor = self.ultimo or self.ordem()[0]
        return self._tentar([motor], lambda m: m.perguntar(texto, info), info, on_motor, cancelado)

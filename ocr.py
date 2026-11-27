"""OCR offline usado só pelo motor local, para ganhar velocidade.

Ordem de preferência:
1. OCR embutido no Windows (rápido, mantém os espaços entre palavras).
2. Tesseract, no Linux (`sudo apt install tesseract-ocr`): rápido, bom em inglês e
   dá a caixa de cada palavra.
3. RapidOCR (reserva, vem com o app): funciona em qualquer sistema, mas é bem mais
   lento e às vezes junta palavras.

Se o recorte for texto comum, o motor local recebe o texto (resposta em poucos
segundos). Se parecer fórmula ou gráfico, recebe a imagem.
"""
from __future__ import annotations

import asyncio
import re
import shutil
import subprocess
from dataclasses import dataclass

SIMBOLOS = set("=+±×÷∑∏√∫^_|<>≤≥≈∼≠∝∞ΣΠβαεσλμθγδρτφχψωπ∂∈∀∃")

_win = None      # OcrEngine do Windows
_tess = None     # caminho do Tesseract (False = não instalado ou falhou)
_rapid = None    # RapidOCR (reserva)


@dataclass
class ResultadoOCR:
    texto: str
    confianca: float      # 0–1 (o OCR do Windows não informa: usamos 1.0)
    parece_formula: bool
    origem: str = "recorte"   # "recorte" (print de região) ou "linha" (modo linha)


Caixa = tuple[int, int, int, int]   # x, y, largura, altura (pixels da imagem)


@dataclass
class Palavra:
    texto: str
    caixa: Caixa


@dataclass
class Linha:
    texto: str
    caixa: Caixa
    palavras: list[Palavra]


def _escalar(c: Caixa, escala: float) -> Caixa:
    return tuple(int(v / escala) for v in c)


def _palavras_estimadas(texto: str, caixa: Caixa) -> list[Palavra]:
    """RapidOCR só dá a caixa da linha: divide a largura entre as palavras pelo nº de letras."""
    x, y, w, h = caixa
    partes = texto.split()
    total = sum(len(p) for p in partes) + max(0, len(partes) - 1)
    if not partes or total == 0:
        return []
    px = w / total
    out, cursor = [], x
    for p in partes:
        largura = len(p) * px
        out.append(Palavra(p, (int(cursor), y, max(1, int(largura)), h)))
        cursor += largura + px
    return out


def analisar_texto(texto: str, origem: str = "linha") -> ResultadoOCR:
    """Para texto que já veio pronto (modo linha): só decide se parece fórmula."""
    return ResultadoOCR(texto, 1.0, _formula(texto, 1.0), origem)


def carregar() -> None:
    global _win, _rapid
    if _win is None:
        try:
            from winrt.windows.globalization import Language
            from winrt.windows.media.ocr import OcrEngine

            _win = OcrEngine.try_create_from_language(Language("en-US")) \
                or OcrEngine.try_create_from_user_profile_languages()
        except Exception:
            _win = False
    if not _win and not _tesseract():
        _carregar_rapid()


def _carregar_rapid():
    global _rapid
    if _rapid is None:
        from rapidocr_onnxruntime import RapidOCR

        _rapid = RapidOCR()
    return _rapid


# ------------------------------------------------------------------ Tesseract (Linux)
def _tesseract() -> str | None:
    global _tess
    if _tess is None:
        _tess = shutil.which("tesseract") or False
    return _tess or None


def _tsv_tesseract(png: bytes, psm: int) -> tuple[list[Linha], float]:
    """Roda o Tesseract (saída TSV: uma linha por palavra, com caixa e confiança)."""
    r = subprocess.run([_tesseract(), "stdin", "stdout", "-l", "eng", "--psm", str(psm), "tsv"],
                       input=png, capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "ignore")[:300])
    return _ler_tsv(r.stdout.decode("utf-8", "ignore"))


def _ler_tsv(tsv: str) -> tuple[list[Linha], float]:
    # colunas: level page block par line word left top width height conf text (level 5 = palavra)
    grupos: dict[tuple[int, int, int], list[Palavra]] = {}
    confs = []
    for linha in tsv.splitlines()[1:]:
        c = linha.split("\t")
        if len(c) < 12 or c[0] != "5" or not c[11].strip():
            continue
        try:
            caixa = tuple(int(float(v)) for v in c[6:10])
            conf = float(c[10])
        except ValueError:
            continue
        grupos.setdefault((int(c[2]), int(c[3]), int(c[4])), []).append(Palavra(c[11].strip(), caixa))
        confs.append(conf)
    linhas = []
    for chave in sorted(grupos):   # bloco, parágrafo, linha = ordem de leitura
        ps = grupos[chave]
        x0 = min(p.caixa[0] for p in ps)
        y0 = min(p.caixa[1] for p in ps)
        x1 = max(p.caixa[0] + p.caixa[2] for p in ps)
        y1 = max(p.caixa[1] + p.caixa[3] for p in ps)
        linhas.append(Linha(" ".join(p.texto for p in ps), (x0, y0, x1 - x0, y1 - y0), ps))
    # confiança = parte das palavras lidas com segurança (conf ≥ 60 de 100); fórmula lida
    # como texto dá muitas palavras inseguras, e aí o recorte vai como imagem
    return linhas, (sum(c >= 60 for c in confs) / len(confs) if confs else 0.0)


def _falhou_tesseract() -> None:
    """Se o Tesseract der erro (ex.: sem o idioma inglês), passa a usar o RapidOCR."""
    global _tess
    _tess = False
    _carregar_rapid()


async def _ler_windows(png: bytes) -> list[str]:
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png)
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bmp = await decoder.get_software_bitmap_async()
    res = await _win.recognize_async(bmp)
    return [linha.text for linha in res.lines]


def dimensao_maxima() -> int:
    """Maior largura/altura de imagem que o OCR do Windows aceita (0 = sem limite conhecido)."""
    carregar()
    if _win:
        try:
            from winrt.windows.media.ocr import OcrEngine

            return int(OcrEngine.max_image_dimension)
        except Exception:
            return 0
    return 0


async def _linhas_windows(png: bytes) -> list[Linha]:
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(png)
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bmp = await decoder.get_software_bitmap_async()
    res = await _win.recognize_async(bmp)
    linhas = []
    for linha in res.lines:
        palavras = [Palavra(w.text, (int(w.bounding_rect.x), int(w.bounding_rect.y),
                                     int(w.bounding_rect.width), int(w.bounding_rect.height)))
                    for w in linha.words]
        if not palavras:
            continue
        x0 = min(p.caixa[0] for p in palavras)
        y0 = min(p.caixa[1] for p in palavras)
        x1 = max(p.caixa[0] + p.caixa[2] for p in palavras)
        y1 = max(p.caixa[1] + p.caixa[3] for p in palavras)
        linhas.append(Linha(linha.text, (x0, y0, x1 - x0, y1 - y0), palavras))
    return linhas


def linhas(png: bytes, escala: float = 1.0) -> list[Linha]:
    """Todas as linhas de texto da imagem, com a caixa de cada linha e de cada palavra.

    `escala` informa se a imagem foi ampliada antes do OCR (as caixas voltam no
    tamanho original).
    """
    carregar()
    achadas = None
    if _win:
        achadas = asyncio.run(_linhas_windows(png))
    elif _tesseract():
        try:
            achadas = _tsv_tesseract(png, 3)[0]   # psm 3: tela inteira, layout automático
        except Exception:  # noqa: BLE001
            _falhou_tesseract()
    if achadas is None:
        resultado, _ = _rapid(png, use_cls=False)
        achadas = []
        for box, texto, _score in resultado or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            caixa = (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)))
            achadas.append(Linha(texto, caixa, _palavras_estimadas(texto, caixa)))
    if escala != 1.0:
        achadas = [Linha(l.texto, _escalar(l.caixa, escala),
                         [Palavra(p.texto, _escalar(p.caixa, escala)) for p in l.palavras])
                   for l in achadas]
    return achadas


def _ampliar_cinza(png: bytes) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage

    img = QImage.fromData(png).convertToFormat(QImage.Format_Grayscale8)
    img = img.scaled(img.width() * 2, img.height() * 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def ler_selecao(segmentos: list[bytes], texto_reserva: str = "") -> ResultadoOCR:
    """Relê o texto selecionado no modo linha: um recorte por linha da seleção,
    ampliado 2× em tons de cinza.

    Medido com fonte serifada de 15 px (ClearType): o erro caiu de ~8% (OCR da
    tela inteira) para 0–4%, em ~0,01 s por linha. 3× ou 4× pioram.
    """
    partes = []
    try:
        for seg in segmentos:
            partes.append(ler(_ampliar_cinza(seg), ja_ampliada=True).texto.strip())
    except Exception:  # noqa: BLE001
        partes = []
    texto = re.sub(r"(\w)- (\w)", r"\1\2", " ".join(p for p in partes if p))
    # se a releitura perder muito texto (ex.: uma palavra curta demais), fica com o OCR da tela
    if not texto or len(texto) < 0.6 * len(texto_reserva):
        texto = texto_reserva
    return analisar_texto(texto, "linha")


def ler(png: bytes, ja_ampliada: bool = False) -> ResultadoOCR:
    carregar()
    linhas = None
    if _win:
        linhas = asyncio.run(_ler_windows(png))
        confianca = 1.0
    elif _tesseract():
        try:
            # o Tesseract erra muito com letra do tamanho da tela: amplia 2× em cinza
            img = png if ja_ampliada else _ampliar_cinza(png)
            achadas, confianca = _tsv_tesseract(img, 6)   # psm 6: um bloco de texto (o recorte)
            linhas = [l.texto for l in achadas]
        except Exception:  # noqa: BLE001
            _falhou_tesseract()
    if linhas is None:
        resultado, _ = _rapid(png, use_cls=False)
        resultado = sorted(resultado or [], key=lambda r: (round(r[0][0][1] / 12), r[0][0][0]))
        linhas = [r[1] for r in resultado]
        confianca = sum(float(r[2]) for r in resultado) / len(resultado) if resultado else 0.0
    texto = " ".join(linhas)
    texto = re.sub(r"(\w)- (\w)", r"\1\2", texto)          # junta palavras hifenizadas
    return ResultadoOCR(texto, confianca, _formula(texto, confianca))


def _formula(texto: str, confianca: float) -> bool:
    t = texto.strip()
    if len(t) < 2 or confianca < 0.80:
        return True
    tokens = t.split()
    simbolos = sum(c in SIMBOLOS for c in t)
    letras_soltas = sum(1 for w in tokens if len(w) == 1 and w.isalpha() and w.lower() not in ("a", "i"))
    if simbolos >= 2 or simbolos / len(t) > 0.03:
        return True
    if len(tokens) >= 4 and letras_soltas / len(tokens) > 0.2:
        return True
    if re.search(r"\b[A-Za-z]\s*\(\s*[A-Za-z0-9]", t) and re.search(r"[=^]", t):
        return True
    return False

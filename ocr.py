"""OCR offline usado só pelo motor local, para ganhar velocidade.

Usa o OCR embutido no Windows (rápido, mantém os espaços entre palavras). Se ele
não estiver disponível, cai para o RapidOCR.

Se o recorte for texto comum, o motor local recebe o texto (resposta em poucos
segundos). Se parecer fórmula ou gráfico, recebe a imagem.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

SIMBOLOS = set("=+±×÷∑∏√∫^_|<>≤≥≈∼≠∝∞ΣΠβαεσλμθγδρτφχψωπ∂∈∀∃")

_win = None      # OcrEngine do Windows
_rapid = None    # RapidOCR (reserva)


@dataclass
class ResultadoOCR:
    texto: str
    confianca: float      # 0–1 (o OCR do Windows não informa: usamos 1.0)
    parece_formula: bool
    origem: str = "recorte"   # "recorte" (print de região) ou "linha" (modo linha)


@dataclass
class Linha:
    texto: str
    caixa: tuple[int, int, int, int]   # x, y, largura, altura (pixels da imagem)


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
    if not _win and _rapid is None:
        from rapidocr_onnxruntime import RapidOCR

        _rapid = RapidOCR()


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
        rs = [w.bounding_rect for w in linha.words]
        if not rs:
            continue
        x0 = min(r.x for r in rs)
        y0 = min(r.y for r in rs)
        x1 = max(r.x + r.width for r in rs)
        y1 = max(r.y + r.height for r in rs)
        linhas.append(Linha(linha.text, (int(x0), int(y0), int(x1 - x0), int(y1 - y0))))
    return linhas


def linhas(png: bytes, escala: float = 1.0) -> list[Linha]:
    """Todas as linhas de texto da imagem, com a caixa de cada uma (modo linha).

    `escala` informa se a imagem foi ampliada antes do OCR (as caixas voltam no
    tamanho original).
    """
    carregar()
    if _win:
        achadas = asyncio.run(_linhas_windows(png))
    else:
        resultado, _ = _rapid(png, use_cls=False)
        achadas = []
        for box, texto, _score in resultado or []:
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            achadas.append(Linha(texto, (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)),
                                         int(max(ys) - min(ys)))))
    if escala != 1.0:
        achadas = [Linha(l.texto, tuple(int(v / escala) for v in l.caixa)) for l in achadas]
    return achadas


def ler_linha(png: bytes, texto_reserva: str = "") -> ResultadoOCR:
    """Relê só a(s) linha(s) escolhida(s), ampliadas 2× em tons de cinza.

    Medido com fonte serifada de 15 px (ClearType): o erro caiu de ~8% (OCR da
    tela inteira) para 0–4%, em ~0,01 s. 3× ou 4× pioram.
    """
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage

    img = QImage.fromData(png).convertToFormat(QImage.Format_Grayscale8)
    img = img.scaled(img.width() * 2, img.height() * 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    try:
        texto = ler(bytes(ba)).texto.strip()
    except Exception:  # noqa: BLE001
        texto = ""
    return analisar_texto(texto or texto_reserva, "linha")


def ler(png: bytes) -> ResultadoOCR:
    carregar()
    if _win:
        linhas = asyncio.run(_ler_windows(png))
        confianca = 1.0
    else:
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

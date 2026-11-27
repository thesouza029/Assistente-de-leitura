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

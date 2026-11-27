"""RAG: busca no PDF anexado pelo estudante (100% offline, BM25).

O texto de todas as páginas é extraído uma vez e guardado em cache. A cada
recorte, o texto lido pelo OCR vira a consulta: o trecho mais parecido costuma
ser a própria página que você está lendo, e os vizinhos dão o contexto.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

from config import APP_DIR

CACHE_DIR = APP_DIR / "cache"
_PALAVRA = re.compile(r"[a-zA-ZÀ-ÿ0-9]+")
_STOP = set(
    "a an the of and or to in on for is are was were be been by with as at from that this these those "
    "it its we our you your can may which will not but if then than so such into also each".split()
)


def _tokens(texto: str) -> list[str]:
    return [w for w in (t.lower() for t in _PALAVRA.findall(texto)) if w not in _STOP and len(w) > 1]


@dataclass
class Trecho:
    pagina: int      # 1-based, como aparece no leitor de PDF
    texto: str
    score: float


@dataclass
class Contexto:
    texto: str               # bloco pronto para o prompt
    paginas: list[int]       # páginas usadas (para mostrar no painel)
    pagina_provavel: int | None


class IndicePDF:
    def __init__(self, caminho: str):
        self.caminho = caminho
        self.nome = Path(caminho).name
        self.chunks: list[dict] = []
        self.paginas = 0
        self._bm25 = None

    def _arquivo_cache(self) -> Path:
        p = Path(self.caminho)
        chave = f"{p.resolve()}|{p.stat().st_size}|{int(p.stat().st_mtime)}"
        return CACHE_DIR / (hashlib.sha1(chave.encode()).hexdigest() + ".json")

    def construir(self, progresso=None) -> None:
        import pymupdf
        from rank_bm25 import BM25Okapi

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache = self._arquivo_cache()
        if cache.exists():
            dados = json.loads(cache.read_text(encoding="utf-8"))
            self.chunks, self.paginas = dados["chunks"], dados["paginas"]
        else:
            doc = pymupdf.open(self.caminho)
            self.paginas = len(doc)
            chunks: list[dict] = []
            for i, page in enumerate(doc):
                for bloco in page.get_text("blocks"):
                    texto = " ".join(bloco[4].split())
                    if len(texto) < 30:
                        continue
                    if chunks and chunks[-1]["p"] == i + 1 and len(chunks[-1]["t"]) < 700:
                        chunks[-1]["t"] += " " + texto
                    else:
                        chunks.append({"p": i + 1, "t": texto})
                if progresso and i % 20 == 0:
                    progresso(i + 1, self.paginas)
            doc.close()
            self.chunks = chunks
            cache.write_text(json.dumps({"chunks": chunks, "paginas": self.paginas}, ensure_ascii=False),
                             encoding="utf-8")
        corpus = [_tokens(c["t"]) or ["_"] for c in self.chunks]
        self._bm25 = BM25Okapi(corpus) if corpus else None

    @property
    def tem_texto(self) -> bool:
        # PDF escaneado (só imagem) quase não tem texto extraível por página
        return self.paginas > 0 and sum(len(c["t"]) for c in self.chunks) / self.paginas > 80

    def buscar(self, consulta: str, k: int = 5) -> list[tuple[int, float]]:
        if not self._bm25:
            return []
        q = _tokens(consulta)
        if not q:
            return []
        scores = self._bm25.get_scores(q)
        ordem = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:k]
        return [(i, float(scores[i])) for i in ordem if scores[i] > 0]

    def contexto(self, consulta: str, limite_chars: int = 3200) -> Contexto | None:
        achados = self.buscar(consulta)
        if not achados:
            return None
        principal = achados[0][0]
        # o trecho mais parecido + seus vizinhos (contexto da página) + outros usos do termo
        indices: list[int] = []
        for i in (principal - 1, principal, principal + 1, *[a[0] for a in achados[1:]]):
            if 0 <= i < len(self.chunks) and i not in indices:
                indices.append(i)
        partes, paginas, total = [], [], 0
        for i in indices:
            c = self.chunks[i]
            bloco = f"[pág. {c['p']}] {c['t'][:900]}"
            if total + len(bloco) > limite_chars:
                break
            partes.append(bloco)
            total += len(bloco)
            if c["p"] not in paginas:
                paginas.append(c["p"])
        return Contexto("\n\n".join(partes), paginas, self.chunks[principal]["p"])

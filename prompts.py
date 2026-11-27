"""Prompts: curtos de propósito, porque o foco é velocidade.

Fluxo: primeiro só a TRADUÇÃO (rápida). A EXPLICAÇÃO só é gerada quando o
estudante pede, na mesma conversa (o recorte já está no contexto/cache).
"""
from __future__ import annotations

# Mantido sempre idêntico: o Ollama reaproveita o cache deste prefixo entre pedidos.
SYSTEM = """Você ajuda um estudante brasileiro (inglês intermediário, programa em Python) a ler \
livros de estatística e aprendizado de máquina em inglês.
- Responda SEMPRE em português do Brasil.
- Use o sentido técnico em estatística (ex.: "bias" = viés, "power" = poder do teste).
- Matemática em Unicode (β̂, ε, ∑, x̄, σ², ≤), NUNCA LaTeX."""

_TRADUZIR = ("Traduza para o português do Brasil. Responda SOMENTE com a tradução, sem comentários "
             "nem explicações. Se for uma palavra ou termo, dê o termo técnico usado em estatística. "
             "Fórmulas: reescreva em Unicode, sem explicar.")


def _bloco_contexto(contexto: str | None) -> str:
    if not contexto:
        return ""
    return ("TRECHOS DO PDF ANEXADO PELO ESTUDANTE (use para entender o contexto e "
            f"manter os termos coerentes com o livro):\n{contexto}\n\n")


def traduzir_imagem(contexto: str | None = None) -> str:
    return f"{_bloco_contexto(contexto)}A imagem é um recorte que o estudante selecionou na tela. {_TRADUZIR}"


def traduzir_texto(texto: str, contexto: str | None = None) -> str:
    return (f'{_bloco_contexto(contexto)}Trecho selecionado na tela, lido por OCR (pode ter pequenos '
            f'erros de letras; corrija pelo contexto antes de traduzir):\n"""{texto}"""\n\n{_TRADUZIR}')


EXPLICAR = """Agora explique esse mesmo trecho, de forma curta e didática:
**Explicação:** <2 a 4 frases simples sobre o que significa em estatística>
Se houver FÓRMULA, acrescente **Símbolos:** com uma linha por símbolo, no formato
- <símbolo>: <o que significa, em palavras>
Se houver GRÁFICO ou TABELA, explique eixos/colunas e a conclusão principal.
Se houver trechos do PDF anexado, use-os para explicar como o livro usa o conceito."""

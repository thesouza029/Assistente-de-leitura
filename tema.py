"""Temas claro e escuro em tons pastel, com contraste de texto acessível (WCAG AA+).

Todas as combinações texto/fundo usadas aqui têm contraste ≥ 7:1 (nível AAA)
para o texto principal e ≥ 4.5:1 (AA) para textos secundários. Rode
`python tema.py` para conferir os números.
"""
from __future__ import annotations

CLARO = {
    "fundo": "#F6F4FB",        # lavanda muito clara
    "superficie": "#FFFFFF",
    "borda": "#DED8EE",
    "texto": "#1E1B2E",
    "texto2": "#4D4862",
    "traducao_bg": "#DDF3E8",  # menta pastel
    "traducao_tit": "#14573C",
    "explic_bg": "#FCE6D8",    # pêssego pastel
    "explic_tit": "#7A3412",
    "pergunta_bg": "#E4ECFB",  # céu pastel
    "pergunta_tit": "#1F4A8A",
    "contexto_bg": "#F3E8FB",  # lilás pastel
    "contexto_txt": "#5B2C83",
    "primario": "#CBBDF4",     # lavanda pastel (botão principal)
    "primario_hover": "#B9A6EE",
    "primario_txt": "#1E1B2E",
    "secundario": "#ECE8F6",
    "secundario_hover": "#DFD9F0",
    "foco": "#7C63D6",
    "erro": "#861818",         # também o texto do botão Cancelar (≥ 7:1 até no hover)
    "sombra_recorte": "rgba(30,27,46,110)",
}

ESCURO = {
    "fundo": "#1B1A24",
    "superficie": "#252433",
    "borda": "#3A3850",
    "texto": "#F4F2FA",
    "texto2": "#C4C0D8",
    "traducao_bg": "#1F3A2F",
    "traducao_tit": "#A9E8CB",
    "explic_bg": "#3D2A22",
    "explic_tit": "#F8C9AE",
    "pergunta_bg": "#22304A",
    "pergunta_tit": "#B6D2F8",
    "contexto_bg": "#33264A",
    "contexto_txt": "#DCC6F5",
    "primario": "#CBBDF4",
    "primario_hover": "#DACFF8",
    "primario_txt": "#1B1A24",
    "secundario": "#302E42",
    "secundario_hover": "#3B3952",
    "foco": "#B9A7F2",
    "erro": "#FFC2BA",
    "sombra_recorte": "rgba(0,0,0,130)",
}


def paleta(escuro: bool) -> dict:
    return ESCURO if escuro else CLARO


def estilo(p: dict, fonte: int) -> str:
    return f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif; font-size: {fonte}px; color: {p['texto']}; }}
#cartao {{ background: {p['fundo']}; border: 1px solid {p['borda']}; border-radius: 20px; }}
#titulo {{ font-size: {fonte + 2}px; font-weight: 700; }}
#subtitulo, #dica {{ color: {p['texto2']}; font-size: {fonte - 2}px; }}
#miniatura {{ background: {p['superficie']}; border: 1px solid {p['borda']}; border-radius: 14px; padding: 6px; }}

QFrame#bloco_traducao {{ background: {p['traducao_bg']}; border-radius: 16px; }}
QFrame#bloco_explicacao {{ background: {p['explic_bg']}; border-radius: 16px; }}
QFrame#bloco_pergunta {{ background: {p['pergunta_bg']}; border-radius: 16px; }}
QLabel#tit_traducao {{ color: {p['traducao_tit']}; font-weight: 700; font-size: {fonte - 1}px; }}
QLabel#tit_explicacao {{ color: {p['explic_tit']}; font-weight: 700; font-size: {fonte - 1}px; }}
QLabel#tit_pergunta {{ color: {p['pergunta_tit']}; font-weight: 700; font-size: {fonte - 1}px; }}
QLabel#corpo {{ background: transparent; line-height: 140%; }}
QLabel#chip_contexto {{ background: {p['contexto_bg']}; color: {p['contexto_txt']};
    border-radius: 11px; padding: 4px 10px; font-size: {fonte - 2}px; }}
QLabel#erro {{ color: {p['erro']}; }}

QPushButton {{ background: {p['secundario']}; border: 2px solid transparent; border-radius: 12px; padding: 6px 12px; }}
QPushButton:hover {{ background: {p['secundario_hover']}; }}
QPushButton:disabled {{ color: {p['texto2']}; }}
QPushButton:focus {{ outline: none; border: 2px solid {p['foco']}; }}
QPushButton#primario {{ background: {p['primario']}; color: {p['primario_txt']}; font-weight: 600; }}
QPushButton#primario:hover {{ background: {p['primario_hover']}; }}
QPushButton#primario:disabled {{ background: {p['secundario']}; color: {p['texto2']}; }}
QPushButton#cancelar {{ color: {p['erro']}; font-weight: 600; }}
QPushButton#icone {{ background: transparent; border-radius: 10px; padding: 2px 6px; font-size: {fonte + 1}px; }}
QPushButton#icone:hover {{ background: {p['secundario']}; }}
QPushButton#fechar {{ background: transparent; border-radius: 10px; padding: 0px 9px; font-size: {fonte + 9}px; }}
QPushButton#fechar:hover {{ background: {p['secundario']}; }}

QLineEdit {{ background: {p['superficie']}; border: 1px solid {p['borda']}; border-radius: 14px; padding: 9px 12px; }}
QLineEdit:focus {{ border: 2px solid {p['foco']}; }}
QComboBox {{ background: {p['secundario']}; border: none; border-radius: 11px; padding: 5px 10px; }}
QComboBox:hover {{ background: {p['secundario_hover']}; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {p['superficie']}; border: 1px solid {p['borda']};
    selection-background-color: {p['primario']}; selection-color: {p['primario_txt']}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 6px; border: 2px solid {p['foco']}; background: {p['superficie']}; }}
QCheckBox::indicator:checked {{ background: {p['foco']}; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: {p['borda']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {p['texto2']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QMenu {{ background: {p['superficie']}; border: 1px solid {p['borda']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p['primario']}; color: {p['primario_txt']}; }}
QToolTip {{ background: {p['superficie']}; color: {p['texto']}; border: 1px solid {p['borda']}; }}
"""


# --------------------------------------------------------------- contraste
def _lum(hex_cor: str) -> float:
    h = hex_cor.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda c: c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4  # noqa: E731
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def contraste(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PARES = [
    ("texto", "fundo"), ("texto", "superficie"), ("texto2", "fundo"), ("texto2", "superficie"),
    ("texto", "traducao_bg"), ("traducao_tit", "traducao_bg"),
    ("texto", "explic_bg"), ("explic_tit", "explic_bg"),
    ("texto", "pergunta_bg"), ("pergunta_tit", "pergunta_bg"),
    ("contexto_txt", "contexto_bg"), ("primario_txt", "primario"), ("primario_txt", "primario_hover"),
    ("texto", "secundario"), ("texto2", "secundario"), ("erro", "fundo"),
    ("erro", "secundario"), ("erro", "secundario_hover"),   # botão Cancelar
]

if __name__ == "__main__":
    for nome, p in (("CLARO", CLARO), ("ESCURO", ESCURO)):
        print(nome)
        for a, b in PARES:
            c = contraste(p[a], p[b])
            nivel = "AAA" if c >= 7 else "AA" if c >= 4.5 else "FALHA"
            print(f"  {a:>13} sobre {b:<15} {c:5.1f}:1  {nivel}")

"""Configurações, salvas em ~/.assistente_pdf/config.json (pode editar à mão)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

APP_DIR = Path.home() / ".assistente_pdf"
CONFIG_FILE = APP_DIR / "config.json"


@dataclass
class Config:
    # Atalhos globais. Ex.: "ctrl+shift+x", "alt+q", "ctrl+shift+f1"
    atalho: str = "ctrl+shift+x"          # recortar uma região da tela (print)
    atalho_linha: str = "ctrl+shift+l"    # selecionar linha(s) de texto (OCR destaca as linhas)

    # "auto"   -> Claude quando há internet, senão IA local
    # "local"  -> sempre IA local (grátis, offline)
    # "claude" -> sempre Claude (cai para a local se falhar)
    modo_ia: str = "auto"

    # IA local (Ollama). "instruct" responde direto, sem "pensar". Medido na RX 6600:
    #   4b: tradução de fórmula ~6 s, de texto <1 s (padrão)
    #   8b: tradução de fórmula ~35 s, de texto ~2 s (erra menos conceitos)
    ollama_url: str = "http://127.0.0.1:11434"
    modelo_local: str = "qwen3-vl:4b-instruct"
    contexto_tokens: int = 4096       # fixo: mudar faz o Ollama recarregar o modelo
    max_tokens_resposta: int = 700

    # Claude
    # "cli": Claude Code instalado (`claude -p`), usa seu plano/assinatura
    # "api": SDK oficial com ANTHROPIC_API_KEY (cobrado por uso)
    claude_via: str = "cli"
    claude_modelo_cli: str = ""       # vazio = modelo padrão do seu plano
    claude_modelo_api: str = "claude-opus-5-5"

    # RAG: PDF anexado para dar contexto às respostas
    pdf_contexto: str = ""
    usar_contexto: bool = True

    # Aparência
    tema: str = "sistema"             # "sistema", "claro" ou "escuro"
    tamanho_fonte: int = 15
    largura_painel: int = 460
    distancia_borda: int = 24         # espaço entre o painel e a borda direita da tela (px)

    @classmethod
    def load(cls) -> "Config":
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
            except Exception:
                pass
        cfg = cls()
        cfg.save()
        return cfg

    def save(self) -> None:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8")

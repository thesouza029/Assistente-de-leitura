#!/usr/bin/env bash
# Abre o Explicador no Linux (é o "iniciar.bat" do Linux).
#
# Uso:
#   ./iniciar.sh            abre o app (se já estiver aberto, mostra o painel)
#   ./iniciar.sh recortar   recorte de uma região da tela  (para um atalho do sistema)
#   ./iniciar.sh texto      seleção de texto com o mouse    (para um atalho do sistema)
#   ./iniciar.sh sair       fecha o app e tira o modelo local da memória
#
# Na primeira vez, cria o ambiente Python em ~/.assistente_pdf/venv e instala as
# dependências (alguns minutos). Depois, abre na hora.
set -u

DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APPDIR="$HOME/.assistente_pdf"
VENV="$APPDIR/venv"
SOCK="$APPDIR/app.sock"
CMD="${1:-mostrar}"

case "$CMD" in
  mostrar|recortar|texto|sair) ;;
  -h|--help|ajuda) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "Comando desconhecido: $CMD (use: recortar, texto, sair)"; exit 1 ;;
esac

# 1) Já está aberto? Manda o comando direto pelo socket (rápido: não carrega o Qt).
ENVIAR='import socket,sys
s=socket.socket(socket.AF_UNIX); s.settimeout(1); s.connect(sys.argv[1]); s.sendall(sys.argv[2].encode()); s.close()'
if [ -S "$SOCK" ] && command -v python3 >/dev/null 2>&1 \
   && python3 -c "$ENVIAR" "$SOCK" "$CMD" 2>/dev/null; then
  exit 0
fi
[ "$CMD" = "sair" ] && exit 0   # não estava aberto

# 2) Python 3.10 ou mais novo (o 3.12 é o mais testado)
PY=""
for p in python3.12 python3.11 python3.10 python3.13 python3; do
  if command -v "$p" >/dev/null 2>&1 \
     && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    PY="$p"; break
  fi
done
if [ -z "$PY" ]; then
  echo "Preciso do Python 3.10 ou mais novo."
  echo "  Ubuntu/Mint/Debian: sudo apt install python3 python3-venv"
  echo "  Fedora:             sudo dnf install python3"
  exit 1
fi

# 3) Ambiente Python do app (criado uma vez; reinstala se o requirements.txt mudar)
mkdir -p "$APPDIR"
if [ ! -x "$VENV/bin/python" ]; then
  echo "Criando o ambiente Python pela primeira vez (pode levar alguns minutos)..."
  if ! "$PY" -m venv "$VENV"; then
    rm -rf "$VENV"
    echo "Não consegui criar o ambiente Python."
    echo "  Ubuntu/Mint/Debian: sudo apt install python3-venv"
    exit 1
  fi
  "$VENV/bin/python" -m pip install --upgrade pip >/dev/null
fi
if ! cmp -s "$DIR/requirements.txt" "$VENV/requirements.instalado" 2>/dev/null; then
  echo "Instalando as dependências..."
  if ! "$VENV/bin/python" -m pip install -r "$DIR/requirements.txt"; then
    echo "A instalação falhou (veja a mensagem acima). Rode ./iniciar.sh de novo depois de corrigir."
    exit 1
  fi
  cp "$DIR/requirements.txt" "$VENV/requirements.instalado"
fi

# 4) Avisos úteis (não impedem de abrir)
if command -v ldconfig >/dev/null 2>&1 && ! ldconfig -p 2>/dev/null | grep -q 'libxcb-cursor\.so\.0'; then
  echo "Aviso: falta a biblioteca libxcb-cursor, que o Qt usa para abrir janelas."
  echo "  Ubuntu/Mint/Debian: sudo apt install libxcb-cursor0"
  echo "  Fedora / Arch:      instale o pacote xcb-util-cursor"
fi
if ! command -v tesseract >/dev/null 2>&1; then
  echo "Aviso: o Tesseract (OCR) não está instalado; o app vai usar um OCR reserva, bem mais lento."
  echo "  Ubuntu/Mint/Debian: sudo apt install tesseract-ocr"
  echo "  Fedora: sudo dnf install tesseract    Arch: sudo pacman -S tesseract tesseract-data-eng"
fi
if ! command -v ollama >/dev/null 2>&1; then
  echo "Aviso: o Ollama não está instalado, então a IA local (offline) não vai funcionar."
  echo "  Instale com: curl -fsSL https://ollama.com/install.sh | sh"
  echo "  Depois escolha o modelo no painel (o 4b é o mais leve)."
fi
if [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
  # No Wayland o app abre pelo XWayland para conseguir ficar à direita e por cima das janelas.
  export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}"
fi

# 5) Abre o app em segundo plano (o terminal pode ser fechado depois)
cd "$DIR" || exit 1
nohup "$VENV/bin/python" "$DIR/app.py" "$CMD" >"$APPDIR/app.log" 2>&1 &
disown 2>/dev/null || true
echo "Explicador aberto. Se algo der errado, veja o log: $APPDIR/app.log"

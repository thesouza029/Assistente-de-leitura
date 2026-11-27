# Assistente de Leitura (Explicador de tela)

Assistente para ler livros técnicos em inglês, como *An Introduction to Statistical Learning*.
Aperte **Ctrl+Shift+X** em qualquer programa (leitor de PDF, navegador, slides), selecione um
trecho como na Ferramenta de Captura do Windows e veja a **tradução** num painel flutuante
à direita da tela. Se quiser, peça a **explicação** com um clique. Funciona com texto, palavras,
fórmulas e gráficos, porque o app tira uma "print" do que você selecionou.

| Tema claro | Tema escuro |
|---|---|
| ![Tema claro](docs/tema-claro.png) | ![Tema escuro](docs/tema-escuro.png) |

## Recursos

- **Dois jeitos de selecionar:**
  - **Recorte (`Ctrl+Shift+X`)**: arraste um retângulo, como um print. Serve para texto, fórmulas, gráficos e tabelas.
  - **Texto (`Ctrl+Shift+L`)**: funciona como selecionar texto com o mouse. A tela congela e o
    OCR encontra as palavras. Clique com o botão esquerdo num ponto do texto e **arraste para a
    esquerda ou direita** (ou para outras linhas) para estender a seleção, palavra por palavra.
    Um clique simples traduz só aquela palavra. Como já é texto, vai pelo modo rápido, sem imagem.
    Se você arrastar fora do texto, vira um recorte normal.
- **Tradução primeiro.** A primeira resposta é só a tradução, que é o mais rápido. A explicação
  (com o significado de cada símbolo, se houver fórmula) só é gerada quando você clica em
  **Explicar** (`Ctrl+E`). Também dá para fazer perguntas livres sobre o trecho.
- **Dois motores de IA, alternando sozinhos:**
  - **Claude**, pelo Claude Code instalado (usa o seu plano). Fica com um processo pré-aquecido
    para responder na hora.
  - **IA local, offline e grátis**: Ollama + `qwen3-vl` (lê texto e imagem).
  - No modo **Automático**, usa o Claude quando há internet e a IA local quando não há. Se um falhar, passa para o outro.
- **Escolha do modelo local no painel**: **IA local 4b (leve)** ou **IA local 8b (precisa)**, logo
  abaixo do título (também no menu do ícone Σ → IA local). Se o modelo escolhido não estiver
  instalado no computador, ele aparece como "baixar"; o app pergunta se pode baixar e mostra o
  progresso, e passa a usá-lo quando o download termina.
- **RAG com o PDF do livro (opcional).** Anexe o PDF (botão "Anexar PDF do livro" no painel) e o app pesquisa nele
  a cada recorte, para traduzir e explicar com o contexto e os termos do próprio livro. Mostra a
  página provável de onde veio o trecho. Demora um pouco mais.
- **Visual moderno e acessível.** Cantos arredondados, tons pastel, temas claro, escuro ou igual
  ao Windows (botão Auto/Claro/Escuro no topo do painel). Todas as combinações de texto e fundo têm contraste nível **WCAG AAA (≥ 7:1)**;
  rode `python tema.py` para conferir. `Ctrl +` e `Ctrl −` mudam o tamanho da letra.

## Velocidade medida (RX 6600 8 GB, com o modelo já carregado)

| Ação | IA local `qwen3-vl:4b` | Claude |
|---|---|---|
| Traduzir texto | ~0,8 s | 1ª palavra ~1,5 s · total ~4 s |
| Traduzir fórmula/gráfico (imagem) | ~7 s | ~5 s |
| Traduzir com RAG (PDF anexado) | ~1,4 s | ~4,5 s |
| Seleção de texto (`Ctrl+Shift+L`, 1–2 linhas) | ~1,5 s | ~4 s |
| Explicar (sob demanda) | ~3 s | ~5–7 s |

Por que a IA local é rápida:
- O **OCR do Windows** lê o recorte em ~0,05 s. Se for texto comum, só o texto vai para a IA. Se tiver
  fórmula, vai a imagem.
- O modelo fica carregado na placa de vídeo, com opções fixas (mudar `num_ctx` faria o Ollama recarregar).
- O prompt de sistema é sempre o mesmo, então o Ollama reaproveita o cache.
- O limite de tamanho da resposta acompanha o tamanho do trecho.
- A explicação continua a mesma conversa, então a imagem não é processada de novo.

## Instalação (Windows 10/11)

1. **Python 3.12** e o **[Ollama](https://ollama.com/download)** (versão 0.40 ou mais nova).
2. Placa AMD (ex.: RX 6600): ative o Vulkan e reabra o Ollama:
   ```powershell
   setx OLLAMA_VULKAN 1
   ```
3. Baixe o modelo local (o 8b é opcional, mais preciso e mais lento). Dá para fazer pelo próprio
   app (escolha o modelo no painel e aceite o download) ou pelo terminal:
   ```powershell
   ollama pull qwen3-vl:4b-instruct
   ollama pull qwen3-vl:8b-instruct
   ```
4. Para usar o Claude, instale o [Claude Code](https://claude.com/claude-code) e faça login.
5. Dê dois cliques em `iniciar.bat`. Na primeira vez, ele cria o ambiente Python em
   `%USERPROFILE%\.assistente_pdf\venv` e instala as dependências.

O ícone **Σ** aparece na bandeja do sistema. Clique nele ou use `Ctrl+Shift+X`.

## Instalação no Linux

O `.bat` só funciona no Windows; no Linux, use o **`iniciar.sh`**.

1. Instale o básico (Ubuntu, Mint, Debian):
   ```bash
   sudo apt install python3 python3-venv tesseract-ocr libxcb-cursor0
   curl -fsSL https://ollama.com/install.sh | sh
   ```
   Fedora: `sudo dnf install python3 tesseract xcb-util-cursor` · Arch: `sudo pacman -S python tesseract tesseract-data-eng xcb-util-cursor`
2. Baixe o projeto e abra:
   ```bash
   git clone https://github.com/thesouza029/Assistente-de-leitura.git
   cd Assistente-de-leitura
   ./iniciar.sh
   ```
   Na primeira vez ele cria o ambiente Python em `~/.assistente_pdf/venv` e instala as
   dependências (alguns minutos). Ele avisa se faltar algo (Tesseract, Ollama, libxcb-cursor).
3. No painel, escolha **IA local 4b (leve)**: o app oferece baixar o modelo.
4. Para usar o Claude, instale o [Claude Code](https://claude.com/claude-code) e faça login.

| Comando | O que faz |
|---|---|
| `./iniciar.sh` | Abre o app (se já estiver aberto, mostra o painel) |
| `./iniciar.sh recortar` | Recorte de uma região da tela |
| `./iniciar.sh texto` | Seleção de texto com o mouse |
| `./iniciar.sh sair` | Fecha o app e tira o modelo local da memória |

**Atalhos de teclado no Linux.** Descubra o tipo de sessão com `echo $XDG_SESSION_TYPE`:
- **x11** (Mint, Ubuntu na sessão "Xorg"): `Ctrl+Shift+X` e `Ctrl+Shift+L` funcionam direto.
- **wayland** (Ubuntu e Fedora, por padrão): o Wayland não deixa um app criar atalhos globais.
  Crie atalhos do sistema que rodem o `iniciar.sh` (use o caminho completo):
  - GNOME: Configurações → Teclado → Atalhos de teclado → Atalhos personalizados → `+`
  - KDE: Configurações do sistema → Atalhos → Adicionar novo → Comando
  - Ex.: nome "Explicador recorte", comando `/home/você/Assistente-de-leitura/iniciar.sh recortar`,
    atalho `Ctrl+Shift+X`; e outro com `iniciar.sh texto` em `Ctrl+Shift+L`.

  No Wayland, o app pede a foto da tela ao sistema (portal). Na primeira vez, o sistema pergunta
  se o app pode capturar a tela: permita. Se não funcionar, instale o `grim` (Sway/Hyprland) ou o
  `gnome-screenshot`, ou entre na sessão "Xorg" na tela de login.

**Diferenças no Linux:**
- OCR: usa o **Tesseract** (rápido e bom em inglês). Sem ele, o app usa um OCR reserva bem mais lento.
- Bandeja: no GNOME, o ícone Σ precisa da extensão "AppIndicator" (o Ubuntu já vem com ela). Sem
  bandeja, o `×` do painel fecha o app.
- Se algo não abrir, veja o log em `~/.assistente_pdf/app.log`.

## Funciona sem internet?

Sim, no modo **Só local** (ou no **Automático**, quando a internet cai). A IA local (Ollama), o
OCR do Windows e a busca no PDF anexado rodam todos no seu computador. Só o Claude precisa de
internet.

## Computador mais fraco

| Modelo | Download | Para quem |
|---|---|---|
| **4b (leve)** | 3,3 GB | Computadores mais fracos ou com pouca memória. Mais rápido. É o padrão numa instalação nova. |
| **8b (precisa)** | 6,2 GB | Placa de vídeo com 8 GB (ex.: RX 6600). Erra menos conceitos, mas usa mais memória. |

- Escolha no painel (segundo seletor, ao lado de "Automático"/"Só local"). A troca leva alguns
  segundos (o app tira um modelo da memória e carrega o outro) e fica salva.
- Sem placa de vídeo compatível, o Ollama roda o modelo no processador: funciona, mas fica bem
  mais lento, principalmente com fórmulas (que vão como imagem). Nesse caso, use o modo
  **Automático**: com internet o app usa o Claude, que não pesa no computador, e a IA local
  fica para quando estiver offline.
- O tamanho da letra e do painel também ajudam em telas menores: `Ctrl +`/`Ctrl −` e
  `largura_painel` no `config.json`.

## Memória: o modelo local sai quando o app fecha

Enquanto o app está aberto, o modelo fica carregado (processo `llama-server.exe` do Ollama) para
responder na hora.
- **Sair** (clique direito no ícone Σ da bandeja → Sair): o modelo é descarregado e o
  `llama-server.exe` fecha em ~1 s.
- **Fechar o painel** (`×` ou `Esc`) **só esconde** o painel: o app continua na bandeja, pronto
  para o atalho, e o modelo continua carregado.
- Se o app fechar de outro jeito (travou, Gerenciador de Tarefas), o Ollama libera a memória
  sozinho em até 5 min, porque o app parou de renovar o prazo do modelo.

Para liberar na hora pelo terminal: `ollama stop qwen3-vl:8b-instruct` (ou o modelo que estiver
em uso; `ollama ps` mostra qual). O `ollama.exe` que continua aberto usa só ~30 MB e precisa
estar rodando para a IA local funcionar.

## Atalhos

| Ação | Atalho |
|---|---|
| Recortar um trecho da tela | `Ctrl+Shift+X` (configurável) |
| Selecionar texto (como com o mouse) | `Ctrl+Shift+L` (configurável) |
| Explicar o trecho | `Ctrl+E` |
| Fechar o painel | `Esc` |
| Tamanho da letra | `Ctrl +` / `Ctrl −` |

## Configuração (`%USERPROFILE%\.assistente_pdf\config.json`)

| Campo | Valores |
|---|---|
| `atalho` | recorte: `"ctrl+shift+x"`, `"alt+q"`, `"ctrl+shift+f1"`… |
| `atalho_linha` | seleção de texto: `"ctrl+shift+l"` (no Excel, este é o atalho de Filtro; troque se usar) |
| `modo_ia` | `"auto"`, `"local"`, `"claude"` |
| `modelo_local` | `"qwen3-vl:4b-instruct"` (rápido) ou `"qwen3-vl:8b-instruct"` (preciso) |
| `claude_via` | `"cli"` (Claude Code, usa o seu plano) ou `"api"` (`ANTHROPIC_API_KEY`, cobrado por uso) |
| `tema` | `"sistema"`, `"claro"`, `"escuro"` |
| `tamanho_fonte` | 11 a 24 |
| `largura_painel` | largura do painel em px (ex.: `440`) |
| `distancia_borda` | espaço entre o painel e a borda direita da tela, em px (padrão `24`; aumente para trazê-lo mais para o centro) |

## Arquitetura

| Arquivo | Função |
|---|---|
| `app.py` | Bandeja, atalho, fluxo tradução → explicação, cancelamento de pedidos |
| `painel.py` | Painel lateral flutuante (cartões de tradução, explicação e perguntas) |
| `tema.py` | Paletas pastel claro/escuro e verificação de contraste WCAG |
| `recorte.py` | Seleção na tela multi-monitor: recorte de região e seleção de texto palavra por palavra (OCR) |
| `captura.py` | Foto da tela: Qt no Windows/X11; portal do sistema (ou grim/gnome-screenshot) no Wayland |
| `hotkey.py` | Atalho global: `RegisterHotKey` no Windows, `XGrabKey` no Linux com X11 |
| `iniciar.bat` / `iniciar.sh` | Abrem o app no Windows / no Linux (e mandam comandos para a cópia aberta) |
| `motores.py` | Motores Claude (CLI/API) e local (Ollama), e o roteador entre eles |
| `ocr.py` | OCR do Windows, Tesseract no Linux (RapidOCR de reserva): leitura do recorte, linhas e palavras com posição, e releitura ampliada do texto selecionado, e detecção de fórmula |
| `rag.py` | Índice BM25 do PDF anexado e montagem do contexto |
| `prompts.py` | Prompts curtos (tradução e explicação) |

# TEST_REPORT — AutoCut AI Studio 0.1.0-beta (2026-12-22)

## Ambiente
Windows 10 Pro 22H2 (19045) x64, Intel Xeon E5-2680 v4 (14 núcleos / 28 threads, 2,4 GHz), 32 GB de RAM, AMD Radeon RX 580. Python 3.12.10, FFmpeg n9.1-55-g7b14643730 (LGPL), modelo Whisper `small`. Transcrição e análise só em CPU.

**Importante:** as mídias de teste são sintéticas (`scripts/make_fixtures.py`): voz do Windows em português lendo um texto conhecido, rosto desenhado, padrões de sincronia. **Nenhuma gravação real foi testada**, porque nenhuma foi fornecida. Sotaque, ruído, várias pessoas falando e câmera tremida podem dar resultado pior.

## Resultado da suíte
Comando: `powershell -ExecutionPolicy Bypass -File scripts\test.ps1`

| Grupo | Resultado | Tempo |
|---|---|---|
| Unidade | 26 de 26 | 1 s |
| Motor | 23 de 23 (14 + 9) | 20 s |
| Fluxo de análise | 11 de 11 | 106 s |
| Interface | 3 de 3 | 43 s |

Execução final sobre o código entregue: 63 de 63, em 1 min 48 s com os grupos em paralelo. Numa execução anterior, `test_end_to_end` passou do limite de 60 s porque um benchmark disputava a CPU; isolado passou em 54 s e o limite foi para 240 s.

## Lista de aceite
| Item | Estado | Evidência |
|---|---|---|
| Importação válida, inválida e vazia | passou | `test_probe_*` |
| Caminhos com espaços e acentos | passou | mídias em `Mídia de teste ção`; dados em `José Ação` |
| Duração, resolução, fps, áudio, rotação | passou | `test_probe_valid`, `test_probe_rotation_vfr_noaudio` |
| Remoção de silêncio com margens, sem perder fala | passou | menos de 40 ms perdidos por frase |
| Transcrição em português e legendas | passou | mais de 95 % das palavras; início das frases a menos de 150 ms |
| Legendas corretas após cortes | passou | `test_caption_remap_after_many_cuts` |
| Shorts com nota e motivos; completo diferente dos Shorts | passou | `test_full_and_shorts_are_distinct_and_explained` |
| Perfis geram planos diferentes | passou | `test_presets_produce_different_plans` |
| Timeline altera plano, prévia e exportação | passou | `test_manual_edits_change_plan`, `test_preview_matches_export` |
| Zoom, transição, legenda e corte vertical visíveis no MP4 | passou | medição de pixels no arquivo exportado |
| Edição automática sem intervenção | passou | CLI, interface e **interface empacotada** (`check_gui.ps1`) |
| MP4 horizontal e vertical válidos | passou | 1920x1080, 1280x720, 1080x1920, 720x1280 |
| Sincronia | passou | erro menor que 45 ms; sem acúmulo em 72 cortes |
| Sem áudio, sem fala, rotação, VFR, HDR | passou | |
| Vários clipes e SRT | passou | `test_end_to_end` |
| Cancelar sem dano ao original nem sobra de arquivo | passou | análise, exportação e interface |
| Falha de modelo ou codificador | passou | aviso e alternativa automática |
| Somente CPU | passou | padrão (`h264_mf`) |
| Codificador AMD | passou | RX 580. **NVIDIA e Intel não foram testados** (sem hardware) |
| Salvar, fechar, reabrir; recuperar após queda | passou | |
| Interface responsiva | passou | maior pausa de 70 ms durante a análise |
| Sem internet após o modelo | passou | sockets bloqueados durante análise e exportação |
| Download do modelo | passou | cancelado em 35 %, retomado e conferido (modelo `tiny`) |
| Telas 1366x768, 1920x1080 e escala de 150 % | passou | inspeção visual das capturas |
| Instalar, usar e desinstalar | passou **nesta máquina** | abaixo |
| Windows limpo e Windows 11 | **NÃO TESTADO** | não havia máquina disponível |
| Gravação real autorizada | **NÃO TESTADO** | nenhuma fornecida |

## Instalador
`dist\AutoCut-AI-Studio-0.1.0-beta-Setup.exe`, 130 MB, **sem assinatura digital**
SHA-256 `22d5988b2d56268aca9ecc6633f4d05c9bb10ad3745e26d367cd9277b773e938`

Ciclo real com `scripts\check_installer.ps1`, com PATH só do Windows (sem Python nem FFmpeg):
- Instalou em 25,5 s, 257 arquivos, sem administrador; atalho, registro e associação `.autocut` criados.
- Editou e exportou dois vídeos pela CLI instalada, ainda sem modelo de fala.
- A janela abriu pelo menu Iniciar e por duplo clique em um projeto.
- Desinstalou sem deixar programa, atalho ou registro. Dados, projeto e exportações ficaram; o vídeo original permaneceu idêntico (SHA-256).
- Não testado: a pergunta de apagar dados na desinstalação interativa (o ciclo foi silencioso) e a atualização por cima de uma versão anterior.

Falha encontrada neste ciclo e corrigida: a primeira versão do pacote não abria a interface por falta de `Qt6Network.dll`.

## Desempenho
| Vídeo | Análise | Exportação 1080p | Pico de memória |
|---|---|---|---|
| 78 s, fala | 21 s | 20 s (saída de 65 s) | não medido |
| 21 min, fala | 4 min 54 s | 4 min 43 s (saída de 16 min 40 s) | 4,1 GB (atingido na análise) |

Etapas do vídeo de 21 min: preparo 34 s, detecção de fala 12 s, transcrição 159 s, análise visual 78 s.
São medidas únicas nesta máquina, não uma promessa. A memória soma o app e todos os processos auxiliares.

# PLAN — AutoCut AI Studio 0.1.0-beta

## Arquitetura
```
GUI (PySide6)  ──spawn──►  worker (mesmo código da CLI, JSON por linha)
     │                          │
     └────────► EditPlan (JSON versionado) ◄────────┘
                      │
          Timeline (mapa fonte↔timeline)
                      │
     FrameStream + Compositor + AudioMixer
          ├── prévia ao vivo (proxy, resolução reduzida)
          └── exportação (original, resolução final)
```
A prévia e a exportação usam as MESMAS classes; só mudam a fonte (proxy/original) e o tamanho.

## Decisões técnicas
| Tema | Decisão | Motivo |
|---|---|---|
| Tempo | Fonte em ms inteiros; fronteiras de quadro/amostra derivadas do tempo acumulado | não acumula erro |
| Legendas | Guardadas em tempo da FONTE e remapeadas pela Timeline | seguem qualquer corte manual |
| Render | FFmpeg decodifica → composição em NumPy/OpenCV → um único encoder FFmpeg | contagem exata de quadros (VFR), zoom subpixel, sem dupla codificação |
| Texto | QPainter (Qt) em vez de libass | mesmo desenho na prévia e na exportação, sem escaping de filtergraph |
| H.264 | `h264_mf` (Windows, CPU) → `libopenh264`; AMF/NVENC/QSV só após teste real | build FFmpeg LGPL, sem x264 |
| Cenas | detector próprio adaptativo sobre o proxy lido do FFmpeg | `cv2.VideoCapture` falha com caminhos acentuados e exigiria outra DLL FFmpeg |
| VAD | Silero v6 (ONNX) incluído no faster-whisper | MIT, local |
| Faces | YuNet 2023mar via OpenCV DNN | MIT, 232 KB |
| PyAV | **não distribuído**; stub no lugar | o wheel embute x264/x265 (GPL) |
| Processos | análise/export em processo separado, dentro de um Job Object | UI responsiva; matar o worker mata o FFmpeg |

## Ordem e aceite
- **A Fundação**: probe, runner, domínio, testes de unidade.
- **B Motor**: análise → plano → render via CLI; MP4 16:9 e 9:16 válidos.
- **C Interface**: fluxo completo usando o mesmo worker.
- **D Refinamento**: timeline, legendas, transições, áudio, autosave, Shorts.
- **E Pacote**: PyInstaller onedir + Inno Setup por usuário, licenças, instalação testada.

## Riscos
- Codec H.264/AAC: patentes (MPEG LA/Via LA) exigem avaliação jurídica antes da venda.
- Windows "N" não tem Media Foundation: fallback `libopenh264`.
- Instalador sem assinatura digital: alerta do SmartScreen.
- Sem máquina Windows limpa disponível no desenvolvimento: ver TEST_REPORT.md.

## Dependências
Travadas em `requirements.lock`. Ambiente em `%USERPROFILE%\.autocut-dev` (fora do OneDrive).

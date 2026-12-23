# AutoCut AI Studio — guia para agentes

Editor automático de vídeos para Windows (PySide6 + FFmpeg + Whisper local). Interface e documentos em PT-BR.

## Regras que não podem ser quebradas
- Mídia, áudio e transcrição nunca saem do computador. Sem API paga, telemetria ou chaves no código.
- Só FFmpeg LGPL. Nunca distribuir PyAV (x264/x265), `cudnn`, `opencv_videoio_ffmpeg` nem builds GPL/nonfree. `scripts/audit_package.py` reprova a build.
- Nunca alterar o arquivo original nem sobrescrever uma exportação.
- Não anunciar como pronto o que não foi testado; registrar em TEST_REPORT.md.

## Onde fica
- `domain/edit_plan.py`: `EditPlan` (tempos da FONTE em ms inteiros) e `Timeline` (mapa fonte ↔ timeline). Toda decisão passa por aqui.
- `services/`: análise (`vad_service`, `transcription`, `scene_detection`, `face_tracking`), decisão (`highlight_scoring`, `caption_builder`, `edit_planner`), saída (`compositor`, `audio_processing`, `render_engine`, `preview_engine`), orquestração (`job_manager`).
- `ui/`: `windows/main_window.py` liga tudo; a análise e a exportação rodam em outro processo (`worker_client.py` → `cli.py worker`).
- `packaging/`: `autocut.spec` (PyInstaller) e `autocut.iss` (Inno Setup).

## Armadilhas já encontradas
- Prévia e exportação usam as mesmas classes: mudar o visual em `compositor.py`, nunca em um lado só.
- `cv2.VideoCapture` e `cv2.imread` falham com acentos no caminho: ler sempre pelo FFmpeg.
- VFR: manter `-noaccurate_seek` + `fps=…:start_time=0` ao buscar quadros.
- Mudou algo na transcrição ou nas cenas? Mudar também a versão na chave do cache.
- `Qt6Network.dll` precisa ficar no pacote: `Qt6Multimedia.dll` depende dela.
- Scripts `.ps1` precisam de BOM UTF-8 (PowerShell 5.1).
- Em testes de Qt, `QTest.qWait` segura o GIL e trava a prévia: usar `QEventLoop`.

## Comandos
`scripts\setup_dev.ps1`, `run_dev.ps1`, `test.ps1` (`-Fast` = só unidade), `build_windows.ps1`, `check_gui.ps1`, `check_installer.ps1`.
Ambiente e dados de desenvolvimento: `%USERPROFILE%\.autocut-dev`. Mídias de teste: `scripts/make_fixtures.py`.
Antes de encerrar, atualizar PROGRESS.md, TEST_REPORT.md e CHANGELOG.md.

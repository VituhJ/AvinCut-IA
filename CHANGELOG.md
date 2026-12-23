# Changelog

## 0.1.0-beta — 2026-12-22
Primeira versão.
- Edição automática com seis perfis: corte de pausas, Shorts com nota e motivos, legendas palavra por palavra, zoom, transições, enquadramento vertical por rosto, volume normalizado e música de fundo com redução durante a fala.
- Timeline editável, prévia ao vivo, desfazer/refazer, salvamento automático e recuperação após queda.
- Exportação MP4 (H.264/AAC) em 720p/1080p, 16:9, 9:16 e 1:1, com SRT/ASS e conferência do arquivo final.
- Transcrição local (Whisper) com download consentido, retomável e verificado por SHA-256.
- Linha de comando `autocut-cli`.
- Instalador por usuário, sem administrador e sem assinatura digital.

### Corrigido antes do lançamento
- Interface empacotada não abria (faltava `Qt6Network.dll`); a build agora reprova DLLs ausentes.
- Valores da aba Ajustes cortados pela barra de rolagem com escala de 150%.

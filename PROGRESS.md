# PROGRESS (2026-12-22)

| Fase | Estado |
|---|---|
| A. Fundação | TESTADO |
| B. Motor via CLI | TESTADO |
| C. Interface | TESTADO |
| D. Refinamento | TESTADO, só com mídia sintética |
| E. Pacote e instalador | TESTADO nesta máquina |
| Teste em Windows limpo e Windows 11 | BLOQUEADO: falta máquina |
| Teste com gravação real | BLOQUEADO: falta vídeo autorizado |
| Assinatura digital | BLOQUEADO: exige certificado pago |
| NVIDIA (NVENC) e Intel (QSV) | IMPLEMENTADO, não testado; só é usado se passar no autoteste local |
| Efeitos sonoros automáticos | PENDENTE; não aparece na interface |
| Cobrança e licenças de uso | PENDENTE; só existe a interface `entitlements.py` |

## Limitações
- As notas dos Shorts são regras, não previsão de audiência.
- O enquadramento segue um rosto por vez; conversa com várias pessoas pode focar na errada.
- O volume da prévia é uma estimativa; na exportação ele é medido.
- Vídeos longos usam bastante memória (ver Desempenho em TEST_REPORT.md).
- As legendas dependem das fontes instaladas no Windows.

## Decisões
Ver a tabela de PLAN.md. A mais importante: FFmpeg LGPL e nada de x264, para permitir venda sem abrir o código do app.

## Dependências
`requirements.lock`; FFmpeg, YuNet e Inno Setup com SHA-256 em `scripts/setup_dev.ps1`.

## Verificar
`scripts\test.ps1` → `scripts\build_windows.ps1` → `scripts\check_gui.ps1` → `scripts\check_installer.ps1`.

## Próxima tarefa
Rodar uma gravação real de 5 a 10 min em cada perfil, conferir cortes, legendas e enquadramento, e ajustar os limiares em `domain/presets.py`. Depois, instalar em um Windows 11 limpo.

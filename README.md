![AvinCut IA](assets/avincut-ia.png)

# AvinCut IA 0.1.2-beta

Editor automático de vídeos para Windows 10/11 x64. Você importa um vídeo, escolhe um estilo e clica em **Editar automaticamente**. O app corta pausas, escolhe trechos para Shorts, cria legendas, aplica zoom e enquadramento, ajusta o som e exporta em MP4. Tudo pode ser corrigido na timeline antes de exportar.

O processamento acontece no seu computador: nenhum vídeo, áudio ou transcrição é enviado. Não há conta, assinatura nem telemetria.

## Instalar
Baixe o instalador e o arquivo de conferência na [página de versões](https://github.com/VituhJ/AvinCut-IA/releases) ou gere o pacote pela seção **Desenvolver**.

1. Abra `dist\AvinCut-IA-0.1.2-beta-Setup.exe`. Não precisa de administrador.
2. O instalador **não tem assinatura digital**, então o Windows pode avisar sobre editor desconhecido. Antes de abrir, compare o SHA-256 com o do arquivo `.sha256`:
   ```powershell
   Get-FileHash .\dist\AvinCut-IA-0.1.2-beta-Setup.exe
   ```
   Se for diferente, não instale. Não é preciso desativar o antivírus.
3. Na primeira edição o app oferece baixar o modelo de transcrição e mostra o tamanho. Só baixa se você aceitar, e confere cada arquivo por SHA-256. Depois disso a edição funciona sem internet.

| Modelo | Download | Memória sugerida |
|---|---|---|
| Rápido (menor precisão) | 78 MB | 4 GB |
| Leve | 148 MB | 4 GB |
| **Recomendado** | 486 MB | 6 GB |
| Alta precisão | 1,6 GB | 10 GB |

Com 8 GB de RAM, prefira o modelo Leve em vídeos longos: 21 minutos com o modelo Recomendado chegaram a 4,1 GB nos testes.

Sem modelo o app ainda edita, mas sem legendas e com escolha de trechos menos precisa.

**Remover:** Configurações do Windows → Aplicativos → AvinCut IA. O desinstalador pergunta se deve apagar também modelos, cache e preferências (`%LOCALAPPDATA%\AutoCutAIStudio`). Vídeos, projetos e exportações nunca são apagados.

## Atualizar

Ao abrir o aplicativo, a tela inicial consulta as versões públicas do GitHub. Você também pode clicar em **Verificar atualizações**. Quando houver um instalador mais recente, **Atualizar para…** abre o download no navegador. Salve seu projeto e execute o instalador quando quiser concluir a atualização.

Para disponibilizar uma nova versão, publique uma release com a tag `v<VERSÃO>` e os arquivos `AvinCut-IA-<VERSÃO>-Setup.exe` e `.exe.sha256` gerados pelo build.

## Usar
1. **Importar:** botão ou arrastar e soltar (MP4, MOV, MKV, WebM, AVI e outros que o FFmpeg lê).
2. **Estilo:** Padrão, Gaming, Podcast, Vlog, Shorts ou Cinematográfico. Escolha se quer vídeo completo, Shorts ou ambos.
3. Em **Ajustes → Pausas**, escolha **Aparar só início e fim** para manter as pausas internas de uma entrevista ou aula. Clique em **Editar automaticamente**. A aba Clipes mostra cada Short com nota e motivos.
4. **Ajustar:** cortar, juntar, excluir trechos, corrigir legendas, trocar enquadramento, zoom e música. A prévia mostra o resultado na hora.
5. **Exportar** em 720p ou 1080p. O arquivo pronto é aberto e conferido (duração, resolução, vídeo e áudio) antes de ser entregue. Nada existente é sobrescrito.

A nota dos Shorts vem de regras (gancho, fala, energia, movimento, fim de frase). Ela ajuda a escolher; não prevê audiência.

| Atalho | Ação | Atalho | Ação |
|---|---|---|---|
| Espaço | tocar/pausar | Ctrl+E | editar automaticamente |
| S | dividir | Ctrl+Shift+E | exportar |
| Delete | excluir seleção | Ctrl+S / Ctrl+Shift+S | salvar / salvar como |
| J | juntar | Ctrl+Z / Ctrl+Y | desfazer / refazer |
| ← → (Shift: 1 s) | quadro a quadro | ↑ ↓ | trecho anterior/próximo |
| M | mudo | Ctrl+N / Ctrl+O | novo / abrir |

## Desenvolver
```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_dev.ps1 -WithInstaller
```
```powershell
powershell -ExecutionPolicy Bypass -File scripts\run_dev.ps1
```
```powershell
powershell -ExecutionPolicy Bypass -File scripts\test.ps1
```
```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
```
Precisa do Python 3.12 x64. O ambiente (cerca de 430 MB de downloads) fica em `%USERPROFILE%\.autocut-dev`, fora do OneDrive; nada global é instalado.

O mesmo motor funciona por linha de comando (`avincut-cli.exe` na instalação):
```powershell
avincut-cli edit "C:\Videos\aula.mp4" --preset podcast --shorts 3 --out "C:\Videos\pronto"
```

## Limitações conhecidas
Veja [TEST_REPORT.md](TEST_REPORT.md) e [PROGRESS.md](PROGRESS.md). Licenças e pendências para venda: [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt).

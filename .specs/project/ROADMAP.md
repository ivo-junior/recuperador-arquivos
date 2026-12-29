# Roadmap

Visão (2026-12-28, ajustada): uma suíte de recuperação, limpeza e segurança de arquivos, inspirada nas funções do CCleaner Professional Plus, com nome e identidade próprios. **Decisão (2026-12-28):** não é um gerenciador de arquivos tipo Explorer — sem navegação, cópia, mover ou renomear do dia a dia. O foco fica nas ferramentas abaixo. A ordem é uma **proposta**, ainda não aprovada por completo. Cada item ganha spec própria antes de ser implementado.

| Ordem | Módulo | O que faz | Risco |
|---|---|---|---|
| 1 | Recuperação (`recuperacao-ntfs`, em andamento) | Lista e recupera arquivos apagados | Baixo: só lê a origem |
| 2 | Analisador de disco | Mostra o que ocupa espaço, por pasta e tipo | Baixo: só lê |
| 3 | Duplicados | Encontra arquivos iguais por conteúdo | Médio: apagar vai para a Lixeira |
| 4 | Limpeza | Temporários e cache, com prévia | Médio: apaga arquivos |
| 5 | Discos virtuais | Recuperar a partir de VHD/VHDX | Baixo: só lê |
| 6 | Apagamento seguro | Ao apagar um arquivo escolhido pelo usuário, sobrescreve o espaço que ele ocupava (não o disco inteiro), para que não sobre nada recuperável | Alto: irreversível |

## Decisão (2026-12-28): escopo do apagamento seguro
- Cobre **arquivos escolhidos pelo usuário** no momento de apagar. Depois de sobrescrito, nem o nosso próprio scanner de recuperação acha o arquivo.
- **Fora de escopo por enquanto:** sobrescrever todo o espaço livre do disco (limpar rastros de exclusões antigas, de antes deste programa). Pode entrar depois como opção avançada.
- Reaproveita `volume.py`/`ntfs.py` para achar os clusters do arquivo antes de apagá-lo.

## Fora, por enquanto
- Navegação de arquivos tipo Explorer (copiar, mover, renomear no dia a dia): decidido que o app não vira isso.
- Limpeza de registro e atualização de drivers: podem quebrar o Windows.
- Versões Android e Mac, atualização automática e suporte.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "roadmap"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```

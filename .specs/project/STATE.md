# Estado

**Features:** `recuperacao-ntfs` (concluída, validada no disco real) e `recuperacao-fat` (nova, código completo e testado com bytes sintéticos — falta validar num pendrive real)
**Fase:** IMPLEMENT

## `recuperacao-ntfs`
T0 a T7 concluídas e validadas no disco real do usuário (2026-12-28), incluindo uma rodada extra de melhorias de tela (checkbox de seleção que persiste entre filtros, ordenação por coluna, filtro por nome **ou pasta** no caminho, oculta itens de sistema `$Extend` por padrão, mensagem explicando por que o filtro de pasta não reduz o tempo de varredura). T8 (`validation-report.md` formal) segue pendente, mas a feature está estável e em uso.

## `recuperacao-fat` (nova, 2026-12-29)
Motivação: usuário queria recuperar de pendrives (normalmente FAT32 ou exFAT, não NTFS) e perguntou se arquivos grandes (vídeos) eram suportados — confirmado que sim (sem limite de tamanho, lê os data runs/clusters em streaming). FAT32/exFAT estavam documentados como fora de escopo; usuário pediu para expandir e implementar os dois.

Implementado (T0-T8 do `tasks.md` da feature): `fat.py` (parsing puro: detecção NTFS/FAT32/exFAT, boot sectors, entradas de diretório, nomes longos LFN reconstruídos quando sobrevivem ao apagar), `fat_scanner.py` (varredura recursiva de diretórios, `ClusterTable` para a tabela FAT, bitmap de alocação do exFAT, classificação Provável/Parcial/Perdido), `recovery.recover_fat_file` (cópia por clusters assumidos contíguos), `cli.open_scan_auto`/`cli.recover_found_auto` (detecta o tipo de volume e despacha para o caminho certo — NTFS já existente ou o novo FAT), `ui.py` ajustado para guardar `_filesystem`/`_estado` genéricos em vez de `boot`/`mft_records` fixos em NTFS.

123 testes passando (eram 87 antes desta feature). **Validado num pendrive FAT32 real em 2026-12-29** (`E:`, 16 GB): teste controlado (criar → apagar → varrer → recuperar) achou o arquivo, reconstruiu o nome longo certo e recuperou o conteúdo bit a bit idêntico. No processo apareceu e foi corrigido um bug real (ver `LEARNINGS.md`): a primeira versão assumia, com base numa referência forense, que o Windows só marca a entrada curta (8.3) como apagada — falso nesse disco, que marca também as entradas de nome longo (LFN). A reconstrução de nome foi corrigida para não depender mais disso. exFAT segue **sem teste real** (nenhum pendrive exFAT disponível nesta sessão).

## Próximos passos
1. **Pendente do usuário:** se tiver um pendrive/cartão exFAT à mão, testar nele também — é a única parte da feature ainda sem validação real.
2. T8 de `recuperacao-ntfs` e `validation-report.md` de `recuperacao-fat`: documento formal conferindo cada AC do respectivo `spec.md`.
3. Aprovar a ordem de `.specs/project/ROADMAP.md`.

## Bloqueios e observações
- Teste real (NTFS) feito em 2026-12-28 (`scripts/teste_real.py`, terminal administrador do usuário — esta sessão não tem privilégio de admin). Achou, classificou e recuperou 3/3 arquivos; tamanho sempre exato. Detalhes em `LEARNINGS.md`.
- A máquina de teste tem uma MFT real de 3,7 GB / ~3,8 milhões de registros — varredura completa leva ~80-100s. Documentado em `spec.md` do `recuperacao-ntfs`.
- `recuperacao-fat` ainda não foi testada num pendrive real — tudo que existe hoje é validado só com bytes sintéticos (`tests/fat_builder.py`). A reconstrução de nome longo (LFN) do FAT32 e a suposição de contiguidade de clusters são as partes com maior risco de comportamento diferente num disco de verdade.
- Projeto publicado como público em **https://github.com/ivo-junior/recuperador-arquivos** (2026-12-29), commit inicial com todo o código, testes e `.specs/`. `.claude/` e `.agents/` ficam fora do repositório (configuração particular, não faz parte do projeto). Licença MIT.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-fat"
phase: "IMPLEMENT"
status: "IN_PROGRESS"
last_update: "2026-12-29T00:00:00Z"
evidence_checksum: "NONE"
```

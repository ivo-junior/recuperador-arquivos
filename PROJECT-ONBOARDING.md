# Recuperador de Arquivos

Projeto pessoal: aplicação Windows que lista arquivos apagados de um disco (NTFS, FAT32 ou exFAT) e recupera os que ainda estão íntegros para uma pasta destino.

## Para retomar o trabalho

1. Leia `.specs/project/STATE.md` (onde paramos).
2. Leia `.specs/features/recuperacao-ntfs/` e `.specs/features/recuperacao-fat/` (`spec.md`, `plan.md`, `tasks.md`).
3. As regras do harness estão em `.claude/CLAUDE.md` e as skills em `.agents/skills/` (configuração particular, fora do repositório público).

## Regras próprias deste projeto

- O disco de origem é aberto **somente para leitura**.
- Nada é gravado no volume de origem (destino sempre em outro volume).
- Não misturar com código ou dados de projetos de trabalho.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-ntfs"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```

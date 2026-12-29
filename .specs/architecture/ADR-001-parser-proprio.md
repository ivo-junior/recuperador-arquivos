# ADR-001: Parser NTFS próprio em Python

**Status:** proposto

## Contexto
É preciso ler registros apagados da MFT. O `winfr` não oferece uma listagem prévia para escolher arquivos.

## Opções
1. Parser mínimo próprio.
2. Biblioteca NTFS de terceiros (`pytsk3`, `dissect.ntfs`).
3. Usar uma ferramenta pronta (Recuva).

## Decisão
Opção 1: o escopo é pequeno, não há dependências de execução e há valor de aprendizado.

## Consequências
Casos complexos (`$ATTRIBUTE_LIST`, compactação, criptografia) ficam fora da v1. Se forem necessários, reavaliar a opção 2.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-ntfs"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```

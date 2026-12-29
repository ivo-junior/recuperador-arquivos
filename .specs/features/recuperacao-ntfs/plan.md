# Plano técnico

## Stack
Python 3.12 com `uv`, interface em Tkinter e nenhuma dependência de execução. `pytest` para testes.

## Módulos (`src/recuperador/`)
| Módulo | Responsabilidade |
|---|---|
| `volume.py` | Leitura do volume (`\\.\C:`) alinhada a setor, somente leitura |
| `ntfs.py` | Boot sector, registros da MFT, fixups, atributos e *data runs* |
| `scanner.py` | Arquivos apagados, caminho original e classificação |
| `recovery.py` | Validação do destino e cópia |
| `ui.py` | Tela |

```mermaid
flowchart LR
    UI[ui] --> S[scanner]
    UI --> R[recovery]
    S --> N[ntfs]
    R --> N
    N --> V[volume: somente leitura]
    R --> D[(Pasta destino em outro volume)]
```

## Classificação
```mermaid
flowchart TD
    A[Registro apagado] --> B{Dados residentes na MFT?}
    B -- sim --> P[Provável]
    B -- não --> C{Clusters livres no $Bitmap?}
    C -- nenhum --> X[Perdido]
    C -- alguns --> Q[Parcial]
    C -- todos --> E{Amostras zeradas?}
    E -- sim --> X
    E -- não --> P
```

## Decisões
- O caminho original é montado pela referência ao diretório pai, conferindo o número de sequência. Se não conferir, o arquivo vai para `<órfão>`.
- A MFT é lida seguindo os *data runs* do próprio `$MFT`, pois ela pode ser fragmentada.
- Testes usam bytes NTFS sintéticos, sem precisar de administrador.
- Ver `.specs/architecture/ADR-001-parser-proprio.md`.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-ntfs"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```

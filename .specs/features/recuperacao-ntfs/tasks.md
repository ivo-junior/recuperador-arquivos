# Tarefas

| ID | Tarefa | Cobre | Status | Evidência |
|---|---|---|---|---|
| T0 | Usuário aprova spec e plano | todos | [x] | Pedido do usuário para começar a implementar (2026-12-28) |
| T1 | Projeto `uv`, estrutura e `pytest` | - | [x] | `uv run pytest`: 25 passed |
| T2 | `ntfs.py`: boot, registros, atributos, *data runs* | FR-2 | [x] | `tests/test_ntfs.py`: 17 passed |
| T3 | `volume.py`: leitura do volume e erro sem administrador | NFR-1, NFR-3 | [x] | `tests/test_volume.py`: 8 passed (disco real só em T5) |
| T4 | `scanner.py`: apagados, caminho e classificação | AC-1, AC-2, AC-5 | [x] | `tests/test_scanner.py`: 18 passed |
| T5 | Listagem por linha de comando (`cli.py`) e teste no disco real | FR-1 a FR-4 | [x] | `tests/test_cli.py`: 7 passed. Validado no disco real (2026-12-28): `scripts/teste_real.py` achou, classificou e recuperou 3/3 arquivos de teste; AC-1, AC-4 (tamanho), AC-6 confirmados na prática — ver `LEARNINGS.md` |
| T6 | `recovery.py`: destino e cópia | AC-3, AC-4, AC-6 | [x] | `tests/test_recovery.py`: 9 passed |
| T7 | `ui.py`: tela Tkinter | FR-1 a FR-6 | [x] | `tests/test_ui.py`: 17 passed. Volume (select com espaço livre) + pasta (atalhos comuns + navegar) (FR-1), tabela colorida e ordenável por classificação (FR-2/FR-3), filtro ao vivo por nome/extensão/itens de sistema (FR-4), escolher destino (FR-5), seleção por checkbox (persiste entre filtros) + marcar tudo + recuperar com resultado por arquivo (FR-6), barra de progresso. Validado no disco real pelo usuário em 2026-12-28 (214.534 apagados achados sem filtro; corrigidos: ruído de `$Extend\$Deleted` e erro de volume não-NTFS mal categorizado) |
| T8 | Validação final (`validation-report.md`) | todos | [ ] | |

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-ntfs"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```

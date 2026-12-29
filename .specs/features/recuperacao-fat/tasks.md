# Tarefas

| ID | Tarefa | Cobre | Status | Evidência |
|---|---|---|---|---|
| T0 | Usuário aprova spec e plano | todos | [x] | Pedido do usuário: "vamos expandir entao e implemente os dois" (2026-12-29) |
| T1 | `fat.py`: detecção de tipo de volume (NTFS/FAT32/exFAT/desconhecido) | FR-1, AC-7 | [x] | `tests/test_fat.py`: testes de `identify_filesystem` (4 casos) |
| T2 | `fat.py`: boot sector + tabela FAT + entradas de diretório FAT32 (nome curto, LFN best-effort, apagada ou não) | FR-2 | [x] | `tests/test_fat.py`: boot sector, cluster offset, entrada viva, apagada (placeholder `_`), LFN reconstruído, LFN também apagado (sem garantia), "." / ".." / rótulo ignorados |
| T3 | `fat.py`: boot sector + *allocation bitmap* + entradas exFAT (File + Stream Extension + FileName) | FR-2 | [x] | `tests/test_fat.py`: boot sector exFAT, entrada viva/apagada, nome longo em várias entradas FileName, flag `NoFatChain`, localização do bitmap |
| T4 | `fat_scanner.py`: varredura recursiva de diretórios, caminho original, classificação FAT32 (suposição de contiguidade) | FR-3, AC-1, AC-4, AC-5 | [x] | `tests/test_fat_scanner.py`: `ClusterTable` (cadeia, ciclo, livre), achar apagado com cluster livre (Provável) e ocupado (Perdido), recursão em subpasta com caminho, filtro de pasta, pasta apagada ignorada |
| T5 | `fat_scanner.py`: classificação exFAT (`NoFatChain` = garantia real) | FR-3, AC-2, AC-3, AC-5 | [x] | `tests/test_fat_scanner.py`: achar apagado via *allocation bitmap* (livre/ocupado), recursão em subpasta exFAT |
| T6 | `recovery.recover_fat_file`: copia os clusters assumidos/confirmados, mesma regra AC-6 | AC-6 | [x] | `tests/test_recovery.py`: um cluster, vários clusters (sem sobra do último), nunca sobrescreve |
| T7 | `cli.py`: despachar por `identify_filesystem` (`open_scan_auto`/`recover_found_auto`; NTFS → caminho já existente; FAT32/exFAT → novo caminho; desconhecido → `UnsupportedFilesystemError`) | FR-1, FR-6, AC-7 | [x] | `tests/test_cli.py`: detecta NTFS, formato desconhecido levanta erro, detecta FAT32 e recupera de ponta a ponta com `open_scan_auto`+`recover_found_auto` |
| T8 | `ui.py`: guardar `_filesystem`/`_estado` genéricos e despachar para `cli.open_scan_auto`/`recover_found_auto`, sem mudar a tela já validada | FR-4 | [x] | `tests/test_ui.py`: erro de formato não suportado não vira "Falha inesperada", `_scan_concluido` guarda sistema/estado genéricos, `_recuperar_selecionados` chama `recover_found_auto`. 123 testes passando no total (eram 87 antes desta feature) |
| T9 | Validação no disco real | FR-1 a FR-6, AC-1, AC-4, AC-5, AC-6 | [x] | Pendrive real FAT32 (`E:`, 16 GB, usado como mídia de boot de BIOS — tem `LOST.DIR` de uso prévio em Android): teste controlado (criar → apagar → varrer → recuperar) achou o arquivo, reconstruiu o nome longo corretamente e recuperou o conteúdo **bit a bit idêntico**. Achado e corrigido no processo: bug real de reconstrução de nome longo (ver `LEARNINGS.md`). exFAT segue sem teste real — nenhum pendrive exFAT disponível nesta sessão. `validation-report.md` formal ainda não escrito. |

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-fat"
phase: "IMPLEMENT"
status: "IN_PROGRESS"
last_update: "2026-12-29T00:00:00Z"
evidence_checksum: "NONE"
```

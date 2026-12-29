# Plano técnico

## Stack
Mesma do `recuperacao-ntfs`: Python 3.12, `uv`, Tkinter, sem dependência de execução, `pytest`.

## Módulos novos (`src/recuperador/`)
| Módulo | Responsabilidade |
|---|---|
| `fat.py` | Parsing puro: detecta NTFS/FAT32/exFAT/desconhecido pelo boot sector; boot sector e tabela FAT (FAT32); boot sector e *allocation bitmap* (exFAT); entradas de diretório dos dois (nome, tamanho, cluster inicial, apagada ou não) |
| `fat_scanner.py` | Varre diretórios (raiz + subpastas), monta caminho original, decide clusters a ler e classifica |

Reaproveitado sem alteração de contrato: `volume.py` (leitura bruta já é genérica, não assume NTFS), `recovery._unique_destination`/`check_destination` (já genéricas).

Alterado para despachar por tipo de volume: `cli.py` (nova `identify_filesystem(drive)` antes de abrir a varredura certa), `ui.py` (guarda qual sistema de arquivos foi detectado e usa o caminho de recuperação correspondente), `recovery.py` (nova função `recover_fat_file` ao lado da `recover_file` já existente, mesma assinatura de resultado `RecoveryResult`).

```mermaid
flowchart LR
    UI[ui] --> CLI[cli.identify_filesystem]
    CLI -- NTFS --> SN[scanner]
    CLI -- FAT32/exFAT --> SF[fat_scanner]
    SN --> N[ntfs]
    SF --> F[fat]
    UI --> RN[recovery.recover_file]
    UI --> RF[recovery.recover_fat_file]
    N --> V[volume: somente leitura]
    F --> V
    RN --> D[(Destino em outro volume)]
    RF --> D
```

## Detecção de tipo de volume
Lê os 512 bytes do boot sector e decide pela assinatura, sem exigir que o usuário informe o tipo:
- Offset 3–10 (OEM Name) == `"NTFS    "` → NTFS (já implementado em `ntfs.parse_boot_sector`).
- Offset 3–10 == `"EXFAT   "` → exFAT.
- Assinatura `0xAA55` nos bytes 510–511 e offset 82–89 (`BS_FilSysType`) == `"FAT32   "` → FAT32.
- Nenhuma das três → `"desconhecido"`, UI mostra "formato não suportado" (FR-6/AC-7).

## Classificação FAT32
```mermaid
flowchart TD
    A[Entrada de diretório apagada] --> B[Clusters necessários = ceil tamanho / tamanho do cluster]
    B --> C{Primeiro cluster e os N-1 seguintes estão livres na FAT?}
    C -- todos livres --> P[Provável, com ressalva de suposição de contiguidade]
    C -- alguns ocupados --> Q[Parcial]
    C -- primeiro cluster inválido/ocupado --> X[Perdido]
```

## Classificação exFAT
```mermaid
flowchart TD
    A[Entrada apagada: File + Stream Extension] --> B{NoFatChain ligada?}
    B -- sim --> C{Clusters da Cluster Heap, nessa faixa contígua, estão livres no Allocation Bitmap?}
    C -- sim --> P[Provável, com garantia real de contiguidade]
    C -- não --> Q[Parcial/Perdido conforme sobreposição]
    B -- não --> D[Mesma suposição de contiguidade do FAT32]
```

## Decisões
- Um módulo `fat.py` cobre os dois formatos (FAT32 e exFAT) em vez de dois módulos separados, porque ambos compartilham o conceito de cluster/*cluster heap* e a função de detecção precisa olhar os dois de qualquer forma antes de saber qual usar.
- O nome longo (LFN) do FAT32 é reconstruído quando as entradas anteriores à entrada curta ainda estão intactas (mesmo *checksum*); se não, usa-se o nome curto 8.3 — não trava, só perde o nome bonito.
- Diretórios (para montar o caminho original) são indexados varrendo a árvore inteira a partir da raiz, do mesmo jeito que `scanner.build_directory_index` já faz para NTFS — só que seguindo a cadeia da FAT (ou a *cluster heap* no exFAT) em vez da referência de pai na MFT.
- Identificador único de cada item apagado (equivalente ao `record_number` da MFT): par `(cluster da entrada de diretório, deslocamento dentro dela)`, convertido em um inteiro sintético só para servir de chave no dicionário usado pela tela — não existe "número de registro" em FAT/exFAT.
- Testes usam bytes FAT32/exFAT sintéticos (boot sector + tabela FAT + entradas de diretório montados à mão), sem precisar de administrador nem de um pendrive real — mesmo padrão usado em `tests/ntfs_builder.py`.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-fat"
phase: "IMPLEMENT"
status: "IN_PROGRESS"
last_update: "2026-12-29T00:00:00Z"
evidence_checksum: "NONE"
```

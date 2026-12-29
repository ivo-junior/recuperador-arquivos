# Spec: Recuperação de arquivos apagados (FAT32 e exFAT)

## Objetivo
Estender o recuperador — hoje só NTFS — para também ler pendrives e cartões formatados em FAT32 ou exFAT, os formatos mais comuns de fábrica nesse tipo de mídia, reaproveitando a mesma tela e o mesmo fluxo (escolher volume/pasta → listar → filtrar → selecionar → recuperar).

## Contexto
NTFS já é suportado (`.specs/features/recuperacao-ntfs/`). Esta feature adiciona dois parsers novos (FAT32, exFAT) e um despachante que detecta o tipo de volume e usa o caminho certo, sem alterar o comportamento já validado em NTFS.

## Requisitos funcionais
- **FR-1** Ao escolher um volume, o app detecta sozinho se é NTFS, FAT32, exFAT ou nenhum dos três — o usuário não escolhe o tipo manualmente.
- **FR-2** Listar arquivos apagados de um volume FAT32 ou exFAT com nome, caminho original, tamanho e data de modificação, do mesmo jeito que já é feito para NTFS.
- **FR-3** Classificar cada arquivo como `Provável`, `Parcial` ou `Perdido`, com os mesmos rótulos da feature NTFS (ver "Classificação" abaixo — os critérios mudam, os nomes não).
- **FR-4** Reaproveitar sem mudança os filtros (nome/caminho, extensão), seleção por checkbox, ordenação de colunas e barra de progresso já existentes na tela.
- **FR-5** Recuperar os arquivos selecionados para uma pasta destino em outro volume (mesma regra NFR-2 do NTFS), informando o resultado de cada um.
- **FR-6** Volume que não é NTFS, FAT32 nem exFAT: mensagem clara de formato não suportado, sem quebrar o app.

## Requisitos não funcionais
- **NFR-1** A origem é aberta somente para leitura (mesma regra do NTFS).
- **NFR-2** O destino precisa estar em um volume diferente da origem (reaproveita `recovery.check_destination`).
- **NFR-3** Sem permissão de administrador, mesma mensagem de erro já usada para NTFS.

## Critérios de aceite
- **AC-1** Dado um volume FAT32, quando analisado, os arquivos apagados com entrada de diretório ainda intacta aparecem com nome, tamanho e caminho original.
- **AC-2** Dado um volume exFAT, mesmo comportamento do AC-1.
- **AC-3** Dado um arquivo exFAT apagado com a flag `NoFatChain` (alocação contígua garantida pelo próprio sistema de arquivos), ele é classificado `Provável` com confiança real — não é só um "chute" de contiguidade.
- **AC-4** Dado um arquivo FAT32 apagado (sem `NoFatChain`, que só existe em exFAT), a classificação assume contiguidade dos clusters a partir do primeiro cluster salvo na entrada de diretório — porque o Windows zera a cadeia da FAT ao apagar — e isso é deixado explícito como "chute" na limitação conhecida, não como garantia.
- **AC-5** Dado que algum dos clusters assumidos já está em uso por outro arquivo (realocado), o arquivo aparece como `Parcial` ou `Perdido`, nunca `Provável`.
- **AC-6** Dado um nome já existente no destino, nada é sobrescrito (mesma regra AC-6 do NTFS).
- **AC-7** Dado um volume que não é NTFS/FAT32/exFAT (e-g. um pendrive cru, sem sistema de arquivos reconhecido), o app mostra uma mensagem de "formato não suportado" e não trava nem lança uma exceção não tratada.

## Fora do escopo (v1 desta feature)
*Carving* por assinatura, recuperação de nomes longos (LFN) corrompidos/parcialmente sobrescritos em FAT32 (usa o nome curto 8.3 como alternativa), FAT12/FAT16 (disquete e mídias muito antigas), exFAT com `NoFatChain` desligado tratado com a mesma suposição de contiguidade do FAT32 (ver limitação).

## Limitação conhecida
No FAT32 (e no exFAT quando `NoFatChain` não está marcado), apagar um arquivo no Windows libera a cadeia de clusters na FAT — ou seja, depois de apagado não existe mais, em lugar nenhum do disco, a lista real dos clusters que pertenciam ao arquivo além do primeiro. A única saída (mesma usada por Recuva/TestDisk) é **assumir que os clusters são contíguos** a partir do primeiro cluster gravado na entrada de diretório. Isso funciona bem para arquivos pequenos ou pouco fragmentados (comum em pendrives, que tendem a ter pouca fragmentação), mas é uma suposição, não uma garantia — por isso nunca é tratado como certeza absoluta mesmo quando classificado `Provável`.

exFAT é melhor nesse ponto: quando o arquivo foi gravado com a flag `NoFatChain` ligada (muito comum — é o padrão para a maioria dos arquivos não fragmentados em exFAT), a contiguidade é uma garantia do próprio formato, não uma suposição nossa — então a classificação `Provável` nesse caso é mais confiável do que em FAT32.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-fat"
phase: "IMPLEMENT"
status: "IN_PROGRESS"
last_update: "2026-12-29T00:00:00Z"
evidence_checksum: "NONE"
```

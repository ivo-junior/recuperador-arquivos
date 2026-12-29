# Spec: Recuperação de arquivos apagados (NTFS)

## Objetivo
Mostrar quais arquivos apagados de um disco ou pasta ainda podem ser recuperados e salvar os escolhidos em uma pasta destino.

## Requisitos funcionais
- **FR-1** Escolher o volume de origem (ex.: `C:`) e, opcionalmente, uma pasta para filtrar os resultados.
- **FR-2** Listar arquivos apagados com nome, caminho original, tamanho e data de modificação. A data de exclusão não é guardada no NTFS e não será exibida.
- **FR-3** Classificar cada arquivo como `Provável`, `Parcial` ou `Perdido`.
- **FR-4** Filtrar por nome e extensão.
- **FR-5** Escolher uma pasta destino.
- **FR-6** Recuperar os arquivos selecionados e informar o resultado de cada um.

## Requisitos não funcionais
- **NFR-1** A origem é aberta somente para leitura.
- **NFR-2** O destino precisa estar em um volume diferente da origem.
- **NFR-3** Sem permissão de administrador, o app explica o motivo e não quebra.

## Critérios de aceite
- **AC-1** Dado um arquivo apagado cujo registro ainda existe, quando o volume é analisado, então ele aparece com nome, tamanho e caminho original.
- **AC-2** Dado um arquivo cujos clusters foram realocados ou estão zerados, então ele não é classificado como `Provável`.
- **AC-3** Dado um destino no mesmo volume da origem, quando se tenta recuperar, então o app bloqueia e explica.
- **AC-4** Dado um arquivo `Provável` recuperado, então o tamanho salvo é igual ao original.
- **AC-5** Dado um filtro de pasta, então só aparecem arquivos cujo caminho original está dentro dela.
- **AC-6** Dado um nome já existente no destino, então nada é sobrescrito.

## Fora do escopo (v1)
FAT32/exFAT, recuperação por assinatura (*carving*), arquivos compactados ou criptografados pelo NTFS, registros com `$ATTRIBUTE_LIST` (muito fragmentados), que aparecem como não suportados.

## Limitação conhecida
`Provável` não garante arquivo íntegro: os clusters podem ter sido reutilizados e liberados de novo. Em SSD com TRIM, o esperado é que muitos apareçam como `Perdido`.

A classificação lê só uma amostra de clusters (até 8, espalhados do início ao fim), não o arquivo inteiro — por velocidade. Um SSD com TRIM zera os clusters aos poucos, não todos de uma vez (visto na prática: um arquivo de 100 000 bytes com os 24 primeiros clusters já zerados e o último ainda com conteúdo). Por isso `Perdido` também não é garantia de que nada sobrou: é possível, em teoria, que a amostra pegue só clusters já zerados de um arquivo que ainda tem outro trecho recuperável. `Perdido` não impede tentar recuperar mesmo assim.

Num disco com a MFT muito grande (visto na prática: 3,7 GB / ~3,8 milhões de registros), a varredura inteira pode levar mais de um minuto. Um arquivo apagado poucos segundos antes de analisar o disco pode já ter seu registro reaproveitado pelo Windows antes da varredura chegar até ele — mais chance de acontecer quanto maior e mais ativo for o disco. Isso é inerente a ler a MFT inteira sem um snapshot (tipo *Volume Shadow Copy*, fora do escopo da v1).

O filtro de pasta (FR-1) não reduz esse tempo: ele só decide o que aparece na lista final, depois da varredura completa. O NTFS não guarda, em lugar nenhum, uma lista de "apagados desta pasta" — a única forma de saber de qual pasta um arquivo apagado veio é lendo o registro dele na MFT e conferindo a referência ao diretório pai, e isso exige ler a MFT inteira de qualquer jeito.

<!-- @sdd-state -->
```yaml
version: "2.3.0"
feature_id: "recuperacao-ntfs"
phase: "SPECIFY"
status: "IN_PROGRESS"
last_update: "2026-12-28T00:00:00Z"
evidence_checksum: "NONE"
```

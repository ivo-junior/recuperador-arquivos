# Recuperador de Arquivos

Recuperador de arquivos apagados para Windows, com interface gráfica própria. Lê a estrutura do sistema de arquivos diretamente (sem depender de ferramentas de terceiros) para listar o que ainda pode ser recuperado, classificar a chance real de sucesso e copiar os arquivos escolhidos para um destino seguro.

Suporta **NTFS**, **FAT32** e **exFAT** — cobrindo tanto discos internos do Windows quanto pendrives e cartões de memória, que normalmente vêm formatados em FAT32 ou exFAT.

## Por quê

Ferramentas como Recuva fazem isso bem, mas são binários fechados. Este projeto reimplementa o parsing dos sistemas de arquivos do zero, em Python puro, com testes cobrindo as estruturas de cada formato — e documenta, em vez de esconder, as limitações reais de recuperar um arquivo apagado (TRIM em SSD, fragmentação, nomes perdidos).

## Como usar

Requer Python 3.12+ e [`uv`](https://docs.astral.sh/uv/).

```powershell
uv sync
```

Interface gráfica (recomendado — precisa rodar como Administrador para ler o volume):

```powershell
uv run recuperador-ui
```

Linha de comando:

```powershell
uv run recuperador listar C:
uv run recuperador recuperar C: D:\destino 123 456
```

## Rodar os testes

```powershell
uv run python -m pytest
```

Todos os testes usam bytes sintéticos (NTFS/FAT32/exFAT montados à mão) — não precisam de administrador nem de um disco real.

## Como funciona

- **NTFS**: lê a MFT (`$MFT`) diretamente, aplica os *fixups*, decodifica os *data runs* de cada registro e confere o `$Bitmap` para saber se os clusters ainda estão livres.
- **FAT32**: percorre a tabela FAT e as entradas de diretório, reconstruindo nomes longos (LFN) quando os caracteres ainda estão no disco.
- **exFAT**: usa o *allocation bitmap* próprio do formato e a flag `NoFatChain`, quando presente, para saber com mais confiança se um arquivo é mesmo recuperável.

Em todos os casos, a origem é aberta **somente leitura**, e o destino da recuperação precisa estar num volume diferente do de origem — para nunca sobrescrever o que está sendo recuperado.

## Limitações conhecidas

- Não recupera por *carving* (procurar conteúdo por assinatura quando a entrada de diretório já sumiu).
- Não lê arquivos compactados/criptografados pelo NTFS.
- Em FAT32 (e em exFAT sem `NoFatChain`), apagar libera a cadeia de clusters: a recuperação assume que o arquivo ficou em clusters contíguos a partir do primeiro, mesma técnica usada por outras ferramentas — não é uma garantia absoluta.
- SSDs com TRIM apagam o conteúdo fisicamente pouco depois da exclusão lógica; a classificação reflete isso.

Detalhes completos de cada decisão e limitação estão em `.specs/features/*/spec.md`.

## Estrutura

```
src/recuperador/
  ntfs.py / fat.py        parsing puro das estruturas (sem acessar o disco)
  scanner.py / fat_scanner.py   varredura, classificação e montagem do caminho original
  volume.py               leitura bruta do volume, somente leitura
  recovery.py             cópia para o destino, sem nunca sobrescrever
  cli.py                  linha de comando e orquestração do scan
  ui.py                   interface gráfica (Tkinter)
tests/                     testes com estruturas sintéticas de cada formato
.specs/                     especificação, plano técnico e aprendizados de cada feature
```

## Licença

MIT — veja [LICENSE](LICENSE).

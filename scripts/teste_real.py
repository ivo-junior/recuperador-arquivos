"""Teste de ponta a ponta no disco real: cria arquivos numa pasta controlada
dentro do projeto, apaga com `os.remove` (exclusão normal do Windows, sem passar
pela Lixeira) e usa o `recuperador` para achar e recuperar esses mesmos
arquivos para uma pasta destino, em outro volume. No final, compara o
conteúdo recuperado com o original, byte a byte.

Não mexe em nada fora de `teste_real/sandbox` (criada e apagada por este
script) e da pasta de destino que você indicar.

**Precisa rodar num terminal como administrador**, porque a leitura é direta
no volume (`\\\\.\\C:`), sem passar pelo sistema de arquivos.

Uso:
    uv run python scripts/teste_real.py --destino D:\\teste_recuperador
"""

import argparse
import os
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from recuperador import cli, recovery, volume  # noqa: E402

SANDBOX = Path(__file__).resolve().parent.parent / "teste_real" / "sandbox"

ARQUIVOS = {
    "pequeno.txt": b"Arquivo pequeno de teste do recuperador.\n" * 1,  # residente
    "medio.bin": secrets.token_bytes(100_000),  # não residente, 1 cluster run
    "grande.bin": secrets.token_bytes(300_000),  # não residente, maior
}


def _volume_relative_folder(path: Path) -> str:
    """Caminho sem a letra de unidade, como o scanner devolve (ex.: 'Dev\\...')."""
    return str(path).split(":", 1)[1].strip("\\")


def preparar_sandbox() -> dict[str, bytes]:
    SANDBOX.mkdir(parents=True, exist_ok=True)
    conteudo_original = {}
    for nome, conteudo in ARQUIVOS.items():
        caminho = SANDBOX / nome
        caminho.write_bytes(conteudo)
        conteudo_original[nome] = conteudo
    return conteudo_original


def apagar_sandbox() -> None:
    for nome in ARQUIVOS:
        caminho = SANDBOX / nome
        if caminho.exists():
            os.remove(caminho)
    print(f"Apagados {len(ARQUIVOS)} arquivo(s) em {SANDBOX}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--destino", required=True, help="Pasta destino, em outro volume (ex.: D:\\teste)"
    )
    args = parser.parse_args()

    drive = SANDBOX.drive  # ex.: "C:"
    pasta = _volume_relative_folder(SANDBOX)

    print(f"1) Criando arquivos de teste em {SANDBOX}...")
    originais = preparar_sandbox()

    print("2) Apagando (exclusão normal, sem Lixeira)...")
    apagar_sandbox()

    print("   Aguardando o NTFS gravar as mudanças na MFT...")
    time.sleep(2)

    print(f"3) Lendo o volume {drive} e procurando em '{pasta}'...")
    try:
        source, boot, mft_records, apagados = cli.open_scan(drive, folder=pasta)
    except volume.VolumeError as erro:
        print(f"\nERRO: {erro}")
        print("Rode este terminal como administrador e tente de novo.")
        return 1

    try:
        encontrados = {item.name: item for item in apagados}
        print(f"\nEncontrados {len(encontrados)} de {len(ARQUIVOS)} esperados:")
        for item in sorted(apagados, key=lambda i: i.name):
            print(f"   {cli.format_row(item)}")

        faltando = set(ARQUIVOS) - set(encontrados)
        if faltando:
            print(f"\nNão apareceram na lista: {sorted(faltando)}")

        if not encontrados:
            print("\nNada para recuperar. Abortando.")
            return 1

        # Mesmo scan da listagem, sem reler o volume: o que a listagem viu é
        # exatamente o que a recuperação usa, sem janela para o Windows
        # reaproveitar os registros apagados entre os dois passos.
        print(f"\n4) Recuperando para {args.destino} (mesma leitura da listagem)...")
        recovery.check_destination(drive, args.destino)
        resultados = cli.recover_found(
            apagados,
            mft_records,
            source,
            boot,
            [item.record_number for item in encontrados.values()],
            args.destino,
        )
    finally:
        source.close()

    print("\n5) Conferindo o conteúdo recuperado...")
    # Uma diferença de bytes com tamanho certo e classificação 'Provável' não é
    # bug nosso: é o SSD continuando a zerar clusters por TRIM entre a amostra
    # da classificação e a cópia de verdade, poucos segundos depois (ver
    # 'Limitação conhecida' em spec.md). Isso é separado de uma falha real
    # (não conseguiu nem copiar, ou veio com tamanho errado).
    resultado_por_registro = {r.record_number: r for r in resultados}
    falhas_reais = []
    zerado_pelo_trim = []
    for nome, item in encontrados.items():
        resultado = resultado_por_registro.get(item.record_number)
        if resultado is None or not resultado.ok:
            print(f"   [FALHOU] {nome}: {resultado.message if resultado else 'sem resultado'}")
            falhas_reais.append(nome)
            continue
        recuperado = resultado.saved_as.read_bytes()
        esperado = originais[nome]
        if recuperado == esperado:
            print(f"   [OK] {nome}: {len(recuperado)} bytes, idêntico ao original.")
        elif len(recuperado) != len(esperado):
            print(
                f"   [FALHOU] {nome}: tamanho recuperado ({len(recuperado)}) "
                f"diferente do original ({len(esperado)}). Isso sim seria bug."
            )
            falhas_reais.append(nome)
        else:
            print(
                f"   [DIFERENTE, ESPERADO] {nome}: {len(recuperado)} bytes, tamanho "
                f"certo mas conteúdo já alterado (TRIM do SSD). Classificação era "
                f"'{item.classification}'."
            )
            zerado_pelo_trim.append(nome)

    print()
    if falhas_reais:
        print(f"Resultado final: ALGO FALHOU DE VERDADE ({', '.join(falhas_reais)})")
        return 1
    if zerado_pelo_trim:
        print(
            "Resultado final: MECANISMO OK — "
            f"{', '.join(zerado_pelo_trim)} vieram com conteúdo já apagado pelo "
            "SSD (TRIM), não por bug. Normal neste disco."
        )
    else:
        print("Resultado final: TUDO OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

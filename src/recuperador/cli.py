"""Interface de linha de comando: lista e recupera arquivos apagados em NTFS."""

import argparse
import time
from pathlib import Path

from . import fat, fat_scanner, ntfs, recovery, scanner, volume

BITMAP_RECORD = 6


def _read_bitmap(
    source,
    boot: ntfs.BootSector,
    mft_records,
    on_message=print,
    on_progress=None,
) -> scanner.Bitmap:
    bitmap_record = next((r for n, r in mft_records if n == BITMAP_RECORD), None)
    if bitmap_record is None or bitmap_record.data is None:
        return scanner.Bitmap(b"")
    if bitmap_record.data.resident is not None:
        return scanner.Bitmap(bitmap_record.data.resident)
    size = bitmap_record.data.size or 1
    on_message(f"$Bitmap: {size / 1_048_576:.1f} MB. Lendo...")

    def _on_chunk(lido: int) -> None:
        if on_progress:
            on_progress(min(lido / size, 1.0))

    data = scanner.read_cluster_run(
        source, boot, bitmap_record.data.runs or [], limit=size, on_chunk=_on_chunk
    )
    return scanner.Bitmap(data)


def open_scan(drive: str, folder: str | None = None, on_message=print, on_progress=None):
    """Abre `drive`, lê a MFT e devolve (source, boot, registros, apagados).

    `on_message(texto)`, se dado, recebe o andamento (por padrão, `print`).
    `on_progress(fracao)`, se dado, recebe um número de 0 a 1, ou `None`
    quando o progresso não tem como ser medido (a etapa final, de procurar
    os apagados, hoje é só percorrida uma vez, sem um total conhecido antes).
    Num disco com MFT grande a leitura pode levar mais de um minuto — quem
    chama de uma interface deve rodar isto fora da thread principal.
    """

    def _progresso(fracao: float | None) -> None:
        if on_progress:
            on_progress(fracao)

    source = volume.Volume(drive)
    boot = ntfs.parse_boot_sector(source.read_at(0, 512))

    mft_size = 1

    def _avisar_leitura_da_mft(size: int, run_count: int) -> None:
        nonlocal mft_size
        mft_size = size or 1
        on_message(
            f"$MFT: {size / 1_048_576:.1f} MB em {run_count} trecho(s) "
            f"(~{size // boot.record_size:,} registros). Lendo...".replace(",", ".")
        )

    def _progresso_mft(lido: int) -> None:
        # A MFT costuma ser a maior parte do trabalho: reserva 85% da barra.
        _progresso(min(lido / mft_size, 1.0) * 0.85)

    inicio = time.monotonic()
    mft_records = scanner.read_mft_records(
        source, boot, on_start=_avisar_leitura_da_mft, on_chunk=_progresso_mft
    )
    on_message(f"Lido em {time.monotonic() - inicio:.1f}s ({len(mft_records)} registros).")
    _progresso(0.85)

    bitmap = _read_bitmap(
        source,
        boot,
        mft_records,
        on_message,
        on_progress=lambda fracao: _progresso(0.85 + fracao * 0.1),
    )
    _progresso(None)  # procurar os apagados: sem um total conhecido de antemão

    inicio_scan = time.monotonic()
    deleted = scanner.scan(mft_records, bitmap, source, boot, folder=folder)
    on_message(
        f"Procurados {len(mft_records)} registros em "
        f"{time.monotonic() - inicio_scan:.1f}s. {len(deleted)} apagado(s) encontrado(s)."
    )
    _progresso(1.0)
    return source, boot, mft_records, deleted


def open_scan_auto(drive: str, folder: str | None = None, on_message=print, on_progress=None):
    """Detecta o tipo do volume (NTFS, FAT32, exFAT) e abre a varredura certa.

    Devolve `(sistema, source, estado, apagados)`. `estado` é o que
    `recover_found_auto` precisa depois para recuperar sem reabrir o volume:
    `(boot, mft_records)` para NTFS, `(boot, tabela, bitmap)` para FAT32/exFAT
    (`bitmap` só existe no exFAT; é `None` no FAT32).
    """
    probe = volume.Volume(drive)
    try:
        head = probe.read_at(0, 512)
    finally:
        probe.close()
    sistema = fat.identify_filesystem(head)

    if sistema == "ntfs":
        source, boot, mft_records, deleted = open_scan(drive, folder, on_message, on_progress)
        return "ntfs", source, (boot, mft_records), deleted
    if sistema in ("fat32", "exfat"):
        return open_scan_fat(drive, sistema, folder, on_message, on_progress)
    raise fat.UnsupportedFilesystemError(
        "Formato não suportado: não é NTFS, FAT32 nem exFAT."
    )


def open_scan_fat(
    drive: str, sistema: str, folder: str | None = None, on_message=print, on_progress=None
):
    source = volume.Volume(drive)
    head = source.read_at(0, 512)
    if on_progress:
        on_progress(None)  # sem total conhecido de antemão (igual ao NTFS)
    inicio = time.monotonic()

    if sistema == "fat32":
        boot = fat.parse_fat32_boot_sector(head)
        table = fat_scanner.read_fat_table(source, boot.fat_offset, boot.fat_size_bytes, masked=True)
        deleted = fat_scanner.scan_fat32(source, boot, table, folder=folder)
        bitmap = None
    else:
        boot = fat.parse_exfat_boot_sector(head)
        table = fat_scanner.read_fat_table(source, boot.fat_offset, boot.fat_length, masked=False)
        bitmap = fat_scanner.read_exfat_bitmap(source, boot, table)
        deleted = fat_scanner.scan_exfat(source, boot, table, bitmap, folder=folder)

    on_message(
        f"Procurados em {time.monotonic() - inicio:.1f}s. "
        f"{len(deleted)} apagado(s) encontrado(s)."
    )
    if on_progress:
        on_progress(1.0)
    return sistema, source, (boot, table, bitmap), deleted


def recover_found_auto(sistema, source, estado, deleted, record_numbers, destination):
    """Recupera a partir de um `open_scan_auto` já feito, sem reler o volume."""
    if sistema == "ntfs":
        boot, mft_records = estado
        return recover_found(deleted, mft_records, source, boot, record_numbers, destination)

    boot, table, _bitmap = estado
    offset_fn = fat.fat32_cluster_offset if sistema == "fat32" else fat.exfat_cluster_offset
    destination_folder = Path(destination)
    by_number = {item.record_number: item for item in deleted}
    results = []
    for number in record_numbers:
        item = by_number.get(number)
        if item is None:
            results.append(
                recovery.RecoveryResult(number, None, False, "Item não está na lista de apagados.")
            )
            continue
        results.append(
            recovery.recover_fat_file(
                item, source, boot.cluster_size, lambda c, b=boot: offset_fn(b, c), destination_folder
            )
        )
    for result in results:
        status = "OK" if result.ok else "FALHOU"
        print(f"[{status}] item {result.record_number}: {result.message}")
    return results


def _apply_filters(deleted, name_filter=None, extension=None):
    if name_filter:
        deleted = [d for d in deleted if name_filter.lower() in d.name.lower()]
    if extension:
        ext = extension if extension.startswith(".") else f".{extension}"
        deleted = [d for d in deleted if d.name.lower().endswith(ext.lower())]
    return deleted


def format_row(item: scanner.DeletedFile) -> str:
    size = f"{item.size:>12}"
    modified = item.modified.strftime("%Y-%m-%d %H:%M") if item.modified else "-"
    return (
        f"{item.record_number:>8}  {item.classification:<14} {size}  "
        f"{modified:<16}  {item.path}"
    )


def list_deleted(
    drive: str,
    folder: str | None = None,
    name_filter: str | None = None,
    extension: str | None = None,
) -> list[scanner.DeletedFile]:
    source, _, _, deleted = open_scan(drive, folder)
    try:
        deleted = _apply_filters(deleted, name_filter, extension)
        print(
            f"{'Registro':>8}  {'Classificação':<14} {'Tamanho':>12}  "
            f"{'Modificado':<16}  Caminho original"
        )
        for item in sorted(deleted, key=lambda d: d.path.lower()):
            print(format_row(item))
        print(f"\n{len(deleted)} arquivo(s) apagado(s) encontrado(s).")
    finally:
        source.close()
    return deleted


def recover_found(
    deleted,
    mft_records,
    source,
    boot: ntfs.BootSector,
    record_numbers: list[int],
    destination: str,
) -> list[recovery.RecoveryResult]:
    """Recupera a partir de um `open_scan` já feito, sem reler o volume.

    Reler a MFT entre listar e recuperar deixa uma janela em que o Windows
    pode reaproveitar os registros apagados para outra coisa (índice de
    busca, antivírus, etc.). Por isso esta função usa sempre o mesmo
    `source`/`mft_records`/`deleted` da leitura original.
    """
    destination_folder = Path(destination)
    by_number = {item.record_number: item for item in deleted}
    records_by_number = dict(mft_records)
    results = []
    for number in record_numbers:
        item = by_number.get(number)
        record = records_by_number.get(number)
        if item is None or record is None:
            results.append(
                recovery.RecoveryResult(
                    number, None, False, "Registro não está na lista de apagados."
                )
            )
            continue
        results.append(
            recovery.recover_file(item, source, boot, record, destination_folder)
        )
    for result in results:
        status = "OK" if result.ok else "FALHOU"
        print(f"[{status}] registro {result.record_number}: {result.message}")
    return results


def recover(
    drive: str, record_numbers: list[int], destination: str, folder: str | None = None
) -> list[recovery.RecoveryResult]:
    """Abre o volume, faz um scan novo e recupera.

    Usada pelo comando `recuperar` isolado: como é uma segunda chamada ao
    programa, feita depois que a pessoa já viu a lista e decidiu o que
    recuperar, há sempre essa mesma janela de tempo entre ver e agir. Quando
    listagem e recuperação acontecem na mesma execução, use `recover_found`
    com o resultado de um único `open_scan`.
    """
    recovery.check_destination(drive, destination)
    source, boot, mft_records, deleted = open_scan(drive, folder)
    try:
        return recover_found(deleted, mft_records, source, boot, record_numbers, destination)
    finally:
        source.close()


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(
        prog="recuperador", description="Lista e recupera arquivos apagados em NTFS."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    listar = sub.add_parser("listar", help="Lista arquivos apagados.")
    listar.add_argument("drive", help="Ex.: C:")
    listar.add_argument("--pasta", help="Filtra pelo caminho original.")
    listar.add_argument("--nome", help="Filtra por um trecho do nome.")
    listar.add_argument("--extensao", help="Filtra pela extensão, ex.: mp4")

    recuperar = sub.add_parser("recuperar", help="Recupera os registros indicados.")
    recuperar.add_argument("drive", help="Ex.: C:")
    recuperar.add_argument("destino", help="Pasta destino, em outro volume.")
    recuperar.add_argument("registros", nargs="+", type=int, help="Números de registro.")
    recuperar.add_argument("--pasta", help="Mesmo filtro usado em 'listar'.")

    args = parser.parse_args(argv)
    if args.command == "listar":
        list_deleted(
            args.drive, folder=args.pasta, name_filter=args.nome, extension=args.extensao
        )
    else:
        recover(args.drive, args.registros, args.destino, folder=args.pasta)


if __name__ == "__main__":
    main()

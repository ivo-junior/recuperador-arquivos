"""Valida o destino e copia o conteúdo de um arquivo apagado para lá."""

import os
from dataclasses import dataclass
from pathlib import Path

from . import ntfs, scanner


class RecoveryError(Exception):
    """Falha ao validar o destino ou copiar o arquivo."""


@dataclass(frozen=True)
class RecoveryResult:
    record_number: int
    saved_as: Path | None
    ok: bool
    message: str


def _drive(path: str) -> str:
    """Letra de unidade (ex.: `C:`) de uma letra, pasta ou caminho de arquivo."""
    drive, _ = os.path.splitdrive(str(path))
    if not drive:
        drive, _ = os.path.splitdrive(os.path.abspath(str(path)))
    return drive.upper()


def check_destination(source: str, destination: str) -> None:
    """Levanta `RecoveryError` se o destino estiver no mesmo volume da origem (NFR-2)."""
    source_drive = _drive(source)
    if _drive(destination) == source_drive:
        raise RecoveryError(
            "O destino precisa estar em um volume diferente do de origem "
            f"({source_drive})."
        )


def _unique_destination(folder: Path, name: str) -> Path | None:
    """Caminho de destino, ou `None` se já existir um arquivo com esse nome (AC-6)."""
    candidate = folder / name
    return None if candidate.exists() else candidate


def recover_file(
    deleted: scanner.DeletedFile,
    source,
    boot: ntfs.BootSector,
    record: ntfs.MftRecord,
    destination_folder: Path,
) -> RecoveryResult:
    """Copia o conteúdo de um `DeletedFile` para `destination_folder`."""
    target = _unique_destination(destination_folder, deleted.name)
    if target is None:
        return RecoveryResult(
            deleted.record_number,
            None,
            False,
            f"Já existe um arquivo chamado '{deleted.name}' no destino.",
        )
    if record.data is None:
        return RecoveryResult(
            deleted.record_number, None, False, "O arquivo não tem mais conteúdo."
        )

    destination_folder.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "wb") as out:
            if record.data.resident is not None:
                out.write(record.data.resident)
            else:
                _copy_non_resident(out, source, boot, record.data)
    except OSError as error:
        return RecoveryResult(
            deleted.record_number, None, False, f"Falha ao gravar: {error}"
        )

    return RecoveryResult(
        deleted.record_number, target, True, "Recuperado com sucesso."
    )


def recover_fat_file(
    entry,
    source,
    cluster_size: int,
    offset_fn,
    destination_folder: Path,
) -> RecoveryResult:
    """Copia um arquivo FAT32/exFAT apagado (`fat_scanner.DeletedFatFile`).

    `offset_fn(cluster)` devolve o deslocamento em bytes de um cluster; os
    clusters lidos são sempre `entry.first_cluster` em diante, contíguos —
    única informação que sobra depois que o Windows apaga a cadeia da FAT
    (ver `.specs/features/recuperacao-fat/spec.md`, "Limitação conhecida").
    """
    target = _unique_destination(destination_folder, entry.name)
    if target is None:
        return RecoveryResult(
            entry.record_number,
            None,
            False,
            f"Já existe um arquivo chamado '{entry.name}' no destino.",
        )

    destination_folder.mkdir(parents=True, exist_ok=True)
    try:
        with open(target, "wb") as out:
            remaining = entry.size
            for cluster in range(entry.first_cluster, entry.first_cluster + entry.clusters_needed):
                if remaining <= 0:
                    break
                chunk = source.read_at(offset_fn(cluster), cluster_size)[:remaining]
                out.write(chunk)
                remaining -= len(chunk)
    except OSError as error:
        return RecoveryResult(entry.record_number, None, False, f"Falha ao gravar: {error}")

    return RecoveryResult(entry.record_number, target, True, "Recuperado com sucesso.")


def _copy_non_resident(out, source, boot: ntfs.BootSector, data: ntfs.DataStream):
    remaining = data.size
    for cluster, length in data.runs or []:
        extent = length * boot.cluster_size
        chunk = (
            bytes(min(extent, remaining))
            if cluster is None
            else source.read_at(cluster * boot.cluster_size, extent)[:remaining]
        )
        out.write(chunk)
        remaining -= len(chunk)
        if remaining <= 0:
            break

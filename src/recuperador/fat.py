"""Interpreta estruturas FAT32 e exFAT a partir de bytes, sem acessar o disco."""

import struct
from dataclasses import dataclass
from datetime import datetime

ATTR_DIRECTORY = 0x10
ATTR_VOLUME_ID = 0x08
ATTR_LONG_NAME = 0x0F

DELETED_MARKER = 0xE5

# exFAT: o bit 0x80 do tipo da entrada é "em uso"; os 7 bits baixos dizem o papel.
EXFAT_IN_USE = 0x80
EXFAT_ROLE_FILE = 0x05
EXFAT_ROLE_STREAM = 0x40
EXFAT_ROLE_FILENAME = 0x41
EXFAT_ROLE_BITMAP = 0x01
EXFAT_NO_FAT_CHAIN = 0x02


class FatError(Exception):
    """Estrutura FAT32/exFAT inválida ou corrompida."""


class UnsupportedFilesystemError(Exception):
    """O volume não é NTFS, FAT32 nem exFAT."""


def identify_filesystem(boot: bytes) -> str:
    """Devolve `"ntfs"`, `"fat32"`, `"exfat"` ou `"desconhecido"` pelo boot sector."""
    if len(boot) < 512:
        return "desconhecido"
    if boot[3:11] == b"NTFS    ":
        return "ntfs"
    if boot[3:11] == b"EXFAT   ":
        return "exfat"
    if boot[82:90] == b"FAT32   " and boot[510:512] == b"\x55\xaa":
        return "fat32"
    return "desconhecido"


@dataclass(frozen=True)
class Fat32BootSector:
    bytes_per_sector: int
    cluster_size: int
    fat_offset: int
    fat_size_bytes: int
    root_cluster: int
    data_start: int


def parse_fat32_boot_sector(boot: bytes) -> Fat32BootSector:
    if len(boot) < 512 or boot[510:512] != b"\x55\xaa" or boot[82:90] != b"FAT32   ":
        raise FatError("O volume não é FAT32.")
    bytes_per_sector, sectors_per_cluster, reserved_sectors, num_fats = (
        struct.unpack_from("<HBHB", boot, 11)
    )
    (fat_size_sectors,) = struct.unpack_from("<I", boot, 36)
    (root_cluster,) = struct.unpack_from("<I", boot, 44)
    if not bytes_per_sector or not sectors_per_cluster or not fat_size_sectors:
        raise FatError("Geometria inválida no setor de boot FAT32.")

    fat_offset = reserved_sectors * bytes_per_sector
    fat_size_bytes = fat_size_sectors * bytes_per_sector
    return Fat32BootSector(
        bytes_per_sector=bytes_per_sector,
        cluster_size=bytes_per_sector * sectors_per_cluster,
        fat_offset=fat_offset,
        fat_size_bytes=fat_size_bytes,
        root_cluster=root_cluster,
        data_start=fat_offset + num_fats * fat_size_bytes,
    )


def fat32_cluster_offset(boot: Fat32BootSector, cluster: int) -> int:
    return boot.data_start + (cluster - 2) * boot.cluster_size


@dataclass(frozen=True)
class ExfatBootSector:
    bytes_per_sector: int
    cluster_size: int
    fat_offset: int
    fat_length: int
    cluster_heap_offset: int
    root_cluster: int


def parse_exfat_boot_sector(boot: bytes) -> ExfatBootSector:
    if len(boot) < 512 or boot[3:11] != b"EXFAT   ":
        raise FatError("O volume não é exFAT.")
    (fat_offset_sectors,) = struct.unpack_from("<I", boot, 80)
    (fat_length_sectors,) = struct.unpack_from("<I", boot, 84)
    (cluster_heap_offset_sectors,) = struct.unpack_from("<I", boot, 88)
    (root_cluster,) = struct.unpack_from("<I", boot, 96)
    bytes_per_sector_shift = boot[108]
    sectors_per_cluster_shift = boot[109]
    if not fat_offset_sectors or not fat_length_sectors:
        raise FatError("Geometria inválida no setor de boot exFAT.")

    bytes_per_sector = 1 << bytes_per_sector_shift
    return ExfatBootSector(
        bytes_per_sector=bytes_per_sector,
        cluster_size=bytes_per_sector << sectors_per_cluster_shift,
        fat_offset=fat_offset_sectors * bytes_per_sector,
        fat_length=fat_length_sectors * bytes_per_sector,
        cluster_heap_offset=cluster_heap_offset_sectors * bytes_per_sector,
        root_cluster=root_cluster,
    )


def exfat_cluster_offset(boot: ExfatBootSector, cluster: int) -> int:
    return boot.cluster_heap_offset + (cluster - 2) * boot.cluster_size


@dataclass(frozen=True)
class FatEntry:
    deleted: bool
    is_directory: bool
    name: str
    first_cluster: int
    size: int
    modified: datetime | None
    offset: int
    # Só existe no exFAT: quando ligada, a alocação é contígua por garantia do
    # próprio sistema de arquivos, não por suposição nossa (ver fat_scanner).
    no_fat_chain: bool = False


def _fat_datetime(date_bits: int, time_bits: int) -> datetime | None:
    if not date_bits:
        return None
    try:
        return datetime(
            year=1980 + (date_bits >> 9),
            month=(date_bits >> 5) & 0x0F,
            day=date_bits & 0x1F,
            hour=(time_bits >> 11) & 0x1F,
            minute=(time_bits >> 5) & 0x3F,
            second=(time_bits & 0x1F) * 2,
        )
    except ValueError:
        return None


def _decode_short_name(entry: bytes, deleted: bool) -> str:
    raw_base = entry[0:8]
    if deleted:
        # O primeiro byte original foi sobrescrito pelo próprio marcador de
        # exclusão (0xE5): é informação perdida de verdade, não um bug nosso.
        raw_base = b"_" + raw_base[1:]
    base = raw_base.decode("cp437", errors="replace").rstrip(" ")
    ext = entry[8:11].decode("cp437", errors="replace").rstrip(" ")
    return f"{base}.{ext}" if ext else base


_LFN_CHAR_OFFSETS = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)


def _lfn_fragment(entry: bytes) -> str:
    chars = []
    for offset in _LFN_CHAR_OFFSETS:
        (code,) = struct.unpack_from("<H", entry, offset)
        if code == 0x0000:
            break
        if code == 0xFFFF:
            continue
        chars.append(chr(code))
    return "".join(chars)


def _reconstruct_long_name(lfn_buffer: list[bytes]) -> str | None:
    """Nome longo a partir das entradas LFN logo antes da entrada curta.

    Ao apagar, o Windows marca com `0xE5` o primeiro byte de TODAS as
    entradas do arquivo (confirmado num pendrive real: também as entradas de
    nome longo, não só a curta) — mas esse primeiro byte é justamente o
    número de sequência da entrada LFN, nunca um caractere do nome (os
    caracteres começam no byte 1). Por isso dá pra reconstruir o nome mesmo
    com elas marcadas como apagadas. As entradas ficam gravadas em ordem
    decrescente (o último pedaço do nome primeiro), por isso a lista —
    coletada avançando pelo diretório — precisa ser invertida.
    """
    ordered = list(reversed(lfn_buffer))
    name = "".join(_lfn_fragment(entry) for entry in ordered)
    return name or None


def parse_fat32_directory(raw: bytes) -> list[FatEntry]:
    """Interpreta as entradas de um diretório FAT32 (bytes já concatenados)."""
    entries = []
    lfn_buffer: list[bytes] = []
    position = 0
    while position + 32 <= len(raw):
        entry = raw[position : position + 32]
        first_byte = entry[0]
        if first_byte == 0x00:
            break
        attr = entry[11]
        if attr == ATTR_LONG_NAME:
            lfn_buffer.append(entry)
            position += 32
            continue

        deleted = first_byte == DELETED_MARKER
        short_name = _decode_short_name(entry, deleted)
        if short_name not in (".", "..") and not (attr & ATTR_VOLUME_ID):
            long_name = _reconstruct_long_name(lfn_buffer) if lfn_buffer else None
            cluster_hi, write_time, write_date, cluster_lo, size = (
                struct.unpack_from("<HHHHI", entry, 20)
            )
            entries.append(
                FatEntry(
                    deleted=deleted,
                    is_directory=bool(attr & ATTR_DIRECTORY),
                    name=long_name or short_name,
                    first_cluster=(cluster_hi << 16) | cluster_lo,
                    size=size,
                    modified=_fat_datetime(write_date, write_time),
                    offset=position,
                )
            )
        lfn_buffer = []
        position += 32
    return entries


def _exfat_datetime(value: int) -> datetime | None:
    if not value:
        return None
    try:
        return datetime(
            year=1980 + (value >> 25),
            month=(value >> 21) & 0x0F,
            day=(value >> 16) & 0x1F,
            hour=(value >> 11) & 0x1F,
            minute=(value >> 5) & 0x3F,
            second=(value & 0x1F) * 2,
        )
    except ValueError:
        return None


def parse_exfat_directory(raw: bytes) -> list[FatEntry]:
    """Interpreta um conjunto de entradas de diretório exFAT (File + Stream + FileName)."""
    entries = []
    position = 0
    while position + 32 <= len(raw):
        entry = raw[position : position + 32]
        entry_type = entry[0]
        if entry_type == 0x00:
            break
        if (entry_type & 0x7F) != EXFAT_ROLE_FILE:
            position += 32
            continue

        secondary_count = entry[1]
        set_size = (1 + secondary_count) * 32
        if position + set_size > len(raw) or secondary_count < 1:
            break

        deleted = not (entry_type & EXFAT_IN_USE)
        (attrs,) = struct.unpack_from("<H", entry, 4)
        (modified_raw,) = struct.unpack_from("<I", entry, 12)

        stream = raw[position + 32 : position + 64]
        if (stream[0] & 0x7F) == EXFAT_ROLE_STREAM:
            flags = stream[1]
            name_length = stream[3]
            (first_cluster,) = struct.unpack_from("<I", stream, 20)
            (data_length,) = struct.unpack_from("<Q", stream, 24)
            name_chars = []
            remaining = name_length
            for secondary_index in range(1, secondary_count):
                if remaining <= 0:
                    break
                fn_entry = raw[
                    position + (1 + secondary_index) * 32 : position + (2 + secondary_index) * 32
                ]
                if (fn_entry[0] & 0x7F) != EXFAT_ROLE_FILENAME:
                    break
                take = min(15, remaining)
                for char_index in range(take):
                    (code,) = struct.unpack_from("<H", fn_entry, 2 + char_index * 2)
                    name_chars.append(chr(code))
                remaining -= take
            entries.append(
                FatEntry(
                    deleted=deleted,
                    is_directory=bool(attrs & ATTR_DIRECTORY),
                    name="".join(name_chars),
                    first_cluster=first_cluster,
                    size=data_length,
                    modified=_exfat_datetime(modified_raw),
                    offset=position,
                    no_fat_chain=bool(flags & EXFAT_NO_FAT_CHAIN),
                )
            )
        position += set_size
    return entries


def find_exfat_bitmap(root_raw: bytes) -> tuple[int, int] | None:
    """Acha a entrada do *allocation bitmap* na raiz: `(cluster inicial, tamanho)`."""
    position = 0
    while position + 32 <= len(root_raw):
        entry = root_raw[position : position + 32]
        entry_type = entry[0]
        if entry_type == 0x00:
            break
        if (entry_type & 0x7F) == EXFAT_ROLE_BITMAP:
            (first_cluster,) = struct.unpack_from("<I", entry, 20)
            (length,) = struct.unpack_from("<Q", entry, 24)
            return first_cluster, length
        position += 32
    return None

"""Monta estruturas FAT32/exFAT sintéticas para os testes."""

import struct

_LFN_OFFSETS = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)


# --- FAT32 -------------------------------------------------------------


def fat32_boot_sector(
    bytes_per_sector=512,
    sectors_per_cluster=1,
    reserved_sectors=1,
    num_fats=1,
    fat_size_sectors=1,
    root_cluster=2,
):
    boot = bytearray(512)
    struct.pack_into(
        "<HBHB", boot, 11, bytes_per_sector, sectors_per_cluster, reserved_sectors, num_fats
    )
    struct.pack_into("<I", boot, 36, fat_size_sectors)
    struct.pack_into("<I", boot, 44, root_cluster)
    boot[82:90] = b"FAT32   "
    boot[510:512] = b"\x55\xaa"
    return bytes(boot)


def fat32_table(entries: dict, fat_size_sectors=1, bytes_per_sector=512) -> bytes:
    table = bytearray(fat_size_sectors * bytes_per_sector)
    for cluster, value in entries.items():
        struct.pack_into("<I", table, cluster * 4, value & 0x0FFFFFFF)
    return bytes(table)


def fat32_short_entry(
    name: str,
    ext: str,
    first_cluster: int,
    size: int,
    is_directory=False,
    is_volume_label=False,
    deleted=False,
    write_date=0x0021,
    write_time=0,
):
    entry = bytearray(32)
    entry[0:8] = name.upper().ljust(8)[:8].encode("ascii")
    entry[8:11] = ext.upper().ljust(3)[:3].encode("ascii")
    entry[11] = (0x10 if is_directory else 0x00) | (0x08 if is_volume_label else 0x00)
    struct.pack_into("<H", entry, 20, (first_cluster >> 16) & 0xFFFF)
    struct.pack_into("<H", entry, 22, write_time)
    struct.pack_into("<H", entry, 24, write_date)
    struct.pack_into("<H", entry, 26, first_cluster & 0xFFFF)
    struct.pack_into("<I", entry, 28, size)
    if deleted:
        entry[0] = 0xE5
    return bytes(entry)


def fat32_lfn_entry(sequence: int, chunk: str, last=False, deleted=False):
    """Uma entrada de nome longo com até 13 caracteres (um pedaço do nome)."""
    entry = bytearray(32)
    entry[0] = sequence | (0x40 if last else 0)
    entry[11] = 0x0F
    for index, char in enumerate(chunk[:13]):
        struct.pack_into("<H", entry, _LFN_OFFSETS[index], ord(char))
    if len(chunk) < 13:
        struct.pack_into("<H", entry, _LFN_OFFSETS[len(chunk)], 0x0000)
        for index in range(len(chunk) + 1, 13):
            struct.pack_into("<H", entry, _LFN_OFFSETS[index], 0xFFFF)
    if deleted:
        entry[0] = 0xE5
    return bytes(entry)


def fat32_directory(*entries) -> bytes:
    return b"".join(entries) + b"\x00" * 32


# --- exFAT ---------------------------------------------------------------


def exfat_boot_sector(
    fat_offset_sectors=4,
    fat_length_sectors=1,
    cluster_heap_offset_sectors=8,
    root_cluster=2,
    bytes_per_sector_shift=9,
    sectors_per_cluster_shift=0,
):
    boot = bytearray(512)
    boot[3:11] = b"EXFAT   "
    struct.pack_into("<I", boot, 80, fat_offset_sectors)
    struct.pack_into("<I", boot, 84, fat_length_sectors)
    struct.pack_into("<I", boot, 88, cluster_heap_offset_sectors)
    struct.pack_into("<I", boot, 96, root_cluster)
    boot[108] = bytes_per_sector_shift
    boot[109] = sectors_per_cluster_shift
    boot[510:512] = b"\x55\xaa"
    return bytes(boot)


def exfat_table(entries: dict, fat_length_sectors=1, bytes_per_sector=512) -> bytes:
    table = bytearray(fat_length_sectors * bytes_per_sector)
    for cluster, value in entries.items():
        struct.pack_into("<I", table, cluster * 4, value & 0xFFFFFFFF)
    return bytes(table)


def exfat_entry_set(
    name: str,
    first_cluster: int,
    size: int,
    is_directory=False,
    deleted=False,
    no_fat_chain=True,
):
    name_entries = [name[index : index + 15] for index in range(0, len(name), 15)] or [""]
    secondary_count = 1 + len(name_entries)

    primary = bytearray(32)
    primary[0] = 0x05 if deleted else 0x85
    primary[1] = secondary_count
    struct.pack_into("<H", primary, 4, 0x10 if is_directory else 0x20)

    stream = bytearray(32)
    stream[0] = 0x40 if deleted else 0xC0
    stream[1] = (0x02 if no_fat_chain else 0x00) | 0x01
    stream[3] = len(name)
    struct.pack_into("<I", stream, 20, first_cluster)
    struct.pack_into("<Q", stream, 24, size)

    chunks = []
    for chunk in name_entries:
        fn = bytearray(32)
        fn[0] = 0x41 if deleted else 0xC1
        for index, char in enumerate(chunk):
            struct.pack_into("<H", fn, 2 + index * 2, ord(char))
        chunks.append(bytes(fn))

    return bytes(primary) + bytes(stream) + b"".join(chunks)


def exfat_bitmap_entry(first_cluster: int, length: int) -> bytes:
    entry = bytearray(32)
    entry[0] = 0x81
    struct.pack_into("<I", entry, 20, first_cluster)
    struct.pack_into("<Q", entry, 24, length)
    return bytes(entry)


def exfat_directory(*entries) -> bytes:
    return b"".join(entries) + b"\x00" * 32

import fat_builder as build

from recuperador import fat, fat_scanner, scanner


class FakeVolume:
    def __init__(self, data: bytes):
        self._data = data

    def read_at(self, offset: int, size: int) -> bytes:
        chunk = self._data[offset : offset + size]
        return chunk.ljust(size, b"\0")


# --- ClusterTable ------------------------------------------------------------


def test_cluster_table_chain_follows_fat32_entries():
    table = fat_scanner.ClusterTable(build.fat32_table({2: 3, 3: 4, 4: 0x0FFFFFFF}), masked=True)
    assert table.chain(2) == [2, 3, 4]


def test_cluster_table_chain_stops_on_cycle():
    table = fat_scanner.ClusterTable(build.fat32_table({2: 3, 3: 2}), masked=True)
    assert table.chain(2, limit=10) == [2, 3]


def test_cluster_table_is_free():
    table = fat_scanner.ClusterTable(build.fat32_table({5: 0}), masked=True)
    assert table.is_free(5)
    assert not table.is_free(10_000)  # fora do mapa lido: trata como ocupado


# --- FAT32 -------------------------------------------------------------


def _fat32_image(root_entries: bytes, fat_entries: dict, data_by_cluster: dict | None = None):
    boot = fat.parse_fat32_boot_sector(build.fat32_boot_sector())
    table_bytes = build.fat32_table(fat_entries)
    disk = bytearray(boot.data_start + 64 * boot.cluster_size)
    disk[boot.fat_offset : boot.fat_offset + len(table_bytes)] = table_bytes
    root_offset = fat.fat32_cluster_offset(boot, boot.root_cluster)
    disk[root_offset : root_offset + len(root_entries)] = root_entries
    for cluster, content in (data_by_cluster or {}).items():
        offset = fat.fat32_cluster_offset(boot, cluster)
        disk[offset : offset + len(content)] = content
    return boot, bytes(disk)


def test_scan_fat32_finds_a_deleted_file_with_free_clusters():
    root = build.fat32_directory(
        build.fat32_short_entry("VIDEO", "MP4", first_cluster=10, size=100, deleted=True)
    )
    boot, disk = _fat32_image(root, fat_entries={10: 0})  # cluster livre na FAT
    table = fat_scanner.ClusterTable(
        disk[boot.fat_offset : boot.fat_offset + boot.fat_size_bytes], masked=True
    )
    source = FakeVolume(disk)

    [item] = fat_scanner.scan_fat32(source, boot, table)

    assert item.name == "_IDEO.MP4"
    assert item.classification == scanner.PROVAVEL
    assert item.first_cluster == 10
    assert item.clusters_needed == 1


def test_scan_fat32_marks_reused_cluster_as_perdido():
    root = build.fat32_directory(
        build.fat32_short_entry("VIDEO", "MP4", first_cluster=10, size=100, deleted=True)
    )
    boot, disk = _fat32_image(root, fat_entries={10: 0x0FFFFFFF})  # ocupado por outro arquivo
    table = fat_scanner.ClusterTable(
        disk[boot.fat_offset : boot.fat_offset + boot.fat_size_bytes], masked=True
    )
    source = FakeVolume(disk)

    [item] = fat_scanner.scan_fat32(source, boot, table)
    assert item.classification == scanner.PERDIDO


def test_scan_fat32_recurses_into_subfolders_and_builds_path():
    sub_cluster = 5
    subdir = build.fat32_directory(
        build.fat32_short_entry("FOTO", "JPG", first_cluster=10, size=10, deleted=True)
    )
    root = build.fat32_directory(
        build.fat32_short_entry("FOTOS", "", first_cluster=sub_cluster, size=0, is_directory=True)
    )
    boot, disk = _fat32_image(
        root, fat_entries={10: 0, sub_cluster: 0x0FFFFFFF},
        data_by_cluster={sub_cluster: subdir},
    )
    table = fat_scanner.ClusterTable(
        disk[boot.fat_offset : boot.fat_offset + boot.fat_size_bytes], masked=True
    )
    source = FakeVolume(disk)

    [item] = fat_scanner.scan_fat32(source, boot, table)
    assert item.path == "FOTOS\\_OTO.JPG"


def test_scan_fat32_folder_filter():
    root = build.fat32_directory(
        build.fat32_short_entry("A", "TXT", first_cluster=10, size=1, deleted=True),
    )
    boot, disk = _fat32_image(root, fat_entries={10: 0})
    table = fat_scanner.ClusterTable(
        disk[boot.fat_offset : boot.fat_offset + boot.fat_size_bytes], masked=True
    )
    source = FakeVolume(disk)

    assert fat_scanner.scan_fat32(source, boot, table, folder="outra pasta") == []
    assert len(fat_scanner.scan_fat32(source, boot, table, folder="")) == 1


def test_scan_fat32_ignores_deleted_subfolders():
    root = build.fat32_directory(
        build.fat32_short_entry(
            "SUMIDA", "", first_cluster=5, size=0, is_directory=True, deleted=True
        ),
    )
    boot, disk = _fat32_image(root, fat_entries={})
    table = fat_scanner.ClusterTable(
        disk[boot.fat_offset : boot.fat_offset + boot.fat_size_bytes], masked=True
    )
    source = FakeVolume(disk)

    assert fat_scanner.scan_fat32(source, boot, table) == []


# --- exFAT -------------------------------------------------------------


def _exfat_image(root_entries: bytes, fat_entries: dict | None = None):
    boot = fat.parse_exfat_boot_sector(build.exfat_boot_sector())
    disk = bytearray(boot.cluster_heap_offset + 64 * boot.cluster_size)
    if fat_entries:
        table_bytes = build.exfat_table(fat_entries)
        disk[boot.fat_offset : boot.fat_offset + len(table_bytes)] = table_bytes
    root_offset = fat.exfat_cluster_offset(boot, boot.root_cluster)
    disk[root_offset : root_offset + len(root_entries)] = root_entries
    return boot, bytes(disk)


def test_scan_exfat_finds_deleted_file_with_no_fat_chain():
    root = build.exfat_directory(
        build.exfat_bitmap_entry(first_cluster=60, length=8),
        build.exfat_entry_set("video.mp4", first_cluster=10, size=100, deleted=True, no_fat_chain=True),
    )
    boot, disk = _exfat_image(root)
    disk = bytearray(disk)
    # Bitmap: todo zero = todo cluster livre.
    bitmap_offset = fat.exfat_cluster_offset(boot, 60)
    disk[bitmap_offset : bitmap_offset + 8] = bytes(8)
    source = FakeVolume(bytes(disk))
    table = fat_scanner.ClusterTable(b"", masked=False)

    bitmap = fat_scanner.read_exfat_bitmap(source, boot, table)
    [item] = fat_scanner.scan_exfat(source, boot, table, bitmap)

    assert item.name == "video.mp4"
    assert item.classification == scanner.PROVAVEL


def test_scan_exfat_marks_occupied_cluster_as_perdido():
    root = build.exfat_directory(
        build.exfat_bitmap_entry(first_cluster=60, length=8),
        build.exfat_entry_set("video.mp4", first_cluster=10, size=100, deleted=True, no_fat_chain=True),
    )
    boot, disk = _exfat_image(root)
    disk = bytearray(disk)
    bitmap_offset = fat.exfat_cluster_offset(boot, 60)
    # Bit 0 do bitmap = cluster 2; cluster 10 cai no byte 1, bit 0.
    disk[bitmap_offset : bitmap_offset + 8] = bytes([0, 0b0000_0001]) + bytes(6)
    source = FakeVolume(bytes(disk))
    table = fat_scanner.ClusterTable(b"", masked=False)

    bitmap = fat_scanner.read_exfat_bitmap(source, boot, table)
    [item] = fat_scanner.scan_exfat(source, boot, table, bitmap)
    assert item.classification == scanner.PERDIDO


def test_scan_exfat_recurses_into_subfolders():
    sub_cluster = 5
    subdir_offset_cluster = sub_cluster
    root = build.exfat_directory(
        build.exfat_entry_set(
            "Fotos", first_cluster=sub_cluster, size=0, is_directory=True, no_fat_chain=True
        ),
    )
    boot, disk = _exfat_image(root)
    disk = bytearray(disk)
    subdir = build.exfat_directory(
        build.exfat_entry_set("foto.jpg", first_cluster=20, size=1, deleted=True, no_fat_chain=True)
    )
    sub_offset = fat.exfat_cluster_offset(boot, subdir_offset_cluster)
    disk[sub_offset : sub_offset + len(subdir)] = subdir
    source = FakeVolume(bytes(disk))
    table = fat_scanner.ClusterTable(b"", masked=False)

    [item] = fat_scanner.scan_exfat(source, boot, table, None)
    assert item.path == "Fotos\\foto.jpg"

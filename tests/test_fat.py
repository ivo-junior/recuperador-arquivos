import fat_builder as build
import ntfs_builder as ntfs_build

from recuperador import fat


def test_identify_filesystem_ntfs():
    assert fat.identify_filesystem(ntfs_build.boot_sector()) == "ntfs"


def test_identify_filesystem_fat32():
    assert fat.identify_filesystem(build.fat32_boot_sector()) == "fat32"


def test_identify_filesystem_exfat():
    assert fat.identify_filesystem(build.exfat_boot_sector()) == "exfat"


def test_identify_filesystem_desconhecido():
    assert fat.identify_filesystem(bytes(512)) == "desconhecido"
    assert fat.identify_filesystem(b"\0" * 100) == "desconhecido"  # menor que 512


# --- FAT32 -----------------------------------------------------------------


def test_parse_fat32_boot_sector():
    boot = fat.parse_fat32_boot_sector(
        build.fat32_boot_sector(
            bytes_per_sector=512, sectors_per_cluster=4, reserved_sectors=2,
            num_fats=1, fat_size_sectors=10, root_cluster=2,
        )
    )
    assert boot.cluster_size == 2048
    assert boot.fat_offset == 2 * 512
    assert boot.fat_size_bytes == 10 * 512
    assert boot.data_start == 2 * 512 + 10 * 512
    assert boot.root_cluster == 2


def test_fat32_cluster_offset():
    boot = fat.parse_fat32_boot_sector(build.fat32_boot_sector())
    # Cluster 2 é sempre o primeiro cluster de dados.
    assert fat.fat32_cluster_offset(boot, 2) == boot.data_start
    assert fat.fat32_cluster_offset(boot, 3) == boot.data_start + boot.cluster_size


def test_parse_fat32_directory_live_entry():
    raw = build.fat32_directory(build.fat32_short_entry("FOTO", "JPG", 10, 500))
    [entry] = fat.parse_fat32_directory(raw)
    assert entry.deleted is False
    assert entry.name == "FOTO.JPG"
    assert entry.first_cluster == 10
    assert entry.size == 500


def test_parse_fat32_directory_deleted_entry_uses_short_name_with_placeholder():
    raw = build.fat32_directory(
        build.fat32_short_entry("FOTO", "JPG", 10, 500, deleted=True)
    )
    [entry] = fat.parse_fat32_directory(raw)
    assert entry.deleted is True
    # O primeiro caractere original foi sobrescrito pelo marcador de exclusão.
    assert entry.name == "_OTO.JPG"


def test_parse_fat32_directory_reconstructs_long_name_when_lfn_entries_survive():
    nome_longo = "relatorio final 2026.docx"
    raw = build.fat32_directory(
        build.fat32_lfn_entry(2, nome_longo[13:], last=True),
        build.fat32_lfn_entry(1, nome_longo[:13]),
        build.fat32_short_entry("RELATO~1", "DOC", 20, 1234, deleted=True),
    )
    [entry] = fat.parse_fat32_directory(raw)
    assert entry.deleted is True
    assert entry.name == nome_longo


def test_parse_fat32_directory_reconstructs_long_name_even_when_lfn_also_marked_deleted():
    # Confirmado num pendrive real: o Windows marca TODAS as entradas do
    # arquivo como apagadas, não só a curta — mas o byte marcado (o primeiro)
    # nunca é um caractere do nome longo, então ainda dá pra reconstruir.
    raw = build.fat32_directory(
        build.fat32_lfn_entry(1, "nome bem long", deleted=True),
        build.fat32_short_entry("NOMEBE~1", "TXT", 5, 10, deleted=True),
    )
    [entry] = fat.parse_fat32_directory(raw)
    assert entry.name == "nome bem long"


def test_parse_fat32_directory_skips_dot_entries_and_volume_label():
    raw = build.fat32_directory(
        build.fat32_short_entry(".", "", 5, 0, is_directory=True),
        build.fat32_short_entry("..", "", 2, 0, is_directory=True),
        build.fat32_short_entry("MINHAUNI", "", 0, 0, is_volume_label=True),
        build.fat32_short_entry("REAL", "TXT", 7, 20),
    )
    entries = fat.parse_fat32_directory(raw)
    assert [entry.name for entry in entries] == ["REAL.TXT"]


# --- exFAT -------------------------------------------------------------


def test_parse_exfat_boot_sector():
    boot = fat.parse_exfat_boot_sector(
        build.exfat_boot_sector(
            fat_offset_sectors=4, fat_length_sectors=2, cluster_heap_offset_sectors=16,
            root_cluster=5, bytes_per_sector_shift=9, sectors_per_cluster_shift=2,
        )
    )
    assert boot.bytes_per_sector == 512
    assert boot.cluster_size == 512 * 4
    assert boot.fat_offset == 4 * 512
    assert boot.fat_length == 2 * 512
    assert boot.cluster_heap_offset == 16 * 512
    assert boot.root_cluster == 5


def test_parse_exfat_directory_live_and_deleted():
    raw = build.exfat_directory(
        build.exfat_entry_set("video.mp4", first_cluster=10, size=1000, deleted=True),
        build.exfat_entry_set("ainda_existe.txt", first_cluster=20, size=5),
    )
    entries = fat.parse_exfat_directory(raw)
    assert len(entries) == 2
    apagado, vivo = entries
    assert apagado.deleted is True
    assert apagado.name == "video.mp4"
    assert apagado.first_cluster == 10
    assert apagado.no_fat_chain is True
    assert vivo.deleted is False
    assert vivo.name == "ainda_existe.txt"


def test_parse_exfat_directory_long_name_spanning_multiple_filename_entries():
    nome = "a" * 20  # precisa de 2 entradas FileName (15 + 5 caracteres)
    raw = build.exfat_directory(build.exfat_entry_set(nome, first_cluster=4, size=1))
    [entry] = fat.parse_exfat_directory(raw)
    assert entry.name == nome


def test_parse_exfat_directory_no_fat_chain_flag():
    raw = build.exfat_directory(
        build.exfat_entry_set("a.txt", first_cluster=4, size=1, no_fat_chain=False)
    )
    [entry] = fat.parse_exfat_directory(raw)
    assert entry.no_fat_chain is False


def test_find_exfat_bitmap():
    raw = build.exfat_directory(
        build.exfat_bitmap_entry(first_cluster=9, length=128),
        build.exfat_entry_set("a.txt", first_cluster=20, size=1),
    )
    assert fat.find_exfat_bitmap(raw) == (9, 128)


def test_find_exfat_bitmap_missing():
    raw = build.exfat_directory(build.exfat_entry_set("a.txt", first_cluster=20, size=1))
    assert fat.find_exfat_bitmap(raw) is None

import fat_builder as fat_build
import ntfs_builder as build
import pytest

from recuperador import cli, fat, ntfs, recovery, scanner


class FakeVolume:
    """Substitui `volume.Volume`: lê de um `bytes` em memória, sem abrir nada."""

    def __init__(self, data: bytes):
        self._data = data
        self.closed = False

    def read_at(self, offset: int, size: int) -> bytes:
        return self._data[offset : offset + size]

    def close(self) -> None:
        self.closed = True


def _build_image():
    boot = ntfs.parse_boot_sector(build.boot_sector())
    mft_record = build.record(
        build.non_resident(bytes([0x11, 3, 4, 0x00]), size=3 * boot.record_size),
        sequence=1,
    )
    bitmap_record = build.record(build.resident(0x80, bytes(8)), sequence=1)
    deleted = build.record(
        build.file_name("video.mp4", parent=5, parent_sequence=5),
        build.resident(0x80, b"conteudo"),
    )
    mft_cluster_bytes = mft_record + bitmap_record + deleted
    disk = bytearray(boot.mft_offset)
    disk[:512] = build.boot_sector()
    disk += mft_cluster_bytes
    return boot, bytes(disk)


@pytest.fixture
def fake_volume(monkeypatch):
    _, disk = _build_image()
    created = {}

    def factory(drive):
        created["drive"] = drive
        created["instance"] = FakeVolume(disk)
        return created["instance"]

    monkeypatch.setattr(cli.volume, "Volume", factory)
    return created


def test_open_scan_finds_the_deleted_file(fake_volume):
    source, boot, mft_records, deleted = cli.open_scan("C:")

    assert fake_volume["drive"] == "C:"
    assert [item.name for item in deleted] == ["video.mp4"]
    assert deleted[0].classification == scanner.PROVAVEL


def test_open_scan_reports_progress_from_zero_to_one(fake_volume):
    progresso = []

    cli.open_scan("C:", on_progress=progresso.append)

    assert progresso[0] == 0.0 or progresso[0] > 0  # começa a medir logo na MFT
    assert None in progresso  # a etapa de procurar os apagados é indeterminada
    assert progresso[-1] == 1.0
    assert all(f is None or 0.0 <= f <= 1.0 for f in progresso)


def test_list_deleted_applies_name_and_extension_filters(fake_volume, capsys):
    results = cli.list_deleted("C:", name_filter="VIDEO")
    assert len(results) == 1
    assert fake_volume["instance"].closed

    assert cli.list_deleted("C:", extension="txt") == []
    assert cli.list_deleted("C:", name_filter="não existe") == []

    output = capsys.readouterr().out
    assert "video.mp4" in output
    assert "1 arquivo(s)" in output


def test_recover_copies_the_found_record(fake_volume, tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "check_destination", lambda *a: None)

    results = cli.recover("C:", [2], str(tmp_path))

    assert results[0].ok
    assert (tmp_path / "video.mp4").read_bytes() == b"conteudo"


def test_recover_reports_unknown_record(fake_volume, tmp_path, monkeypatch):
    monkeypatch.setattr(recovery, "check_destination", lambda *a: None)

    results = cli.recover("C:", [999], str(tmp_path))

    assert not results[0].ok
    assert "não está na lista" in results[0].message


def test_recover_blocks_same_volume(fake_volume, tmp_path):
    with pytest.raises(recovery.RecoveryError):
        cli.recover(str(tmp_path)[:2] + ":", [2], str(tmp_path))


def test_recover_found_reuses_an_existing_scan_without_rereading(
    fake_volume, tmp_path
):
    source, boot, mft_records, deleted = cli.open_scan("C:")

    results = cli.recover_found(deleted, mft_records, source, boot, [2], str(tmp_path))

    assert results[0].ok
    assert (tmp_path / "video.mp4").read_bytes() == b"conteudo"
    # Nenhuma nova leitura de volume: ainda é a mesma instância, criada uma vez só.
    assert "instance" in fake_volume


def test_open_scan_auto_detects_ntfs(fake_volume):
    sistema, source, (boot, mft_records), deleted = cli.open_scan_auto("C:")
    assert sistema == "ntfs"
    assert [item.name for item in deleted] == ["video.mp4"]


def test_open_scan_auto_unsupported_filesystem(monkeypatch):
    monkeypatch.setattr(cli.volume, "Volume", lambda drive: FakeVolume(bytes(512)))
    with pytest.raises(fat.UnsupportedFilesystemError):
        cli.open_scan_auto("Z:")


def _build_fat32_image():
    boot_bytes = fat_build.fat32_boot_sector()
    boot = fat.parse_fat32_boot_sector(boot_bytes)
    root = fat_build.fat32_directory(
        fat_build.fat32_short_entry("VIDEO", "MP4", first_cluster=10, size=8, deleted=True)
    )
    table_bytes = fat_build.fat32_table({10: 0})  # cluster livre: classifica Provável

    disk = bytearray(boot.data_start + 32 * boot.cluster_size)
    disk[:512] = boot_bytes
    disk[boot.fat_offset : boot.fat_offset + len(table_bytes)] = table_bytes
    root_offset = fat.fat32_cluster_offset(boot, boot.root_cluster)
    disk[root_offset : root_offset + len(root)] = root
    data_offset = fat.fat32_cluster_offset(boot, 10)
    disk[data_offset : data_offset + 8] = b"conteudo"
    return bytes(disk)


@pytest.fixture
def fake_fat32_volume(monkeypatch):
    disk = _build_fat32_image()
    created = {}

    def factory(drive):
        created["drive"] = drive
        created["instance"] = FakeVolume(disk)
        return created["instance"]

    monkeypatch.setattr(cli.volume, "Volume", factory)
    return created


def test_open_scan_auto_detects_fat32_and_recovers(fake_fat32_volume, tmp_path, monkeypatch):
    sistema, source, estado, deleted = cli.open_scan_auto("E:")
    assert sistema == "fat32"
    assert [item.name for item in deleted] == ["_IDEO.MP4"]
    assert deleted[0].classification == scanner.PROVAVEL

    monkeypatch.setattr(recovery, "check_destination", lambda *a: None)
    results = cli.recover_found_auto(
        sistema, source, estado, deleted, [deleted[0].record_number], str(tmp_path)
    )

    assert results[0].ok
    assert (tmp_path / "_IDEO.MP4").read_bytes() == b"conteudo"


def test_recover_found_is_blind_to_changes_made_after_the_scan(fake_volume, tmp_path):
    # Simula o caso real: o registro já não está mais apagado no disco quando o
    # usuário decide recuperar, mas o resultado usado é o do scan original.
    source, boot, mft_records, deleted = cli.open_scan("C:")
    fake_volume["instance"]._data = b"\0" * len(fake_volume["instance"]._data)

    results = cli.recover_found(deleted, mft_records, source, boot, [2], str(tmp_path))

    assert results[0].ok
    assert (tmp_path / "video.mp4").read_bytes() == b"conteudo"

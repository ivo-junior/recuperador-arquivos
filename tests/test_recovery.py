import pytest

import ntfs_builder as build
from recuperador import fat_scanner, ntfs, recovery, scanner


class FakeSource:
    def __init__(self, data: bytes):
        self._data = data

    def read_at(self, offset: int, size: int) -> bytes:
        return self._data[offset : offset + size]


BOOT = ntfs.parse_boot_sector(build.boot_sector())


def make_deleted(record_number=10, name="video.mp4", size=8):
    return scanner.DeletedFile(
        record_number=record_number,
        name=name,
        path=f"Downloads\\{name}",
        size=size,
        modified=None,
        classification=scanner.PROVAVEL,
    )


# --- check_destination (NFR-2 / AC-3) --------------------------------------


@pytest.mark.parametrize(
    "source,destination",
    [("C:", "C:\\backup"), ("C:\\", "c:\\backup"), ("C:", "C:")],
)
def test_same_volume_is_blocked(source, destination):
    with pytest.raises(recovery.RecoveryError, match="volume diferente"):
        recovery.check_destination(source, destination)


def test_different_volume_is_allowed():
    recovery.check_destination("C:", "D:\\backup")  # não levanta


def test_relative_destination_is_resolved_to_its_real_drive(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source_drive = tmp_path.drive  # mesma unidade do diretório de teste
    with pytest.raises(recovery.RecoveryError):
        recovery.check_destination(source_drive, "uma_pasta_relativa")


# --- recover_file: dados residentes -----------------------------------------


def test_recover_resident_file(tmp_path):
    raw = build.record(build.resident(0x80, b"conteudo"))
    record = ntfs.parse_record(raw)

    result = recovery.recover_file(make_deleted(), None, BOOT, record, tmp_path)

    assert result.ok
    assert result.saved_as == tmp_path / "video.mp4"
    assert result.saved_as.read_bytes() == b"conteudo"


# --- recover_file: dados não residentes (AC-4: tamanho igual ao original) --


def test_recover_non_resident_file_matches_original_size(tmp_path):
    content = b"x" * 5000  # menor que um cluster inteiro (4096 * 2)
    source = FakeSource(content.ljust(2 * BOOT.cluster_size, b"\xff"))
    raw = build.record(
        build.non_resident(bytes([0x11, 2, 0, 0x00]), size=len(content))
    )
    record = ntfs.parse_record(raw)

    result = recovery.recover_file(
        make_deleted(size=len(content)), source, BOOT, record, tmp_path
    )

    assert result.ok
    saved = result.saved_as.read_bytes()
    assert len(saved) == len(content)
    assert saved == content  # sem sobra do fim do último cluster


def test_recover_handles_sparse_runs(tmp_path):
    content = b"AAAA"
    source = FakeSource(content.ljust(BOOT.cluster_size, b"\0"))
    size = BOOT.cluster_size + len(content)
    raw = build.record(
        build.non_resident(bytes([0x01, 1, 0x11, 1, 0, 0x00]), size=size)
    )
    record = ntfs.parse_record(raw)

    result = recovery.recover_file(make_deleted(size=size), source, BOOT, record, tmp_path)

    assert result.saved_as.read_bytes() == bytes(BOOT.cluster_size) + content


# --- recover_file: casos de falha -------------------------------------------


def test_recover_never_overwrites_existing_file(tmp_path):
    existing = tmp_path / "video.mp4"
    existing.write_bytes(b"original do usuario")
    raw = build.record(build.resident(0x80, b"novo"))

    result = recovery.recover_file(
        make_deleted(), None, BOOT, ntfs.parse_record(raw), tmp_path
    )

    assert not result.ok
    assert existing.read_bytes() == b"original do usuario"


def test_recover_without_data_stream_fails_cleanly(tmp_path):
    raw = build.record(build.file_name("sem_conteudo.bin"))

    result = recovery.recover_file(
        make_deleted(name="sem_conteudo.bin"),
        None,
        BOOT,
        ntfs.parse_record(raw),
        tmp_path,
    )

    assert not result.ok
    assert not (tmp_path / "sem_conteudo.bin").exists()


# --- recover_fat_file (FAT32/exFAT) -----------------------------------------


def make_deleted_fat(record_number=1, name="foto.jpg", size=10, first_cluster=10, clusters_needed=1):
    return fat_scanner.DeletedFatFile(
        record_number=record_number,
        name=name,
        path=f"DCIM\\{name}",
        size=size,
        modified=None,
        classification=scanner.PROVAVEL,
        first_cluster=first_cluster,
        clusters_needed=clusters_needed,
    )


def test_recover_fat_file_copies_contiguous_clusters(tmp_path):
    cluster_size = 16
    content = b"0123456789"  # 10 bytes, menos que um cluster inteiro de 16
    source = FakeSource(content.ljust(cluster_size, b"\xff"))

    def offset(cluster: int) -> int:
        return 0  # um único cluster sintético nesse teste

    result = recovery.recover_fat_file(
        make_deleted_fat(size=len(content)), source, cluster_size, offset, tmp_path
    )

    assert result.ok
    assert result.saved_as.read_bytes() == content


def test_recover_fat_file_spans_multiple_clusters_writes_full_size(tmp_path):
    cluster_size = 4
    data = b"AAAA" + b"BBBB" + b"CC\xff\xff"  # o último cluster tem sobra
    source = FakeSource(data)

    def offset(cluster: int) -> int:
        return (cluster - 10) * cluster_size

    result = recovery.recover_fat_file(
        make_deleted_fat(size=10, first_cluster=10, clusters_needed=3),
        source, cluster_size, offset, tmp_path,
    )

    assert result.ok
    assert result.saved_as.read_bytes() == b"AAAABBBBCC"  # sem a sobra do último cluster


def test_recover_fat_file_never_overwrites_existing_file(tmp_path):
    existing = tmp_path / "foto.jpg"
    existing.write_bytes(b"original do usuario")
    source = FakeSource(b"novo contyeudo")

    result = recovery.recover_fat_file(
        make_deleted_fat(), source, 16, lambda c: 0, tmp_path
    )

    assert not result.ok
    assert existing.read_bytes() == b"original do usuario"

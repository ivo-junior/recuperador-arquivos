from datetime import datetime, timezone

import ntfs_builder as build
import pytest

from recuperador import ntfs


def test_boot_sector_geometry():
    boot = ntfs.parse_boot_sector(build.boot_sector())

    assert boot.cluster_size == 4096
    assert boot.record_size == 1024
    assert boot.mft_offset == 4 * 4096
    assert boot.total_clusters == 256


def test_boot_sector_record_size_in_clusters():
    boot = ntfs.parse_boot_sector(
        build.boot_sector(sectors_per_cluster=2, record_size_code=1)
    )

    assert boot.record_size == 1024


def test_boot_sector_rejects_other_filesystem():
    with pytest.raises(ntfs.NtfsError):
        ntfs.parse_boot_sector(b"\0" * 512)


def test_data_runs_with_negative_offset_and_sparse():
    # 3 clusters em 100; 2 esparsos; 1 cluster 10 antes do anterior.
    runs = bytes([0x11, 3, 100, 0x01, 2, 0x11, 1, 0xF6, 0x00])

    assert ntfs.decode_data_runs(runs) == [(100, 3), (None, 2), (90, 1)]


def test_data_runs_truncated():
    with pytest.raises(ntfs.NtfsError):
        ntfs.decode_data_runs(bytes([0x21, 3]))


def test_deleted_file_with_resident_data():
    filetime = 133_000_000_000_000_000
    raw = build.record(
        build.standard_information(filetime),
        build.file_name("VIDEO~1.MP4", namespace=2),
        build.file_name("video de férias.mp4", parent=40, parent_sequence=3),
        build.resident(0x80, b"conteudo"),
        sequence=7,
    )

    record = ntfs.parse_record(raw)

    assert not record.in_use
    assert not record.is_directory
    assert record.sequence == 7
    assert record.name.name == "video de férias.mp4"
    assert (record.name.parent, record.name.parent_sequence) == (40, 3)
    assert record.modified.year == 2022
    assert record.modified.tzinfo == timezone.utc
    assert record.data.resident == b"conteudo"
    assert record.data.size == 8


def test_non_resident_data():
    raw = build.record(
        build.file_name("a.bin"),
        build.non_resident(bytes([0x11, 2, 50, 0x00]), size=5000, initialized=4096),
    )

    data = ntfs.parse_record(raw).data

    assert data.resident is None
    assert data.runs == [(50, 2)]
    assert (data.size, data.initialized_size) == (5000, 4096)


def test_named_stream_is_not_the_file_content():
    raw = build.record(build.resident(0x80, b"zone", name="Zone.Identifier"))

    assert ntfs.parse_record(raw).data is None


@pytest.mark.parametrize("flags", [0x0001, 0x4000])
def test_compressed_or_encrypted_is_unsupported(flags):
    raw = build.record(build.non_resident(b"\0", size=1, flags=flags))

    assert ntfs.parse_record(raw).unsupported


def test_attribute_list_is_unsupported():
    assert ntfs.parse_record(build.record(build.attribute_list())).unsupported


def test_directory_in_use():
    record = ntfs.parse_record(
        build.record(build.file_name("Downloads"), in_use=True, directory=True)
    )

    assert record.in_use and record.is_directory


def test_never_used_record_is_ignored():
    assert ntfs.parse_record(b"\0" * 1024) is None


def test_torn_record_fails_fixup():
    raw = bytearray(build.record(build.file_name("a")))
    raw[510:512] = b"\xaa\xaa"

    with pytest.raises(ntfs.NtfsError):
        ntfs.parse_record(bytes(raw))


def test_corrupt_attribute_length():
    raw = bytearray(build.record(build.file_name("a")))
    raw[60:64] = (5000).to_bytes(4, "little")

    with pytest.raises(ntfs.NtfsError):
        ntfs.parse_record(bytes(raw))


def test_filetime_out_of_range_is_discarded():
    raw = build.record(build.standard_information(2**64 - 1))

    assert ntfs.parse_record(raw).modified is None


def test_filetime_epoch():
    assert ntfs.filetime_to_datetime(116_444_736_000_000_000) == datetime(
        1970, 1, 1, tzinfo=timezone.utc
    )

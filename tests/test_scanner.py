import ntfs_builder as build

from recuperador import ntfs, scanner


class FakeSource:
    """Volume falso: um `bytes` indexável por posição, sem tocar disco."""

    def __init__(self, data: bytes):
        self._data = data

    def read_at(self, offset: int, size: int) -> bytes:
        return self._data[offset : offset + size]


def make_bitmap(allocated_clusters):
    """Bitmap com 64 clusters; os de `allocated_clusters` marcados como em uso."""
    data = bytearray(8)
    for cluster in allocated_clusters:
        data[cluster // 8] |= 1 << (cluster % 8)
    return scanner.Bitmap(bytes(data))


BOOT = ntfs.parse_boot_sector(build.boot_sector())  # cluster_size = 4096


# --- Bitmap -------------------------------------------------------------


def test_bitmap_bit_order():
    bitmap = make_bitmap({0, 8, 15})

    assert not bitmap.is_free(0)
    assert bitmap.is_free(1)
    assert not bitmap.is_free(8)
    assert not bitmap.is_free(15)
    assert bitmap.is_free(14)


def test_bitmap_cluster_outside_map_is_treated_as_allocated():
    assert not make_bitmap(set()).is_free(1000)


# --- classify -------------------------------------------------------------


def test_resident_data_is_always_provavel():
    data = ntfs.DataStream(size=4, initialized_size=4, resident=b"abcd")

    assert scanner.classify(data, make_bitmap(set()), None, BOOT) == scanner.PROVAVEL


def test_no_data_stream_is_perdido():
    assert scanner.classify(None, make_bitmap(set()), None, BOOT) == scanner.PERDIDO


def test_sparse_only_is_provavel_without_reading_source():
    data = ntfs.DataStream(size=4096, initialized_size=4096, runs=[(None, 1)])

    assert scanner.classify(data, make_bitmap(set()), None, BOOT) == scanner.PROVAVEL


def test_all_clusters_reallocated_is_perdido():
    data = ntfs.DataStream(size=4096, initialized_size=4096, runs=[(10, 2)])

    assert (
        scanner.classify(data, make_bitmap({10, 11}), None, BOOT) == scanner.PERDIDO
    )


def test_some_clusters_free_is_parcial():
    data = ntfs.DataStream(size=4096, initialized_size=4096, runs=[(10, 2)])

    assert scanner.classify(data, make_bitmap({10}), None, BOOT) == scanner.PARCIAL


def test_all_free_with_content_is_provavel():
    data = ntfs.DataStream(size=4096, initialized_size=4096, runs=[(1, 1)])
    source = FakeSource(b"\0" * 4096 + b"conteudo".ljust(4096, b"\0"))

    assert (
        scanner.classify(data, make_bitmap(set()), source, BOOT) == scanner.PROVAVEL
    )


def test_all_free_but_zeroed_is_perdido():
    data = ntfs.DataStream(size=4096, initialized_size=4096, runs=[(1, 1)])
    source = FakeSource(b"\0" * 8192)

    assert scanner.classify(data, make_bitmap(set()), source, BOOT) == scanner.PERDIDO


def test_trim_zeros_clusters_gradually_not_all_at_once():
    # Caso real observado: SSD com TRIM zera os clusters aos poucos. Se só o
    # primeiro cluster estiver zerado, mas um cluster mais à frente ainda tiver
    # conteúdo, o arquivo não pode ser dado como Perdido.
    cluster_size = BOOT.cluster_size
    clusters = [bytes(cluster_size) for _ in range(24)] + [b"sobrou".ljust(cluster_size, b"\0")]
    source = FakeSource(b"".join(clusters))
    data = ntfs.DataStream(size=25 * cluster_size, initialized_size=25 * cluster_size, runs=[(0, 25)])

    assert scanner.classify(data, make_bitmap(set()), source, BOOT) == scanner.PROVAVEL


def test_all_clusters_genuinely_zero_across_the_whole_sample_is_perdido():
    cluster_size = BOOT.cluster_size
    source = FakeSource(bytes(cluster_size * 25))
    data = ntfs.DataStream(size=25 * cluster_size, initialized_size=25 * cluster_size, runs=[(0, 25)])

    assert scanner.classify(data, make_bitmap(set()), source, BOOT) == scanner.PERDIDO


# --- original_path --------------------------------------------------------


def test_path_resolves_through_two_directories():
    index = {
        6: scanner.DirEntry("Downloads", sequence=3, parent=5, parent_sequence=5),
        7: scanner.DirEntry("Filmes", sequence=2, parent=6, parent_sequence=3),
    }
    name = ntfs.FileName("video.mp4", parent=7, parent_sequence=2, namespace=1)

    assert scanner.original_path(name, index) == "Downloads\\Filmes\\video.mp4"


def test_path_direct_child_of_root():
    name = ntfs.FileName("raiz.txt", parent=5, parent_sequence=5, namespace=1)

    assert scanner.original_path(name, {}) == "raiz.txt"


def test_path_is_orphan_when_sequence_does_not_match():
    index = {6: scanner.DirEntry("Downloads", sequence=3, parent=5, parent_sequence=5)}
    # A referência do arquivo aponta para a sequência 1, mas o diretório está na 3:
    # o número do registro foi reaproveitado para outra pasta.
    name = ntfs.FileName("a.txt", parent=6, parent_sequence=1, namespace=1)

    assert scanner.original_path(name, index) == "<órfão>\\a.txt"


def test_path_is_orphan_when_parent_is_missing():
    name = ntfs.FileName("a.txt", parent=99, parent_sequence=1, namespace=1)

    assert scanner.original_path(name, {}) == "<órfão>\\a.txt"


def test_path_breaks_cycles():
    index = {
        6: scanner.DirEntry("A", sequence=1, parent=7, parent_sequence=1),
        7: scanner.DirEntry("B", sequence=1, parent=6, parent_sequence=1),
    }
    name = ntfs.FileName("a.txt", parent=6, parent_sequence=1, namespace=1)

    assert scanner.original_path(name, index) == "<órfão>\\B\\A\\a.txt"


# --- read_cluster_run / read_mft_records -----------------------------------


def test_read_cluster_run_mixes_real_and_sparse():
    source = FakeSource(b"A" * 4096 + b"B" * 4096)

    result = scanner.read_cluster_run(source, BOOT, [(0, 1), (None, 1), (1, 1)])

    assert result == b"A" * 4096 + b"\0" * 4096 + b"B" * 4096


def test_read_cluster_run_never_reads_past_the_declared_limit():
    # Um data run decodificado errado (mais provável num disco real, cheio de
    # anos de uso, do que nos dados sintéticos) não pode pedir para ler muito
    # além do tamanho real do atributo.
    class CountingSource:
        def __init__(self, data: bytes):
            self._data = data
            self.bytes_read = 0

        def read_at(self, offset: int, size: int) -> bytes:
            self.bytes_read += size
            return self._data[offset : offset + size]

    # "Decodificado errado": um run enorme, de propósito, bem maior que o
    # limite declarado (um `$MFT` ou `$Bitmap` real nunca pediria isso).
    source = CountingSource(b"X" * (4096 * 5))
    runs = [(0, 1_000_000)]

    result = scanner.read_cluster_run(source, BOOT, runs, limit=4096 * 2)

    assert len(result) == 4096 * 2
    assert source.bytes_read == 4096 * 2


def test_read_cluster_run_limit_stops_across_several_runs():
    source = FakeSource(b"A" * 4096 + b"B" * 4096 + b"C" * 4096)

    result = scanner.read_cluster_run(
        source, BOOT, [(0, 1), (1, 1), (2, 1)], limit=4096 + 100
    )

    assert result == b"A" * 4096 + b"B" * 100


def test_read_cluster_run_reports_progress_per_chunk():
    source = FakeSource(b"A" * 4096 + b"B" * 4096)
    lidos = []

    scanner.read_cluster_run(source, BOOT, [(0, 1), (1, 1)], on_chunk=lidos.append)

    assert lidos == [4096, 8192]


def test_read_mft_records_follows_mft_data_runs_and_skips_corrupt():
    # $MFT (registro 0) fica no cluster 4 (offset do boot), com DATA não residente
    # apontando para os próprios clusters 4 e 5 (4 registros no total).
    mft_record = build.record(
        build.non_resident(
            bytes([0x11, 2, 4, 0x00]), size=4 * BOOT.record_size
        ),
        sequence=1,
    )
    directory = build.record(build.file_name("Downloads"), in_use=True, directory=True)
    deleted = build.record(build.file_name("a.txt"))
    torn = bytearray(build.record(build.file_name("b.txt")))
    torn[510:512] = b"\xaa\xaa"  # quebra o fixup: registro gravado pela metade.

    mft_cluster_bytes = (
        mft_record
        + directory
        + deleted
        + bytes(torn)
    )
    disk = bytearray(BOOT.mft_offset)
    disk += mft_cluster_bytes
    source = FakeSource(bytes(disk))

    avisos = []
    records = scanner.read_mft_records(
        source, BOOT, on_start=lambda size, run_count: avisos.append((size, run_count))
    )

    assert [number for number, _ in records] == [0, 1, 2, 3]
    assert records[1][1].name.name == "Downloads"
    assert records[2][1].name.name == "a.txt"
    assert records[3][1] is None
    assert avisos == [(4 * BOOT.record_size, 1)]


# --- scan -------------------------------------------------------------------


def _records_for_scan():
    downloads = build.record(
        build.file_name("Downloads", parent=5, parent_sequence=5),
        in_use=True,
        directory=True,
        sequence=3,
    )
    video = build.record(
        build.file_name("video.mp4", parent=6, parent_sequence=3),
        build.resident(0x80, b"conteudo"),
    )
    fragmentado = build.record(
        build.file_name("grande.zip", parent=6, parent_sequence=3),
        build.attribute_list(),
    )
    raiz = build.record(
        build.file_name("raiz.txt", parent=5, parent_sequence=5),
        build.resident(0x80, b"x"),
    )
    return [
        (6, ntfs.parse_record(downloads)),
        (10, ntfs.parse_record(video)),
        (11, ntfs.parse_record(fragmentado)),
        (12, ntfs.parse_record(raiz)),
    ]


def test_scan_lists_deleted_files_with_path_and_classification():
    results = scanner.scan(_records_for_scan(), make_bitmap(set()), None, BOOT)

    by_number = {item.record_number: item for item in results}
    assert by_number[10].path == "Downloads\\video.mp4"
    assert by_number[10].classification == scanner.PROVAVEL
    assert by_number[11].classification == scanner.NAO_SUPORTADO
    assert by_number[12].path == "raiz.txt"
    assert 6 not in by_number  # diretórios não entram na listagem


def test_scan_filters_by_folder():
    results = scanner.scan(
        _records_for_scan(), make_bitmap(set()), None, BOOT, folder="Downloads"
    )

    assert {item.record_number for item in results} == {10, 11}

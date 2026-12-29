"""Encontra arquivos apagados, monta o caminho original e os classifica."""

from dataclasses import dataclass
from datetime import datetime

from . import ntfs

MFT_RECORD = 0
ROOT_RECORD = 5

PROVAVEL = "Provável"
PARCIAL = "Parcial"
PERDIDO = "Perdido"
NAO_SUPORTADO = "Não suportado"

ORPHAN = "<órfão>"


class ScanError(Exception):
    """Falha ao localizar ou interpretar a MFT."""


@dataclass(frozen=True)
class DirEntry:
    name: str
    sequence: int
    parent: int
    parent_sequence: int


@dataclass(frozen=True)
class DeletedFile:
    record_number: int
    name: str
    path: str
    size: int
    modified: datetime | None
    classification: str


class Bitmap:
    """Envelopa o conteúdo do `$Bitmap`: um bit por cluster, 1 = alocado."""

    def __init__(self, data: bytes):
        self._data = data

    def is_free(self, cluster: int) -> bool:
        index = cluster // 8
        if index >= len(self._data):
            # Fora do mapa lido: trata como alocado, para não superestimar a chance.
            return False
        return ((self._data[index] >> (cluster % 8)) & 1) == 0


def read_cluster_run(
    source,
    boot: ntfs.BootSector,
    runs,
    limit: int | None = None,
    on_chunk=None,
) -> bytes:
    """Lê os clusters de um data run; buracos esparsos viram zeros.

    `limit`, quando dado, é o teto de bytes a ler (o tamanho real declarado
    no atributo). Sem ele, um *data run* decodificado errado — mais provável
    num disco real, cheio de anos de uso, do que nos dados sintéticos de
    teste — pode mandar ler gigabytes a mais do que deveria antes de alguém
    perceber o erro.

    `on_chunk(total_lido)`, se dado, é chamado depois de cada trecho —
    para uma interface acompanhar o progresso de uma leitura longa.
    """
    chunks = []
    total = 0
    for cluster, length in runs:
        if limit is not None and total >= limit:
            break
        extent = length * boot.cluster_size
        if limit is not None:
            extent = min(extent, limit - total)
        chunk = (
            bytes(extent)
            if cluster is None
            else source.read_at(cluster * boot.cluster_size, extent)
        )
        chunks.append(chunk)
        total += len(chunk)
        if on_chunk:
            on_chunk(total)
    return b"".join(chunks)


def read_mft_records(
    source, boot: ntfs.BootSector, on_start=None, on_chunk=None
) -> list[tuple[int, "ntfs.MftRecord | None"]]:
    """Lê todos os registros da MFT, seguindo os *data runs* do próprio `$MFT`.

    `on_start(size, run_count)`, se dado, é chamado antes da leitura em
    massa — útil para avisar, num disco real grande, o que está por vir.
    `on_chunk(total_lido)` acompanha o progresso dessa leitura.
    """
    first_raw = source.read_at(boot.mft_offset, boot.record_size)
    first = ntfs.parse_record(first_raw)
    if first is None or first.data is None:
        raise ScanError("Não foi possível ler o registro inicial da MFT ($MFT).")

    if first.data.resident is not None:
        clusters_needed = -(-first.data.size // boot.cluster_size)
        runs = [(boot.mft_offset // boot.cluster_size, clusters_needed)]
    else:
        runs = first.data.runs or []

    if on_start:
        on_start(first.data.size, len(runs))

    stream = read_cluster_run(
        source, boot, runs, limit=first.data.size, on_chunk=on_chunk
    )
    records = []
    for number in range(len(stream) // boot.record_size):
        raw = stream[number * boot.record_size : (number + 1) * boot.record_size]
        try:
            records.append((number, ntfs.parse_record(raw)))
        except ntfs.NtfsError:
            # Registro corrompido ou parcialmente sobrescrito: ignora, não aborta.
            records.append((number, None))
    return records


def build_directory_index(records) -> dict[int, DirEntry]:
    index = {}
    for number, record in records:
        if record and record.in_use and record.is_directory and record.name:
            index[number] = DirEntry(
                name=record.name.name,
                sequence=record.sequence,
                parent=record.name.parent,
                parent_sequence=record.name.parent_sequence,
            )
    return index


def original_path(name: ntfs.FileName, index: dict[int, DirEntry]) -> str:
    parts = [name.name]
    parent, expected_sequence = name.parent, name.parent_sequence
    visited = set()
    while parent != ROOT_RECORD:
        if parent in visited:
            break
        visited.add(parent)
        entry = index.get(parent)
        if entry is None or entry.sequence != expected_sequence:
            return ORPHAN + "\\" + "\\".join(reversed(parts))
        parts.append(entry.name)
        parent, expected_sequence = entry.parent, entry.parent_sequence
    else:
        return "\\".join(reversed(parts))
    return ORPHAN + "\\" + "\\".join(reversed(parts))


def classify(
    data: ntfs.DataStream | None, bitmap: Bitmap, source, boot: ntfs.BootSector
) -> str:
    if data is None:
        return PERDIDO
    if data.resident is not None:
        return PROVAVEL

    real_clusters = [
        cluster
        for start, length in data.runs or []
        if start is not None
        for cluster in range(start, start + length)
    ]
    if not real_clusters:
        # Só há trechos esparsos: os dados são zeros garantidos, nada a reler.
        return PROVAVEL

    free = [cluster for cluster in real_clusters if bitmap.is_free(cluster)]
    if not free:
        return PERDIDO
    if len(free) < len(real_clusters):
        return PARCIAL

    # Um SSD com TRIM zera os clusters aos poucos, não todos de uma vez: olhar só
    # o primeiro cluster erra para "Perdido" arquivos que ainda têm dado em outra
    # parte. Por isso a amostra é espalhada pelo arquivo inteiro.
    return PERDIDO if _every_sample_is_zero(real_clusters, source, boot) else PROVAVEL


SAMPLE_LIMIT = 8


def _spread_sample(clusters: list[int], limit: int = SAMPLE_LIMIT) -> list[int]:
    """Clusters espalhados do início ao fim, sempre incluindo as duas pontas."""
    if len(clusters) <= limit:
        return clusters
    step = (len(clusters) - 1) / (limit - 1)
    indices = {round(index * step) for index in range(limit)}
    return [clusters[index] for index in sorted(indices)]


def _every_sample_is_zero(clusters: list[int], source, boot: ntfs.BootSector) -> bool:
    for cluster in _spread_sample(clusters):
        sample = source.read_at(cluster * boot.cluster_size, boot.cluster_size)
        if any(sample):
            return False
    return True


def _within(path: str, folder: str) -> bool:
    normalized_folder = folder.strip("\\").lower()
    normalized_path = path.lstrip("\\").lower()
    return normalized_path == normalized_folder or normalized_path.startswith(
        normalized_folder + "\\"
    )


def scan(
    records,
    bitmap: Bitmap,
    source,
    boot: ntfs.BootSector,
    folder: str | None = None,
) -> list[DeletedFile]:
    """Monta a lista de arquivos apagados a partir dos registros da MFT."""
    records = list(records)
    index = build_directory_index(records)
    results = []
    for number, record in records:
        if (
            not record
            or record.in_use
            or record.is_directory
            or not record.name
            or number in (MFT_RECORD, ROOT_RECORD)
        ):
            continue
        path = original_path(record.name, index)
        if folder and not _within(path, folder):
            continue
        classification = (
            NAO_SUPORTADO
            if record.unsupported
            else classify(record.data, bitmap, source, boot)
        )
        results.append(
            DeletedFile(
                record_number=number,
                name=record.name.name,
                path=path,
                size=record.data.size if record.data else 0,
                modified=record.modified,
                classification=classification,
            )
        )
    return results

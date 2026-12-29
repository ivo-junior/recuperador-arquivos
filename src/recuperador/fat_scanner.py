"""Varre diretórios FAT32/exFAT, monta caminho original e classifica."""

import struct
from dataclasses import dataclass
from datetime import datetime

from . import fat
from .scanner import PARCIAL, PERDIDO, PROVAVEL, Bitmap

# Nenhum diretório real chega perto disso: protege contra ciclo ou corrupção
# mandando ler clusters indefinidamente (mesma lição do `limit` em scanner.py).
MAX_DIRECTORY_CLUSTERS = 200_000


class ScanError(Exception):
    """Falha ao localizar ou interpretar o diretório raiz."""


@dataclass(frozen=True)
class DeletedFatFile:
    record_number: int
    name: str
    path: str
    size: int
    modified: datetime | None
    classification: str
    first_cluster: int
    clusters_needed: int


class ClusterTable:
    """Tabela FAT: 4 bytes por entrada, 0 = livre, valor alto = fim de cadeia."""

    def __init__(self, data: bytes, masked: bool):
        self._data = data
        self._mask = 0x0FFFFFFF if masked else 0xFFFFFFFF
        self._eoc = self._mask - 7

    def entry(self, cluster: int) -> int:
        offset = cluster * 4
        if offset + 4 > len(self._data):
            return self._mask
        (value,) = struct.unpack_from("<I", self._data, offset)
        return value & self._mask

    def is_free(self, cluster: int) -> bool:
        return self.entry(cluster) == 0

    def chain(self, start: int, limit: int = MAX_DIRECTORY_CLUSTERS) -> list[int]:
        clusters = []
        cluster = start
        visited = set()
        while 2 <= cluster < self._eoc and cluster not in visited and len(clusters) < limit:
            visited.add(cluster)
            clusters.append(cluster)
            cluster = self.entry(cluster)
        return clusters


def read_fat_table(source, fat_offset: int, fat_length: int, masked: bool) -> ClusterTable:
    return ClusterTable(source.read_at(fat_offset, fat_length), masked=masked)


def _has_terminator(cluster_bytes: bytes) -> bool:
    return any(cluster_bytes[position] == 0x00 for position in range(0, len(cluster_bytes), 32))


def _read_directory(
    source,
    cluster_size: int,
    offset_fn,
    first_cluster: int,
    table: ClusterTable,
    no_fat_chain: bool = False,
    limit: int = MAX_DIRECTORY_CLUSTERS,
) -> bytes:
    """Lê os clusters de um diretório até achar o fim (entrada `0x00`) ou `limit`.

    `no_fat_chain` (só existe no exFAT) pula a FAT e lê clusters contíguos
    direto. Sem ela — ou se a FAT não aponta nenhuma cadeia de verdade, caso
    da raiz nalguns formatadores — cai no mesmo contíguo como alternativa.
    """
    chain = [] if no_fat_chain else table.chain(first_cluster, limit=limit)
    clusters = chain if chain else range(first_cluster, first_cluster + limit)
    chunks = []
    for cluster in clusters:
        data = source.read_at(offset_fn(cluster), cluster_size)
        chunks.append(data)
        if _has_terminator(data):
            break
    return b"".join(chunks)


def read_exfat_bitmap(source, boot: fat.ExfatBootSector, table: ClusterTable) -> Bitmap | None:
    root_raw = _read_directory(
        source, boot.cluster_size, lambda c: fat.exfat_cluster_offset(boot, c),
        boot.root_cluster, table,
    )
    location = fat.find_exfat_bitmap(root_raw)
    if location is None:
        return None
    first_cluster, length = location
    clusters_needed = -(-length // boot.cluster_size)
    chunks = [
        source.read_at(fat.exfat_cluster_offset(boot, first_cluster + index), boot.cluster_size)
        for index in range(clusters_needed)
    ]
    return Bitmap(b"".join(chunks)[:length])


def _clusters_needed(size: int, cluster_size: int) -> int:
    return -(-size // cluster_size) if size else 0


def _classify(clusters: list[int], is_free) -> str:
    if not clusters:
        return PROVAVEL
    free = [cluster for cluster in clusters if is_free(cluster)]
    if not free:
        return PERDIDO
    if len(free) < len(clusters):
        return PARCIAL
    return PROVAVEL


def _within(path: str, folder: str) -> bool:
    normalized_folder = folder.strip("\\").lower()
    normalized_path = path.lstrip("\\").lower()
    return normalized_path == normalized_folder or normalized_path.startswith(
        normalized_folder + "\\"
    )


def scan_fat32(source, boot: fat.Fat32BootSector, table: ClusterTable, folder: str | None = None):
    results: list[DeletedFatFile] = []
    counter = 0

    def offset(cluster: int) -> int:
        return fat.fat32_cluster_offset(boot, cluster)

    def visit(cluster: int, path_prefix: str, depth: int) -> None:
        nonlocal counter
        if depth > 64:
            return
        raw = _read_directory(source, boot.cluster_size, offset, cluster, table)
        for entry in fat.parse_fat32_directory(raw):
            path = f"{path_prefix}\\{entry.name}" if path_prefix else entry.name
            if entry.deleted:
                if entry.is_directory:
                    continue  # pasta apagada: conteúdo dela é fora de escopo (v1)
                if folder and not _within(path, folder):
                    continue
                counter += 1
                needed = _clusters_needed(entry.size, boot.cluster_size)
                clusters = list(range(entry.first_cluster, entry.first_cluster + needed))
                results.append(
                    DeletedFatFile(
                        record_number=counter,
                        name=entry.name,
                        path=path,
                        size=entry.size,
                        modified=entry.modified,
                        classification=_classify(clusters, table.is_free),
                        first_cluster=entry.first_cluster,
                        clusters_needed=needed,
                    )
                )
            elif entry.is_directory and entry.first_cluster >= 2:
                visit(entry.first_cluster, path, depth + 1)

    visit(boot.root_cluster, "", 0)
    return results


def scan_exfat(
    source,
    boot: fat.ExfatBootSector,
    table: ClusterTable,
    bitmap: Bitmap | None,
    folder: str | None = None,
):
    results: list[DeletedFatFile] = []
    counter = 0
    # O bit 0 do allocation bitmap do exFAT representa o cluster 2 (a numeração
    # de cluster começa em 2, igual ao FAT32) — por isso o deslocamento de -2.
    is_free = (
        (lambda cluster: bitmap.is_free(cluster - 2)) if bitmap is not None else table.is_free
    )

    def offset(cluster: int) -> int:
        return fat.exfat_cluster_offset(boot, cluster)

    def visit(cluster: int, no_fat_chain: bool, path_prefix: str, depth: int) -> None:
        nonlocal counter
        if depth > 64:
            return
        raw = _read_directory(source, boot.cluster_size, offset, cluster, table, no_fat_chain)
        for entry in fat.parse_exfat_directory(raw):
            path = f"{path_prefix}\\{entry.name}" if path_prefix else entry.name
            if entry.deleted:
                if entry.is_directory:
                    continue  # pasta apagada: conteúdo dela é fora de escopo (v1)
                if folder and not _within(path, folder):
                    continue
                counter += 1
                needed = _clusters_needed(entry.size, boot.cluster_size)
                # Com `NoFatChain`, a contiguidade é garantida pelo próprio exFAT.
                # Sem ela, apagar já liberou a cadeia na FAT — mesma suposição de
                # contiguidade usada no FAT32 (ver spec: "Limitação conhecida").
                clusters = list(range(entry.first_cluster, entry.first_cluster + needed))
                results.append(
                    DeletedFatFile(
                        record_number=counter,
                        name=entry.name,
                        path=path,
                        size=entry.size,
                        modified=entry.modified,
                        classification=_classify(clusters, is_free),
                        first_cluster=entry.first_cluster,
                        clusters_needed=needed,
                    )
                )
            elif entry.is_directory and entry.first_cluster >= 2:
                visit(entry.first_cluster, entry.no_fat_chain, path, depth + 1)

    visit(boot.root_cluster, False, "", 0)
    return results

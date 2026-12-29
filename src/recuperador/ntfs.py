"""Interpreta estruturas NTFS a partir de bytes, sem acessar o disco."""

import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# O update sequence array sempre protege blocos de 512 bytes, mesmo em discos 4Kn.
FIXUP_STRIDE = 512

ATTR_STANDARD_INFORMATION = 0x10
ATTR_ATTRIBUTE_LIST = 0x20
ATTR_FILE_NAME = 0x30
ATTR_DATA = 0x80
ATTR_END = 0xFFFFFFFF

FLAG_COMPRESSED = 0x0001
FLAG_ENCRYPTED = 0x4000

# Preferência entre os nomes do mesmo arquivo: o nome DOS (8.3) é o último recurso.
NAMESPACE_RANK = {1: 0, 3: 0, 0: 1, 2: 2}

_FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)


class NtfsError(Exception):
    """Estrutura NTFS inválida ou corrompida."""


@dataclass(frozen=True)
class BootSector:
    bytes_per_sector: int
    cluster_size: int
    total_clusters: int
    mft_offset: int
    record_size: int


@dataclass(frozen=True)
class FileName:
    name: str
    parent: int
    parent_sequence: int
    namespace: int


@dataclass(frozen=True)
class DataStream:
    size: int
    initialized_size: int
    resident: bytes | None = None
    # Pares (cluster inicial, quantidade). Cluster None indica trecho esparso.
    runs: list[tuple[int | None, int]] | None = None


@dataclass(frozen=True)
class MftRecord:
    in_use: bool
    is_directory: bool
    sequence: int
    base_record: int
    name: FileName | None
    modified: datetime | None
    data: DataStream | None
    unsupported: bool


def parse_boot_sector(boot: bytes) -> BootSector:
    if len(boot) < 512 or boot[3:11] != b"NTFS    ":
        raise NtfsError("O volume não é NTFS.")
    bytes_per_sector, raw_cluster = struct.unpack_from("<HB", boot, 11)
    total_sectors, mft_lcn = struct.unpack_from("<QQ", boot, 40)
    (raw_record,) = struct.unpack_from("<b", boot, 64)

    # Valores acima de 0x80 representam potências de 2 (clusters maiores que 64 KB).
    sectors_per_cluster = (
        1 << (256 - raw_cluster) if raw_cluster > 0x80 else raw_cluster
    )
    if bytes_per_sector not in (512, 1024, 2048, 4096) or not sectors_per_cluster:
        raise NtfsError("Geometria inválida no setor de boot.")
    cluster_size = bytes_per_sector * sectors_per_cluster
    record_size = 1 << -raw_record if raw_record < 0 else raw_record * cluster_size
    if not 512 <= record_size <= 65536:
        raise NtfsError("Tamanho de registro da MFT inválido.")

    return BootSector(
        bytes_per_sector=bytes_per_sector,
        cluster_size=cluster_size,
        total_clusters=total_sectors // sectors_per_cluster,
        mft_offset=mft_lcn * cluster_size,
        record_size=record_size,
    )


def apply_fixups(raw: bytes) -> bytes:
    """Devolve o registro com os fins de setor originais restaurados."""
    record = bytearray(raw)
    usa_offset, usa_count = struct.unpack_from("<HH", record, 4)
    if (
        usa_count < 2
        or (usa_count - 1) * FIXUP_STRIDE > len(record)
        or usa_offset + usa_count * 2 > len(record)
    ):
        raise NtfsError("Update sequence array inválido.")
    usn = record[usa_offset : usa_offset + 2]
    for index in range(1, usa_count):
        end = index * FIXUP_STRIDE - 2
        if record[end : end + 2] != usn:
            raise NtfsError("Registro gravado pela metade.")
        saved = usa_offset + index * 2
        record[end : end + 2] = record[saved : saved + 2]
    return bytes(record)


def decode_data_runs(runs: bytes) -> list[tuple[int | None, int]]:
    decoded = []
    position = 0
    cluster = 0
    while position < len(runs) and runs[position]:
        header = runs[position]
        length_size, offset_size = header & 0x0F, header >> 4
        position += 1
        end = position + length_size + offset_size
        if not length_size or end > len(runs):
            raise NtfsError("Data run truncado.")
        length = int.from_bytes(runs[position : position + length_size], "little")
        if offset_size:
            # O deslocamento é relativo ao trecho anterior e pode ser negativo.
            cluster += int.from_bytes(
                runs[position + length_size : end], "little", signed=True
            )
            if cluster < 0:
                raise NtfsError("Data run aponta para fora do volume.")
            decoded.append((cluster, length))
        else:
            decoded.append((None, length))
        position = end
    return decoded


def filetime_to_datetime(filetime: int) -> datetime | None:
    try:
        return _FILETIME_EPOCH + timedelta(microseconds=filetime // 10)
    except OverflowError:
        return None


def parse_record(raw: bytes) -> MftRecord | None:
    """Interpreta um registro da MFT. Devolve None se o espaço nunca foi usado."""
    if raw[:4] != b"FILE":
        return None
    try:
        return _parse_attributes(apply_fixups(raw))
    except struct.error as error:
        raise NtfsError("Registro truncado.") from error


def _attributes(record: bytes):
    (position,) = struct.unpack_from("<H", record, 20)
    while True:
        (type_code,) = struct.unpack_from("<I", record, position)
        if type_code == ATTR_END:
            return
        (length,) = struct.unpack_from("<I", record, position + 4)
        if length < 24 or position + length > len(record):
            raise NtfsError("Atributo com tamanho inválido.")
        yield type_code, record[position : position + length]
        position += length


def _resident_content(attribute: bytes) -> bytes:
    length, offset = struct.unpack_from("<IH", attribute, 16)
    if offset + length > len(attribute):
        raise NtfsError("Conteúdo residente fora do atributo.")
    return attribute[offset : offset + length]


def _data_stream(attribute: bytes) -> DataStream:
    if not attribute[8]:
        content = _resident_content(attribute)
        return DataStream(len(content), len(content), resident=content)
    (runs_offset,) = struct.unpack_from("<H", attribute, 32)
    size, initialized_size = struct.unpack_from("<QQ", attribute, 48)
    return DataStream(
        size, initialized_size, runs=decode_data_runs(attribute[runs_offset:])
    )


def _file_name(content: bytes) -> FileName:
    (reference,) = struct.unpack_from("<Q", content, 0)
    length, namespace = struct.unpack_from("<BB", content, 64)
    encoded = content[66 : 66 + length * 2]
    if len(encoded) != length * 2:
        raise NtfsError("Nome de arquivo truncado.")
    return FileName(
        name=encoded.decode("utf-16-le", errors="replace"),
        parent=reference & 0xFFFF_FFFF_FFFF,
        parent_sequence=reference >> 48,
        namespace=namespace,
    )


def _parse_attributes(record: bytes) -> MftRecord:
    (sequence,) = struct.unpack_from("<H", record, 16)
    (flags,) = struct.unpack_from("<H", record, 22)
    (base,) = struct.unpack_from("<Q", record, 32)

    names = []
    modified = None
    data = None
    unsupported = False
    for type_code, attribute in _attributes(record):
        if type_code == ATTR_STANDARD_INFORMATION:
            (filetime,) = struct.unpack_from("<Q", _resident_content(attribute), 8)
            modified = filetime_to_datetime(filetime)
        elif type_code == ATTR_ATTRIBUTE_LIST:
            unsupported = True
        elif type_code == ATTR_FILE_NAME:
            names.append(_file_name(_resident_content(attribute)))
        elif type_code == ATTR_DATA and not attribute[9]:
            # Só o fluxo sem nome é o conteúdo do arquivo.
            (attribute_flags,) = struct.unpack_from("<H", attribute, 12)
            if attribute_flags & (FLAG_COMPRESSED | FLAG_ENCRYPTED):
                unsupported = True
            data = _data_stream(attribute)

    return MftRecord(
        in_use=bool(flags & 1),
        is_directory=bool(flags & 2),
        sequence=sequence,
        base_record=base & 0xFFFF_FFFF_FFFF,
        name=min(
            names,
            key=lambda item: NAMESPACE_RANK.get(item.namespace, 3),
            default=None,
        ),
        modified=modified,
        data=data,
        unsupported=unsupported,
    )

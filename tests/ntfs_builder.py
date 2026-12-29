"""Monta estruturas NTFS sintéticas para os testes."""

import struct

RECORD_SIZE = 1024
USN = b"\x07\x00"


def boot_sector(
    bytes_per_sector=512,
    sectors_per_cluster=8,
    total_sectors=2048,
    mft_lcn=4,
    record_size_code=-10,
):
    boot = bytearray(512)
    boot[3:11] = b"NTFS    "
    struct.pack_into("<HB", boot, 11, bytes_per_sector, sectors_per_cluster)
    struct.pack_into("<QQ", boot, 40, total_sectors, mft_lcn)
    struct.pack_into("<b", boot, 64, record_size_code)
    return bytes(boot)


def _attribute(type_code, body_after_header, non_resident, flags=0, name=""):
    encoded_name = name.encode("utf-16-le")
    length = (16 + len(body_after_header) + len(encoded_name) + 7) // 8 * 8
    name_offset = 16 + len(body_after_header)
    header = struct.pack(
        "<IIBBHHH", type_code, length, non_resident, len(name), name_offset, flags, 0
    )
    return (header + body_after_header + encoded_name).ljust(length, b"\0")


def resident(type_code, content, name=""):
    # Cabeçalho residente: tamanho e deslocamento do conteúdo (bytes 16 a 23).
    padded = content.ljust((len(content) + 7) // 8 * 8, b"\0")
    body = struct.pack("<IHH", len(content), 24, 0) + padded
    return _attribute(type_code, body, 0, name=name)


def non_resident(runs, size, initialized=None, flags=0, start_vcn=0):
    body = struct.pack(
        "<QQHH4xQQQ",
        start_vcn,
        0,
        64,
        0,
        size,
        size,
        size if initialized is None else initialized,
    )
    return _attribute(0x80, body + runs, 1, flags=flags)


def standard_information(modified_filetime):
    content = bytearray(48)
    struct.pack_into("<Q", content, 8, modified_filetime)
    return resident(0x10, bytes(content))


def file_name(name, parent=5, parent_sequence=5, namespace=1):
    content = bytearray(66)
    struct.pack_into("<Q", content, 0, parent | parent_sequence << 48)
    struct.pack_into("<BB", content, 64, len(name), namespace)
    return resident(0x30, bytes(content) + name.encode("utf-16-le"))


def attribute_list():
    return resident(0x20, b"\0" * 32)


def record(*attributes, in_use=False, directory=False, sequence=1, base=0):
    raw = bytearray(RECORD_SIZE)
    body = b"".join(attributes) + b"\xff\xff\xff\xff"
    flags = (1 if in_use else 0) | (2 if directory else 0)
    struct.pack_into("<4sHH", raw, 0, b"FILE", 48, 3)
    struct.pack_into("<HHHHI", raw, 16, sequence, 1, 56, flags, 56 + len(body))
    struct.pack_into("<Q", raw, 32, base)
    raw[56 : 56 + len(body)] = body
    # Aplica o fixup: guarda o fim de cada setor no USA e grava o USN no lugar.
    raw[48:50] = USN
    for index, end in enumerate((510, 1022)):
        raw[50 + index * 2 : 52 + index * 2] = raw[end : end + 2]
        raw[end : end + 2] = USN
    return bytes(raw)

"""Acesso somente leitura a um volume ou a uma imagem de volume."""

import os
import re
import string

# Leitura direta de volume exige deslocamento e tamanho múltiplos do setor;
# 4096 atende discos de 512 bytes e 4Kn.
ALIGNMENT = 4096


class VolumeError(Exception):
    """Falha ao abrir ou ler o volume, com mensagem para o usuário."""


def device_path(source: str) -> str:
    """Converte uma letra de unidade no caminho do dispositivo do Windows."""
    drive = re.fullmatch(r"([A-Za-z]):?\\?", source)
    return f"\\\\.\\{drive[1].upper()}:" if drive else source


def listar_volumes() -> list[str]:
    """Letras de unidade existentes no sistema agora, ex.: `['C:', 'D:']`."""
    return [
        f"{letra}:"
        for letra in string.ascii_uppercase
        if os.path.exists(f"{letra}:\\")
    ]


class Volume:
    def __init__(self, source: str):
        try:
            self._file = open(device_path(source), "rb", buffering=0)
        except PermissionError as error:
            raise VolumeError(
                f"Sem permissão para ler {source}. "
                "Execute o programa como administrador."
            ) from error
        except OSError as error:
            raise VolumeError(f"Não foi possível abrir {source}: {error}") from error

    def read_at(self, offset: int, size: int) -> bytes:
        start = offset - offset % ALIGNMENT
        skip = offset - start
        wanted = -(-(skip + size) // ALIGNMENT) * ALIGNMENT
        buffer = bytearray()
        try:
            self._file.seek(start)
            while len(buffer) < wanted:
                chunk = self._file.read(wanted - len(buffer))
                if not chunk:
                    break
                buffer += chunk
        except OSError as error:
            raise VolumeError(f"Falha de leitura na posição {offset}.") from error
        if len(buffer) < skip + size:
            raise VolumeError(f"Leitura além do fim do volume, na posição {offset}.")
        return bytes(buffer[skip : skip + size])

    def close(self) -> None:
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

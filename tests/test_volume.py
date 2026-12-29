import builtins

import pytest

from recuperador import volume


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "volume.img"
    path.write_bytes(bytes(range(256)) * 64)
    return path


def test_unaligned_read(image):
    with volume.Volume(str(image)) as source:
        assert source.read_at(4090, 12) == image.read_bytes()[4090:4102]


def test_read_past_the_end(image):
    with volume.Volume(str(image)) as source, pytest.raises(volume.VolumeError):
        source.read_at(16000, 1000)


def test_source_is_opened_read_only(image):
    with volume.Volume(str(image)) as source:
        assert source._file.mode == "rb"


@pytest.mark.parametrize("drive", ["C:", "c:\\", "C"])
def test_drive_letter_becomes_device_path(drive):
    assert volume.device_path(drive) == "\\\\.\\C:"


def test_image_path_is_kept():
    assert volume.device_path("D:\\copias\\disco.img") == "D:\\copias\\disco.img"


def test_without_administrator_explains_why(monkeypatch):
    def deny(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(builtins, "open", deny)

    with pytest.raises(volume.VolumeError, match="administrador"):
        volume.Volume("C:")


def test_listar_volumes_only_existing_drives(monkeypatch):
    def existe(caminho):
        return caminho in ("C:\\", "D:\\")

    monkeypatch.setattr(volume.os.path, "exists", existe)

    assert volume.listar_volumes() == ["C:", "D:"]

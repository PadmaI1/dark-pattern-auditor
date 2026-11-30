import base64
from types import SimpleNamespace

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngImageFile

from image_processing import loader
from image_processing.loader import load_image
from exceptions import AuditError

@pytest.mark.parametrize(
    "image_format, extension, mime_type",
    [
        ("PNG", "png", "image/png"),
        ("JPEG", "jpg", "image/jpeg"),
        ("WEBP", "webp", "image/webp")
    ]
)
def test_load_valid_image(
    tmp_path,
    image_format,
    extension,
    mime_type
):

    image_path = tmp_path / f"screenshot.{extension}"

    image = Image.new(
        "RGB",
        (100, 100),
        color="white"
    )

    image.save(
        image_path,
        format=image_format
    )

    result = load_image(image_path)

    assert result.startswith(
        f"data:{mime_type};base64,"
    )

    encoded_data = result.split(",", 1)[1]

    decoded_data = base64.b64decode(encoded_data)

    assert decoded_data == image_path.read_bytes()

def test_nonexistent_image(tmp_path):

    image_path = tmp_path / "missing.png"

    with pytest.raises(AuditError) as exc_info:

        load_image(image_path)

    assert exc_info.value.stage == "image_validation"

    assert exc_info.value.message == (
        "Image file does not exist."
    )

def test_corrupted_image(tmp_path):

    image_path = tmp_path / "corrupted.png"

    image_path.write_bytes(
        b"This is not a valid image."
    )

    with pytest.raises(AuditError) as exc_info:

        load_image(image_path)

    assert exc_info.value.stage == "image_validation"

    assert exc_info.value.message == (
        "Invalid or corrupted image file."
    )

def test_unsupported_image_format(tmp_path):

    image_path = tmp_path / "screenshot.bmp"

    image = Image.new(
        "RGB",
        (100, 100),
        color="white"
    )

    image.save(
        image_path,
        format="BMP"
    )

    with pytest.raises(AuditError) as exc_info:

        load_image(image_path)

    assert exc_info.value.stage == "image_validation"

    assert exc_info.value.message == (
        "Unsupported image format."
    )

def test_image_format_detection(tmp_path):

    image_path = tmp_path / "screenshot.jpg"

    image = Image.new(
        "RGB",
        (100, 100),
        color="white"
    )

    image.save(
        image_path,
        format="PNG"
    )

    result = load_image(image_path)

    assert result.startswith(
        "data:image/png;base64,"
    )

@pytest.fixture
def screenshot(tmp_path):
    path = tmp_path / "screen.png"
    Image.new("RGB", (8, 6), "white").save(path)
    return path


@pytest.mark.parametrize("extra_bytes", [-1, 0, 1])
def test_file_size_boundary(monkeypatch, screenshot, extra_bytes):

    monkeypatch.setattr(loader, "MAX_IMAGE_BYTES", screenshot.stat().st_size + extra_bytes)
    if extra_bytes < 0:
        with pytest.raises(AuditError, match="per-file limit"):
            load_image(screenshot)
    else:
        assert load_image(screenshot).startswith("data:image/png;base64,")


@pytest.mark.parametrize("combined", [False, True])
def test_stale_file_size_still_uses_bounded_read(monkeypatch, screenshot, combined):

    size = screenshot.stat().st_size
    real_fstat = loader.os.fstat
    read_limits = []

    class RecordingFile:
        def __init__(self, file):
            self.file = file

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.file.close()

        def fileno(self):
            return self.file.fileno()

        def read(self, limit):
            read_limits.append(limit)
            return self.file.read(limit)

    monkeypatch.setattr(loader, "open", lambda *a, **kw: RecordingFile(open(*a, **kw)), raising=False)
    monkeypatch.setattr(
        loader.os, "fstat",
        lambda fd: SimpleNamespace(st_mode=real_fstat(fd).st_mode, st_size=0),
    )
    if combined:
        monkeypatch.setattr(loader, "MAX_AUDIT_IMAGE_BYTES", size * 2 - 1)
        with pytest.raises(AuditError, match="combined limit"):
            loader.load_images([screenshot, screenshot])
        assert read_limits == [size * 2, size]
    else:
        monkeypatch.setattr(loader, "MAX_IMAGE_BYTES", size - 1)
        with pytest.raises(AuditError, match="per-file limit"):
            load_image(screenshot)
        assert read_limits == [size]


@pytest.mark.parametrize(
    "setting, limit, message",
    [
        ("MAX_IMAGE_WIDTH", 7, "dimensions"),
        ("MAX_IMAGE_HEIGHT", 5, "dimensions"),
        ("MAX_IMAGE_PIXELS", 47, "48 pixels"),
    ],
)
def test_dimensions_checked_before_decoding(monkeypatch, screenshot, setting, limit, message):

    monkeypatch.setattr(loader, setting, limit)
    monkeypatch.setattr(PngImageFile, "load", lambda self: pytest.fail("Unexpected pixel decode"))
    with pytest.raises(AuditError, match=message) as exc_info:
        load_image(screenshot)
    assert exc_info.value.stage == "image_validation"


def test_exact_dimension_and_pixel_limits(monkeypatch, screenshot):

    monkeypatch.setattr(loader, "MAX_IMAGE_WIDTH", 8)
    monkeypatch.setattr(loader, "MAX_IMAGE_HEIGHT", 6)
    monkeypatch.setattr(loader, "MAX_IMAGE_PIXELS", 48)
    assert load_image(screenshot).startswith("data:image/png;base64,")


@pytest.mark.parametrize(
    "pillow_limit, cause",
    [(32, Image.DecompressionBombWarning), (20, Image.DecompressionBombError)],
)
def test_pillow_bomb_protection(monkeypatch, screenshot, pillow_limit, cause):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", pillow_limit)
    with pytest.raises(AuditError, match="safe pixel limit") as exc_info:
        load_image(screenshot)
    assert isinstance(exc_info.value.__cause__, cause)


@pytest.mark.parametrize("image_format", ["PNG", "JPEG", "WEBP"])
def test_truncated_image(tmp_path, image_format):
    path = tmp_path / "screenshot"
    Image.new("RGB", (8, 6)).save(path, format=image_format)
    path.write_bytes(path.read_bytes()[:-4])
    with pytest.raises(AuditError, match="Invalid or corrupted"):
        load_image(path)


@pytest.mark.parametrize("image_format", ["PNG", "WEBP"])
def test_animated_image(tmp_path, image_format):
    path = tmp_path / "animated"
    Image.new("RGB", (8, 6), "red").save(
        path, format=image_format, save_all=True, duration=50,
        append_images=[Image.new("RGB", (8, 6), "blue")],
    )
    with pytest.raises(AuditError, match="static, single-frame"):
        load_image(path)


@pytest.mark.parametrize("value", [None, 42, b"screen.png", object()])
def test_invalid_path_type(value):
    with pytest.raises(AuditError, match="valid image file path") as exc_info:
        load_image(value)
    assert isinstance(exc_info.value.__cause__, TypeError)


def test_directory(tmp_path):
    with pytest.raises(AuditError, match="directory"):
        load_image(tmp_path)


def test_empty_image(screenshot):
    screenshot.write_bytes(b"")
    with pytest.raises(AuditError, match="Invalid or corrupted"):
        load_image(screenshot)


@pytest.mark.parametrize("error_type, message", [
    (PermissionError, "Permission denied"),
    (OSError, "Unable to read"),
])
def test_file_errors_are_chained_without_disclosing_path(monkeypatch, screenshot, error_type, message):

    error = error_type(f"private path: {screenshot}")

    def fail(*args, **kwargs):
        raise error

    if error_type is OSError:
        class UnreadableFile:
            def __enter__(self):
                self.file = open(screenshot, "rb")
                return self

            def __exit__(self, *exc):
                self.file.close()

            def fileno(self):
                return self.file.fileno()

            read = fail

        monkeypatch.setattr(loader, "open", lambda *a, **kw: UnreadableFile(), raising=False)
    else:
        monkeypatch.setattr(loader, "_open_nonblocking", fail)

    with pytest.raises(AuditError, match=message) as exc_info:
        load_image(screenshot)
    assert str(screenshot) not in str(exc_info.value)
    assert exc_info.value.__cause__ is error

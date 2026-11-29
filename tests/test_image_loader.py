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


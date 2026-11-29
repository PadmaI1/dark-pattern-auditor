import base64
from io import BytesIO
import os
from pathlib import Path
import stat
from struct import error as StructError
import warnings

from PIL import Image

from exceptions import AuditError


MIB = 1024 * 1024
MAX_IMAGE_BYTES = 5 * MIB
MAX_AUDIT_IMAGE_BYTES = 20 * MIB
MAX_IMAGE_WIDTH = 4096
MAX_IMAGE_HEIGHT = 4096
MAX_IMAGE_PIXELS = 12_000_000

SUPPORTED_FORMATS = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
}


def _read_image(image_path, byte_limit, limit_message):
    try:
        path = Path(image_path)
    except (TypeError, ValueError) as error:
        raise AuditError("image_validation", "Provide a valid image file path.") from error

    try:
        # Nonblocking open lets us reject named pipes without waiting for a writer.
        with open(path, "rb", opener=_open_nonblocking) as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise AuditError("image_validation", "Provide a regular image file.")
            if info.st_size > byte_limit:
                raise AuditError("image_validation", limit_message)
            image_bytes = file.read(byte_limit + 1)
    except FileNotFoundError as error:
        raise AuditError("image_validation", "Image file does not exist.") from error
    except IsADirectoryError as error:
        raise AuditError("image_validation", "Provide an image file, not a directory.") from error
    except PermissionError as error:
        raise AuditError("image_validation", "Permission denied while reading the image file.") from error
    except (OSError, ValueError) as error:
        raise AuditError("image_validation", "Unable to read the image file.") from error

    if len(image_bytes) > byte_limit:
        raise AuditError("image_validation", limit_message)
    return image_bytes


def _open_nonblocking(path, flags):
    return os.open(path, flags | getattr(os, "O_NONBLOCK", 0))


def _validate_and_encode(image_bytes):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with BytesIO(image_bytes) as buffer:
                with Image.open(buffer) as image:
                    image_format = image.format
                    if image_format not in SUPPORTED_FORMATS:
                        raise AuditError("image_validation", "Unsupported image format.")

                    width, height = image.size
                    if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
                        raise AuditError(
                            "image_validation",
                            f"Screenshot dimensions are {width} × {height} pixels. "
                            f"Use at most {MAX_IMAGE_WIDTH} × {MAX_IMAGE_HEIGHT} pixels.",
                        )
                    if width * height > MAX_IMAGE_PIXELS:
                        raise AuditError(
                            "image_validation",
                            f"Screenshot has {width * height:,} pixels. "
                            f"Use at most {MAX_IMAGE_PIXELS:,} pixels.",
                        )
                    if getattr(image, "n_frames", 1) != 1 or image.get_format_mimetype() == "image/apng":
                        raise AuditError("image_validation", "Provide a static, single-frame screenshot.")
                    image.verify()
                    # Pillow's PNG verifier stops after reading the IEND header.
                    if image_format == "PNG":
                        buffer.seek(-8, os.SEEK_CUR)
                        if buffer.read(12) != bytes.fromhex("00000000 49454e44 ae426082"):
                            raise OSError("Missing or invalid PNG IEND chunk.")

                buffer.seek(0)
                with Image.open(buffer) as image:
                    image.load()
    except (Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
        raise AuditError(
            "image_validation",
            "Screenshot exceeds Pillow's safe pixel limit. Use a smaller screenshot.",
        ) from error
    except (OSError, SyntaxError, ValueError, EOFError, StructError) as error:
        raise AuditError("image_validation", "Invalid or corrupted image file.") from error

    encoded_image = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{SUPPORTED_FORMATS[image_format]};base64,{encoded_image}"


def _image_size_message():
    return f"Screenshot exceeds the {MAX_IMAGE_BYTES / MIB:g} MiB per-file limit."


def load_image(image_path):
    return _validate_and_encode(_read_image(image_path, MAX_IMAGE_BYTES, _image_size_message()))


def load_images(image_paths):
    remaining_bytes = MAX_AUDIT_IMAGE_BYTES
    image_urls = []
    for image_path in image_paths:
        byte_limit = min(MAX_IMAGE_BYTES, remaining_bytes)
        limit_message = _image_size_message()
        if remaining_bytes < MAX_IMAGE_BYTES:
            limit_message = (
                f"Screenshots exceed the {MAX_AUDIT_IMAGE_BYTES / MIB:g} MiB combined limit. "
                "Use fewer or smaller screenshots."
            )
        image_bytes = _read_image(image_path, byte_limit, limit_message)
        remaining_bytes -= len(image_bytes)
        image_urls.append(_validate_and_encode(image_bytes))
    return image_urls

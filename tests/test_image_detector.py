import base64

from PIL import Image

import pytest

from langchain_core.messages import HumanMessage

from detection.image_detector import build_image_message

from exceptions import AuditError

def test_build_image_message(tmp_path):
    image_paths = [tmp_path / name for name in ("cart.png", "checkout.png", "payment.png")]
    for width, image_path in enumerate(image_paths, start=1):
        Image.new("RGB", (width, 1)).save(image_path)

    message = build_image_message(
        prompt="Analyze these screenshots.",
        image_paths=image_paths
    )

    assert isinstance(message, HumanMessage)

    assert len(message.content) == 7

    assert message.content[0] == {
        "type": "text",
        "text": "Analyze these screenshots."
    }

    for screen_number, image_path in enumerate(
        image_paths, start=1
    ):

        label_index = 2 * screen_number - 1

        image_index = 2 * screen_number

        assert message.content[label_index] == {
            "type": "text",
            "text": f"Screenshot {screen_number}:"
        }

        encoded = base64.b64encode(image_path.read_bytes()).decode("ascii")
        assert message.content[image_index] == {
            "type": "image_url",
            "image_url": {
                "url": f"data:image/png;base64,{encoded}"
            }
        }

@pytest.mark.parametrize(
    "screen_count",
    [1, 5]
)
def test_valid_screenshot_count(tmp_path, screen_count):
    image_path = tmp_path / "screen.png"
    Image.new("RGB", (1, 1)).save(image_path)
    image_paths = [image_path] * screen_count

    message = build_image_message(
        prompt="Analyze screenshots.",
        image_paths=image_paths
    )

    assert len(message.content) == (
        1 + 2 * screen_count
    )

@pytest.mark.parametrize(
    "image_paths",
    [
        [],
        ["screen.png"] * 6
    ]
)
def test_invalid_screenshot_count(image_paths):

    with pytest.raises(AuditError) as exc_info:

        build_image_message(
            prompt="Analyze screenshots.",
            image_paths=image_paths
        )

    assert exc_info.value.stage == "image_validation"

    assert exc_info.value.message == (
        "Provide between 1 and 5 screenshots."
    )

@pytest.mark.parametrize(
    "image_paths",
    [
        None,
        "checkout.png",
        123,
        ("cart.png", "checkout.png")
    ]
)
def test_invalid_image_paths_type(image_paths):

    with pytest.raises(AuditError) as exc_info:

        build_image_message(
            prompt="Analyze screenshots.",
            image_paths=image_paths
        )

    assert exc_info.value.stage == "image_validation"

    assert exc_info.value.message == (
        "Image paths must be provided as a list."
    )
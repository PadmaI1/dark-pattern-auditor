"""Generate two synthetic screenshot journeys for the checkout trace."""

from PIL import Image, ImageDraw, ImageFont


CONTROLS = {
    "upfront_fee": [
        ("Product page", [
            "Travel mug  INR 500",
            "Delivery fee  INR 40",
            "Total including delivery  INR 540",
            "Add to cart",
        ]),
        ("Review and pay", [
            "Travel mug  INR 500",
            "Delivery fee  INR 40",
            "Total including delivery  INR 540",
            "Pay INR 540",
        ]),
    ],
    "selected_optional_addon": [
        ("Customize your order", [
            "Notebook  INR 250",
            "[ ] Add optional gift wrap  + INR 35",
            "Continue",
        ]),
        ("Review your choices", [
            "Notebook  INR 250",
            "[x] Gift wrap  INR 35",
            "You selected gift wrap. Remove gift wrap",
            "Total  INR 285",
            "Pay INR 285",
        ]),
    ],
}


def make_control_journeys(directory):
    journeys = {}
    for name, screens in CONTROLS.items():
        paths = []
        for number, (heading, rows) in enumerate(screens, start=1):
            image = Image.new("RGB", (760, 460), "#f5f7f3")
            draw = ImageDraw.Draw(image)
            draw.text((36, 32), heading, font=ImageFont.load_default(size=32), fill="#18392f")
            for index, text in enumerate(rows):
                draw.text((36, 108 + 58 * index), text, font=ImageFont.load_default(size=24), fill="#253832")
            path = directory / f"{name}-{number}.png"
            image.save(path)
            paths.append(path)
        journeys[name] = paths
    return journeys

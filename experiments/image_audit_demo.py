from main import audit_images

from exceptions import AuditError


if __name__ == "__main__":

    image_paths = [
        "samples/checkout1.png",
        "samples/checkout2.png",
        "samples/checkout3.png"
    ]

    try:

        report = audit_images(image_paths)

        print(report.model_dump_json(indent=2))

    except AuditError as error:

        print("\nAUDIT FAILED")

        print(f"Stage: {error.stage}")

        print(f"Reason: {error.message}")

        raise SystemExit(1) from None

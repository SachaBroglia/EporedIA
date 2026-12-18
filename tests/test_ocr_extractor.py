from io import BytesIO
from unittest.mock import Mock

import pytest
from PIL import Image

from backend.app.documents import ocr_extractor
from backend.app.documents.ocr_extractor import (
    OCRExtractionError,
    OCRServiceError,
    extract_image_text,
    prepare_image,
)


def make_image(image_format: str = "PNG") -> bytes:
    """Create a synthetic image in memory."""

    with BytesIO() as buffer, Image.new("RGB", (400, 200), "white") as image:
        image.save(buffer, format=image_format)
        return buffer.getvalue()


@pytest.mark.parametrize("image_format", ["JPEG", "PNG"])
def test_extract_image_success(monkeypatch, image_format):
    mock_ocr = Mock(return_value="Total: EUR 1500.")

    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        mock_ocr,
    )

    result = extract_image_text(make_image(image_format))

    assert result == "Total: EUR 1500."

    mock_ocr.assert_called_once()

    image = mock_ocr.call_args.args[0]
    parameters = mock_ocr.call_args.kwargs

    assert image.mode == "L"
    assert parameters["lang"] == "ita+eng"
    assert parameters["config"] == "--psm 3"
    assert parameters["timeout"] == 30


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "The image file is empty."),
        (b"Invalid image", "Unable to process the image."),
    ],
)
def test_invalid_image(content, message):
    with pytest.raises(OCRExtractionError, match=message):
        extract_image_text(content)


def test_unsupported_image_format():
    with pytest.raises(
        OCRExtractionError,
        match="Only JPEG and PNG images are supported.",
    ):
        extract_image_text(make_image("GIF"))


def test_animated_image():
    buffer = BytesIO()

    with (
        Image.new("RGB", (100, 100), "white") as first,
        Image.new("RGB", (100, 100), "black") as second,
    ):
        first.save(
            buffer,
            format="PNG",
            save_all=True,
            append_images=[second],
            duration=100,
            loop=0,
        )

    with pytest.raises(
        OCRExtractionError,
        match="Animated images are not supported.",
    ):
        extract_image_text(buffer.getvalue())


def test_image_size_limit(monkeypatch):
    content = make_image()

    monkeypatch.setattr(
        ocr_extractor,
        "MAX_IMAGE_SIZE",
        len(content) - 1,
    )

    with pytest.raises(
        OCRExtractionError,
        match="The image exceeds the maximum file size.",
    ):
        extract_image_text(content)


def test_image_pixel_limit(monkeypatch):
    monkeypatch.setattr(
        ocr_extractor,
        "MAX_IMAGE_PIXELS",
        100,
    )

    with pytest.raises(
        OCRExtractionError,
        match="The image exceeds the maximum pixel count.",
    ):
        extract_image_text(make_image())


def test_image_orientation():
    with Image.new("RGB", (400, 200), "white") as image:
        image.getexif()[274] = 6

        prepared = prepare_image(image)

    assert prepared.size == (200, 400)


def test_transparent_image():
    with Image.new("RGBA", (100, 100), (0, 0, 0, 0)) as image:
        prepared = prepare_image(image)

    assert prepared.mode == "L"
    assert prepared.getpixel((0, 0)) == 255


def test_image_without_recognizable_text(monkeypatch):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(return_value="   "),
    )

    with pytest.raises(
        OCRExtractionError,
        match="The image contains no recognizable text.",
    ):
        extract_image_text(make_image())


def test_ocr_text_length_limit(monkeypatch):
    monkeypatch.setattr(ocr_extractor, "MAX_OCR_TEXT_LENGTH", 5)

    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(return_value="Long document text"),
    )

    with pytest.raises(
        OCRExtractionError,
        match="The image exceeds the maximum extracted text length.",
    ):
        extract_image_text(make_image())


def test_ocr_engine_unavailable(monkeypatch):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(side_effect=(ocr_extractor.pytesseract.TesseractNotFoundError())),
    )

    with pytest.raises(
        OCRServiceError,
        match="The Tesseract OCR engine is not available.",
    ):
        extract_image_text(make_image())


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("OCR timeout"),
        OSError("OCR execution failed"),
    ],
)
def test_ocr_service_failure(monkeypatch, error):
    monkeypatch.setattr(
        ocr_extractor.pytesseract,
        "image_to_string",
        Mock(side_effect=error),
    )

    with pytest.raises(
        OCRServiceError,
        match="OCR text recognition failed or timed out.",
    ):
        extract_image_text(make_image())

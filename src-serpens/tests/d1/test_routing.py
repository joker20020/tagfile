import pytest


def test_text_is_segmented_and_previewed(tmp_path):
    from tagfile.ai.extract import extract

    path = tmp_path / "notes.txt"
    path.write_text("山峰\n" + "n" * 15000, encoding="utf-8")
    result = extract(path)

    assert result.role == "text"
    assert result.segments[0]["text"].startswith("山峰\n")
    assert len(result.segments) > 1
    assert not result.images
    assert result.coverage["truncated"]


def test_image_and_scanned_pdf_use_vision(tmp_path):
    from PIL import Image
    from tagfile.ai.extract import extract

    picture = Image.new("RGB", (1600, 1200), "blue")
    for suffix in ("png", "pdf"):
        path = tmp_path / f"picture.{suffix}"
        picture.save(path)
        result = extract(path)

        assert result.role == "vision"
        assert result.images[0]["page"] == 1
        assert result.images[0]["data"].startswith("data:image/jpeg;base64,")
        assert result.images[0]["width"] <= 1280


def test_pdf_text_is_extracted_with_page_number(tmp_path):
    from tagfile.ai.extract import extract

    content = b"BT /F1 14 Tf 10 70 Td (Mountain cabin) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 100] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    path = tmp_path / "notes.pdf"
    path.write_bytes(pdf)

    result = extract(path)

    assert result.role == "text"
    assert result.segments == [{"page": 1, "segment": 1, "text": "Mountain cabin"}]


def test_unsupported_and_oversize_files_have_explicit_errors(tmp_path):
    from tagfile.ai.extract import ExtractionError, extract

    unsupported = tmp_path / "payload.exe"
    unsupported.write_bytes(b"abc")
    with pytest.raises(ExtractionError, match="格式"):
        extract(unsupported)

    oversize = tmp_path / "payload.txt"
    with oversize.open("wb") as stream:
        stream.truncate(70 * 1024 * 1024)
    with pytest.raises(ExtractionError, match="预算"):
        extract(oversize)

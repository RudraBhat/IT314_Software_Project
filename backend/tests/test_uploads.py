"""Image sniffing, metadata stripping, file names and the upload size cap in app.uploads."""

import asyncio
import struct

import pytest

from app import uploads
from app.errors import ApiError

SOI, EOI = b"\xff\xd8", b"\xff\xd9"
SCAN = b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + b"\x12\x34\x56" + EOI


def _segment(marker: int, payload: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(payload) + 2) + payload


def _exif(orientation: int, order: str = ">", tag: int = 0x0112, kind: int = 3, count: int = 1) -> bytes:
    """An EXIF payload with a camera serial and one directory entry."""
    mark = b"MM" if order == ">" else b"II"
    tiff = (
        mark + struct.pack(order + "HI", 42, 8) + struct.pack(order + "H", 1)
        + struct.pack(order + "HHIHH", tag, kind, count, orientation, 0) + struct.pack(order + "I", 0)
    )
    return b"Exif\0\0" + tiff + b"CAMERA-SERIAL-123"


def _clean_exif(orientation: int, order: str = ">") -> bytes:
    return _segment(0xE1, _exif(orientation, order)[: -len(b"CAMERA-SERIAL-123")])


def _strip(data: bytes, mime: str = "image/jpeg") -> bytes:
    return uploads.strip_image_metadata(data, mime)


def _refused(data: bytes, mime: str = "image/jpeg") -> None:
    with pytest.raises(ApiError) as caught:
        _strip(data, mime)
    assert caught.value.status == 415
    assert caught.value.code == "INVALID_IMAGE"


# ── type sniffing ───────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (SOI + b"\xff\xe0", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\nrest", "image/png"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", None),  # a RIFF audio file
        (b"xxxx\x00\x00\x00\x00WEBP", None),
        (b"<svg></svg>", None),
        (b"", None),
    ],
)
def test_type_comes_from_the_bytes(data, expected):
    assert uploads.sniff_image_type(data) == expected


# ── JPEG ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("order", [">", "<"])
@pytest.mark.parametrize("orientation", [1, 6, 8])
def test_rotation_is_kept_and_everything_else_in_exif_is_removed(order, orientation):
    photo = SOI + _segment(0xE1, _exif(orientation, order)) + SCAN

    assert _strip(photo) == SOI + _clean_exif(orientation, order) + SCAN


@pytest.mark.parametrize("exif", [
    _exif(0), _exif(9), _exif(6, tag=0x010F), _exif(6, kind=4), _exif(6, count=2),
    b"Exif\0\0XX" + b"\0" * 20, b"Exif\0\0MM", b"http://ns.adobe.com/xap/1.0/\0<x:xmpmeta/>",
])
def test_exif_without_a_valid_orientation_is_removed_entirely(exif):
    assert _strip(SOI + _segment(0xE1, exif) + SCAN) == SOI + SCAN


def test_orientation_follows_a_leading_jfif_segment():
    jfif = _segment(0xE0, b"JFIF\0\x01\x02")
    photo = SOI + jfif + _segment(0xE1, _exif(3)) + SCAN

    assert _strip(photo) == SOI + jfif + _clean_exif(3) + SCAN


def test_comments_and_iptc_are_removed_while_colour_profile_and_tables_stay():
    profile = _segment(0xE2, b"ICC_PROFILE\0data")
    table = _segment(0xDB, b"\x00" * 65)
    photo = (
        SOI + _segment(0xFE, b"taken at home") + profile + _segment(0xED, b"Photoshop 3.0\0byline") + table + SCAN
    )

    assert _strip(photo) == SOI + profile + table + SCAN


@pytest.mark.parametrize("marker", [0xD0, 0xD7, 0x01])
def test_markers_without_a_length_are_copied(marker):
    standalone = bytes([0xFF, marker])
    table = _segment(0xDB, b"\x00" * 4)

    assert _strip(SOI + standalone + table + SCAN) == SOI + standalone + table + SCAN


def test_fill_bytes_between_segments_are_dropped():
    table = _segment(0xDB, b"\x00" * 4)

    assert _strip(SOI + b"\xff\xff\xff" + table + b"\xff" + SCAN) == SOI + table + SCAN


def test_an_empty_segment_is_allowed():
    empty = _segment(0xDB, b"")

    assert _strip(SOI + empty + SCAN) == SOI + empty + SCAN


@pytest.mark.parametrize(
    "photo",
    [
        SOI + EOI + b"\0\0",  # ends before any image data
        SOI + b"\xff\xdb\x00\x01" + SCAN,  # a length shorter than its own two bytes
        SOI + b"\xff\xdb\xff\xff\x00",  # a length past the end of the file
        SOI + b"\x00\x00\x00\x00",  # not a marker
        SOI + _segment(0xDB, b"\x00"),  # no scan
    ],
)
def test_a_jpeg_that_cannot_be_walked_is_refused(photo):
    _refused(photo)


# ── PNG and WebP ────────────────────────────────────────────────────────


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + b"\0\0\0\0"


@pytest.mark.parametrize("kind", [b"eXIf", b"tEXt", b"zTXt", b"iTXt", b"tIME"])
def test_png_metadata_chunks_and_trailing_bytes_are_removed(kind):
    signature, body, end = b"\x89PNG\r\n\x1a\n", _chunk(b"IDAT", b"pixels"), _chunk(b"IEND", b"")

    stripped = _strip(signature + _chunk(kind, b"location") + body + end + b"hidden", "image/png")

    assert stripped == signature + body + end


@pytest.mark.parametrize("tail", [b"", _chunk(b"IDAT", b"pixels"), struct.pack(">I", 999) + b"IDATxxxxxxxx"])
def test_a_truncated_png_is_refused(tail):
    _refused(b"\x89PNG\r\n\x1a\n" + tail, "image/png")


def _webp(*chunks: tuple[bytes, bytes]) -> bytes:
    body = b"".join(k + struct.pack("<I", len(d)) + d + b"\0" * (len(d) & 1) for k, d in chunks)
    return b"RIFF" + struct.pack("<I", len(body) + 4) + b"WEBP" + body


def test_webp_metadata_is_removed_and_its_header_flags_cleared():
    flags = bytes([0x3E]) + b"\0" * 9  # ICC, alpha, EXIF, XMP and animation flags
    photo = _webp((b"VP8X", flags), (b"VP8 ", b"pix"), (b"EXIF", b"gps"), (b"XMP ", b"<x/>"))

    expected = _webp((b"VP8X", bytes([0x32]) + b"\0" * 9), (b"VP8 ", b"pix"))
    assert _strip(photo, "image/webp") == expected


def test_a_webp_chunk_ending_exactly_at_the_end_of_file_is_kept():
    photo = _webp((b"VP8 ", b""))

    assert _strip(photo, "image/webp") == photo


@pytest.mark.parametrize(
    "photo",
    [
        _webp((b"EXIF", b"gps")),  # nothing left once metadata is gone
        b"RIFF\x04\x00\x00\x00WEBP",
        b"RIFF\x14\x00\x00\x00WEBPVP8 " + struct.pack("<I", 500) + b"short",
    ],
)
def test_a_webp_that_cannot_be_walked_is_refused(photo):
    _refused(photo, "image/webp")


def test_an_unknown_type_is_refused():
    _refused(b"GIF89a", "image/gif")


# ── file names ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("flood%20road.jpg", "flood road.jpg"),
        ("..%2F..%2Fetc%2Fpasswd", "passwd"),
        ("C%3A%5Cphotos%5Cflood.png", "flood.png"),
        ('a<b>c:d"e|f?g*.jpg', "abcdefg.jpg"),
        ("line%0Abreak%00.jpg", "linebreak.jpg"),
        ("  spaced.jpg  ", "spaced.jpg"),
        ("", "photo"),
        (None, "photo"),
        ("folder/", "photo"),
    ],
)
def test_file_name_is_reduced_to_a_printable_base_name(raw, expected):
    assert uploads.safe_filename(raw) == expected


def test_file_name_is_limited_to_100_characters():
    assert uploads.safe_filename("a" * 150) == "a" * 100


# ── size cap ────────────────────────────────────────────────────────────

LIMIT = 2 * 1024 * 1024


class Upload:
    def __init__(self, *chunks: bytes, declared: int | None = None) -> None:
        self.headers = {} if declared is None else {"content-length": str(declared)}
        self._chunks = chunks
        self.read = 0

    async def stream(self):
        for chunk in self._chunks:
            self.read += 1
            yield chunk


def _read(upload: Upload) -> bytes:
    return asyncio.run(uploads.read_capped_body(upload, LIMIT))


def _too_large(upload: Upload) -> ApiError:
    with pytest.raises(ApiError) as caught:
        _read(upload)
    assert (caught.value.status, caught.value.code) == (413, "FILE_TOO_LARGE")
    return caught.value


def test_a_body_of_exactly_the_limit_is_accepted():
    half = b"x" * (LIMIT // 2)

    assert _read(Upload(half, half, declared=LIMIT)) == half + half


def test_a_declared_length_over_the_limit_is_refused_before_reading():
    upload = Upload(b"x", declared=LIMIT + 1)

    error = _too_large(upload)

    assert upload.read == 0
    assert error.message == "The file exceeds the 2 MB limit."


def test_reading_stops_as_soon_as_the_body_passes_the_limit():
    upload = Upload(b"x" * LIMIT, b"x", b"never read")

    _too_large(upload)

    assert upload.read == 2

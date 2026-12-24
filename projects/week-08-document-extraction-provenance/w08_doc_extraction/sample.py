"""Build the sample PDF byte by byte: two typed pages and one scanned page."""

import struct
import zlib
from dataclasses import dataclass

import numpy as np

from .font import LEADING, PITCH, ROWS, draw

DELIVERY = ["DELIVERY NOTE", "Supplier: Hallam Parts", "Order: HP-20418"]
DELIVERY += ["Delivered: 2026-03-14", "Pallets: 12"]
INSPECTION = ["INSPECTION REPORT", "Inspector: Nadia Firth", "Damaged cartons: 3"]
INSPECTION += ["Net weight: 7240 kg"]
TICKET = ["WEIGHBRIDGE TICKET", "TICKET: W-5831", "GROSS: 18640 KG", "TARE: 11400 KG"]
TICKET += ["NET: 7240 KG", "SEAL: 80B316"]


@dataclass(frozen=True)
class Damage:
    """What happens to the ticket before scanning. All of it is invented and seeded."""

    noise: float = 0.0  # share of pixels flipped, plus grey grain of the same strength
    scratch: bool = True  # a thin line that fades one edge of the B in the seal number
    seed: int = 7


def ticket_picture(damage: Damage, lines: list[str] | None = None, scale: int = 3) -> np.ndarray:
    picture = draw(lines or TICKET, scale).astype(float)
    if damage.scratch and lines is None:
        y, x = 12 + 5 * LEADING * scale, 12 + 8 * PITCH * scale
        letter = picture[y : y + ROWS * scale, x : x + scale]
        letter[:] = np.maximum(letter, 200)
    rng = np.random.default_rng(damage.seed)
    flipped = rng.random(picture.shape) < damage.noise
    picture = np.where(flipped, 255 - picture, picture)
    picture += rng.normal(0, 255 * damage.noise, picture.shape)
    return np.clip(picture, 0, 255).astype(np.uint8)


def typed_page(lines: list[str], kerned: bool = False) -> bytes:
    """Text operators: choose a font, move, show. `TJ` shows pieces with small adjustments."""
    commands = ["BT", "/F1 12 Tf", "18 TL", "72 720 Td"]
    for line in lines:
        escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        if kerned:
            half = len(line) // 2
            commands.append(f"[({escaped[:half]}) -40 ({escaped[half:]})] TJ T*")
        else:
            commands.append(f"({escaped}) Tj T*")
    return "\n".join([*commands, "ET"]).encode()


def build_pdf(objects: list[bytes], extra_trailer: str = "") -> bytes:
    """Number the objects from 1, then write the cross-reference table that locates them."""
    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    trailer = f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R {extra_trailer}>>\n"
    return bytes(out + trailer.encode() + b"startxref\n%d\n%%%%EOF\n" % start)


def pack(data: bytes) -> bytes:
    """Valid zlib data made of plain blocks. Compressors differ in the bytes they choose, and
    the sample's hash must be the same on every machine."""
    out = bytearray(b"\x78\x01")
    for start in range(0, max(len(data), 1), 65_535):
        block = data[start : start + 65_535]
        last = start + 65_535 >= len(data)
        out += struct.pack("<BHH", last, len(block), len(block) ^ 0xFFFF) + block
    return bytes(out) + struct.pack(">I", zlib.adler32(data))


def stream(data: bytes, entries: str = "", compress: bool = True) -> bytes:
    if compress:
        data, entries = pack(data), entries + " /Filter /FlateDecode"
    return f"<< /Length {len(data)}{entries} >>\nstream\n".encode() + data + b"\nendstream"


def image_object(picture: np.ndarray) -> bytes:
    height, width = picture.shape
    entries = f" /Type /XObject /Subtype /Image /Width {width} /Height {height}"
    return stream(picture.tobytes(), entries + " /ColorSpace /DeviceGray /BitsPerComponent 8")


def sample_pdf(damage: Damage | None = None) -> bytes:
    picture = ticket_picture(damage or Damage())
    height, width = picture.shape
    # The page places the picture at (72, 400), three quarters of a point for each pixel.
    place = f"q {width * 0.75} 0 0 {height * 0.75} 72 400 cm /Im1 Do Q".encode()
    page = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources {} /Contents {} 0 R >>"
    font, scan = "<< /Font << /F1 9 0 R >> >>", "<< /XObject << /Im1 10 0 R >> >>"
    return build_pdf(
        [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>",
            page.format(font, 6).encode(),
            page.format(font, 7).encode(),
            page.format(scan, 8).encode(),
            stream(typed_page(DELIVERY)),
            stream(typed_page(INSPECTION, kerned=True)),
            stream(place, compress=False),
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
            image_object(picture),
        ]
    )

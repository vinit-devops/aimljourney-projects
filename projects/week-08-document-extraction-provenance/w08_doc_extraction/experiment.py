"""Two experiments: add noise until reading fails, and feed the reader bad files."""

import zlib
from collections.abc import Callable
from dataclasses import dataclass
from statistics import fmean

import numpy as np

from .fields import FieldRule, extract
from .layout import read_document
from .pdf import PdfError
from .sample import TICKET, Damage, build_pdf, image_object, pack, sample_pdf, stream, typed_page

TRUTH = {
    "ticket_number": "W-5831",
    "gross_weight": "18640 KG",
    "tare_weight": "11400 KG",
    "ticket_net_weight": "7240 KG",
    "seal_number": "80B316",
}


@dataclass(frozen=True)
class NoiseResult:
    noise: float
    character_errors: float
    accepted: float
    accepted_wrong: int
    caught_by_shape_or_sums: int  # wrong, confident, and stopped by another check
    fields: int


def noise_sweep(
    rules: list[FieldRule], levels: list[float], threshold: float, scans: int
) -> list[NoiseResult]:
    """Read many noisy copies of the ticket at each level and count what gets through."""
    rows: list[NoiseResult] = []
    for level in levels:
        errors, accepted, wrong, caught = list[float](), 0, 0, 0
        for seed in range(scans):
            data = sample_pdf(Damage(noise=level, scratch=False, seed=seed))
            read = [w.text for w in read_document(data) if w.page == 3]
            errors.append(character_error_rate("".join(TICKET).replace(" ", ""), "".join(read)))
            fields = extract(data, rules, threshold)
            for name, truth in TRUTH.items():
                f = fields[name]
                accepted += not f.needs_review
                if f.value != truth:
                    wrong += not f.needs_review
                    caught += (
                        f.citation is not None and f.needs_review and f.confidence >= threshold
                    )
        total = scans * len(TRUTH)
        rows.append(NoiseResult(level, fmean(errors), accepted / total, wrong, caught, total))
    return rows


def character_error_rate(truth: str, read: str) -> float:
    """Smallest number of inserts, deletes and swaps, divided by the true length."""
    previous = list(range(len(read) + 1))
    for i, a in enumerate(truth, 1):
        row = [i]
        for j, b in enumerate(read, 1):
            row.append(min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (a != b)))
        previous = row
    return previous[-1] / len(truth)


def bad_files() -> list[tuple[str, bytes]]:
    good = sample_pdf()
    catalog, pages = b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] >>"
    page = b"<< /Type /Page /Resources << /XObject << /Im1 5 0 R >> >> /Contents 4 0 R >>"
    show = stream(b"/Im1 Do", compress=False)

    def with_picture(picture: bytes) -> bytes:
        return build_pdf([catalog, pages, page, show, picture])

    tiny = np.zeros((4, 4), np.uint8)
    small = zlib.compress(bytes(8_000_000), 9)  # about 8 KB
    bomb = stream(small, " /Filter /FlateDecode", compress=False)
    huge = image_object(tiny).replace(b"/Width 4 /Height 4", b"/Width 90000 /Height 90000")
    short = image_object(tiny).replace(b"/Height 4", b"/Height 5")
    font = b"<< /Type /Page /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
    helvetica = b"<< /Type /Font /BaseFont /Helvetica >>"
    kids = b" ".join(b"%d 0 R" % n for n in range(3, 63))
    many = [b"<< /Type /Pages /Kids [" + kids + b"] >>", *[page] * 60]
    return [
        ("a text file renamed to .pdf", b"just some words"),
        ("a download that stopped early", good[: len(good) // 2]),
        ("an index that points to the wrong place", good.replace(b"xref\n0 11", b"xxef\n0 11")),
        ("a file over the size limit", good + b" " * 2_000_000),
        ("a stream that expands 1000 times", build_pdf([catalog, pages, page, bomb])),
        ("a picture that claims 8 billion pixels", with_picture(huge)),
        ("a picture with missing pixels", with_picture(short)),
        ("a page listed inside itself", build_pdf([catalog, pages.replace(b"3 0", b"2 0")])),
        ("sixty pages when fifty is the limit", build_pdf([catalog, *many])),
        ("values nested 200 deep", build_pdf([catalog, b"[" * 200 + b"]" * 200])),
        ("an encrypted file", build_pdf([catalog, pages], "/Encrypt 9 0 R ")),
        (
            "a font with unknown widths",
            build_pdf([catalog, pages, font, stream(typed_page(["Hello"])), helvetica]),
        ),
        ("damaged compression", with_picture(_damage(image_object(tiny)))),
    ]


def _damage(picture: bytes) -> bytes:
    packed = pack(bytes(16))
    return picture.replace(packed, b"\xff" * len(packed))


def try_file(data: bytes, read: Callable[[bytes], object] = read_document) -> str:
    """Return the reason a file was refused, or "accepted". Any other error is a bug."""
    try:
        read(data)
    except PdfError as exc:
        return str(exc)
    return "accepted"

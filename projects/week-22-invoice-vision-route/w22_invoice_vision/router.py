"""Choose a route per document, run it, and escalate when the cheap route looks wrong."""

from collections.abc import Callable
from typing import Literal

from .checks import disagreements, problems
from .contracts import Extraction, Reading, RouteName, cents
from .layout import read_layout
from .render import Document
from .text_layer import odd_share, read_text, text_tokens
from .vision import image_tokens, read_grid

Policy = Literal["text", "vision", "both", "routed"]
VERIFY_ABOVE = 500_00
ImageReader = Callable[[Document], Reading]


def read_image(document: Document) -> Reading:
    return read_layout(read_grid(document.pixels))


def choose(document: Document, verify_above: int = VERIFY_ABOVE) -> tuple[RouteName, str]:
    """Use only what the text layer reveals, because looking at pixels is what costs money."""
    text = document.text_layer
    if text is None or len(text) < 50:
        return "vision", "no usable text layer"
    if odd_share(text) > 0.05:
        return "vision", "text layer has unmapped characters"
    reading = read_text(text)
    issues = problems(reading)
    if any("missing" in issue or "could not be read" in issue for issue in issues):
        return "vision", "labels have lost their values, so layout matters"
    if issues:
        return "vision", "text layer fails its own arithmetic"
    if (cents(reading.fields["total"].value) or 0) >= verify_above:
        return "both", "large amount, compare text with pixels"
    return "text", "clean text, small amount"


def extract(
    document: Document,
    policy: Policy = "routed",
    verify_above: int = VERIFY_ABOVE,
    image_reader: ImageReader = read_image,
) -> Extraction:
    route, reason = (
        choose(document, verify_above) if policy == "routed" else (policy, "fixed policy")
    )
    text = document.text_layer or ""
    from_text = read_text(text)
    issues: list[str] = []
    # The router always reads the text layer first, so its tokens are always charged.
    tokens = text_tokens(text) if text and policy != "vision" else 0
    reading = from_text
    if route != "text":
        reading = image_reader(document)
        tokens += image_tokens(document.pixels)
    if route == "both":
        issues += disagreements(from_text, reading)
    issues += problems(reading)
    return Extraction(
        document_id=document.id,
        route=route,
        route_reason=reason,
        reading=reading,
        problems=issues,
        needs_review=bool(issues),
        input_tokens=tokens,
    )

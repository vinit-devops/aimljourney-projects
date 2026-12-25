"""Two tiny media formats we can both write and read: a bitmap font and pairs of tones.

The images are real PGM files and the recordings real WAV files. The reading is genuine pattern
matching and signal processing, but only for this font and these tones. It isn't general OCR, and
the audio part is not speech recognition: nobody speaks, each character is a chord.
"""

import io
import wave
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Array = npt.NDArray[np.float64]

# Seven rows per letter, five pixels per row, as hexadecimal numbers.
FONT = {
    "A": "0E11111F111111", "B": "1E11111E11111E", "C": "0E11101010110E", "D": "1E11111111111E",
    "E": "1F10101E10101F", "F": "1F10101E101010", "G": "0E11101711110E", "H": "1111111F111111",
    "I": "0E04040404040E", "J": "0702020202120C", "K": "11121418141211", "L": "1010101010101F",
    "M": "111B1515111111", "N": "11191513111111", "O": "0E11111111110E", "P": "1E11111E101010",
    "Q": "0E11111115120D", "R": "1E11111E141211", "S": "0F10100E01011E", "T": "1F040404040404",
    "U": "1111111111110E", "V": "11111111110A04", "W": "11111115151B11", "X": "11110A040A1111",
    "Y": "11110A04040404", "Z": "1F01020408101F", "0": "0E11131519110E", "1": "040C040404040E",
    "2": "0E11010608101F", "3": "1F02040201110E", "4": "02060A121F0202", "5": "1F101E0101110E",
    "6": "0608101E11110E", "7": "1F010204080808", "8": "0E11110E11110E", "9": "0E11110F01020C",
    "-": "0000001F000000", ".": "00000000000C0C", " ": "00000000000000",
}  # fmt: skip
CHARACTERS = "".join(FONT)
WIDTH, HEIGHT, MARGIN = 6, 9, 4


def _glyph(char: str) -> Array:
    rows = [int(FONT[char][i : i + 2], 16) for i in range(0, 14, 2)]
    cell = np.zeros((HEIGHT, WIDTH))
    for y, row in enumerate(rows):
        cell[y + 1, :5] = [(row >> (4 - x)) & 1 for x in range(5)]
    return cell


GLYPHS = np.stack([_glyph(char) for char in CHARACTERS])


@dataclass(frozen=True)
class Reading:
    text: str
    confidence: float  # 0 when the best two guesses fit equally well, 1 when there is no doubt.


def check_text(text: str) -> None:
    if unknown := set(text) - set(CHARACTERS):
        raise ValueError(f"no symbol for {sorted(unknown)}")


def draw(text: str, noise: float, seed: int) -> bytes:
    """Write one line as a PGM image. `noise` is the spread of grey values, on a 0 to 1 scale."""
    check_text(text)
    rng = np.random.default_rng(seed)
    top, left = rng.integers(0, MARGIN + 1, 2)
    page = np.zeros((HEIGHT + MARGIN, WIDTH * len(text) + MARGIN))
    for place, char in enumerate(text):
        x = left + place * WIDTH
        page[top : top + HEIGHT, x : x + WIDTH] = GLYPHS[CHARACTERS.index(char)]
    grey = 0.85 - 0.7 * page + rng.normal(0, noise, page.shape)
    pixels = (grey.clip(0, 1) * 255).round().astype(np.uint8)
    return f"P5\n{pixels.shape[1]} {pixels.shape[0]}\n255\n".encode() + pixels.tobytes()


def read_image(data: bytes) -> Reading:
    """Try every small shift of the page, compare each cell with every letter, keep the best."""
    parts = data.split(b"\n", 3)
    if len(parts) != 4 or parts[0] != b"P5":
        raise ValueError("not a PGM image")
    columns, rows = (int(n) for n in parts[1].split())
    if len(parts[3]) != rows * columns or rows != HEIGHT + MARGIN:
        raise ValueError("image is cut off or has the wrong size")
    page = np.frombuffer(parts[3], np.uint8).reshape(rows, columns)
    ink = (0.85 - page / 255) / 0.7
    length = (columns - MARGIN) // WIDTH
    best, lowest = np.zeros((length, len(CHARACTERS))), np.inf
    for top in range(MARGIN + 1):
        for left in range(MARGIN + 1):
            area = ink[top : top + HEIGHT, left : left + length * WIDTH]
            cells = area.reshape(HEIGHT, length, WIDTH).transpose(1, 0, 2)
            errors = ((cells[:, None] - GLYPHS[None]) ** 2).sum(axis=(2, 3)).round(9)
            # Ink outside the letters counts as an error too. Otherwise a nearly empty page
            # fits best where the window misses its only full stop.
            outside = float((ink**2).sum() - (area**2).sum())
            total = round(float(errors.min(axis=1).sum()) + outside, 6)
            if total < lowest:
                best, lowest = errors, total
    ordered = np.sort(best, axis=1)
    doubt = ordered[:, 0] / np.maximum(ordered[:, 1], 1e-9)
    return Reading(
        "".join(CHARACTERS[i] for i in best.argmin(axis=1)), round(float(1 - doubt.mean()), 3)
    )


RATE, SYMBOL = 8000, 320  # 40 milliseconds of sound for each character.
LOW = np.arange(600, 1100, 80)
HIGH = np.arange(1400, 2700, 200)


def play(text: str, noise: float, seed: int) -> bytes:
    """Write one WAV recording. Each character is one low and one high tone, as on a telephone."""
    check_text(text)
    rng = np.random.default_rng(seed)
    time = np.arange(SYMBOL) / RATE
    chords = [divmod(CHARACTERS.index(char), len(HIGH)) for char in text]
    sound = np.concatenate(
        [
            np.sin(2 * np.pi * LOW[low] * time) + np.sin(2 * np.pi * HIGH[high] * time)
            for low, high in chords
        ]
        or [np.zeros(0)]
    )
    sound = 0.1 * (sound + rng.normal(0, noise, len(sound)))
    samples = (sound.clip(-1, 1) * 32767).round().astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(samples.tobytes())
    return buffer.getvalue()


def goertzel(block: Array, frequency: float) -> float:
    """How strongly one frequency is present. Cheaper than a full spectrum for a few tones."""
    factor = 2 * np.cos(2 * np.pi * frequency / RATE)
    before = last = 0.0
    for sample in block.tolist():
        before, last = last, sample + factor * last - before
    return round(float(before**2 + last**2 - factor * before * last), 9)


def read_audio(data: bytes) -> Reading:
    try:
        with wave.open(io.BytesIO(data)) as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (
                RATE,
                1,
                2,
            ):
                raise ValueError("expected 8 kHz, mono, 16 bit")
            samples = np.frombuffer(source.readframes(source.getnframes()), "<i2") / 32767
    except (wave.Error, EOFError) as exc:
        raise ValueError(f"not a WAV recording: {exc}") from exc
    text, sure = "", []
    for start in range(0, len(samples) - SYMBOL + 1, SYMBOL):
        block = samples[start : start + SYMBOL]
        powers = [np.array([goertzel(block, float(f)) for f in group]) for group in (LOW, HIGH)]
        number = int(powers[0].argmax()) * len(HIGH) + int(powers[1].argmax())
        text += CHARACTERS[number] if number < len(CHARACTERS) else " "
        for power in powers:
            second, first = np.sort(power)[-2:]
            sure.append(1 - second / max(first, 1e-9))
    return Reading(text, round(float(np.mean(sure)) if sure else 0.0, 3))

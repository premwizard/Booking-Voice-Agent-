"""Make sure a model's reply is fit to be spoken, before the caller hears any of it."""

import re
import unicodedata

MAX_CHARS = 280


def clean(text: str) -> str:
    """Turn a model's reply into one short thing to say, ending at its first question."""
    text = "".join(c for c in text if unicodedata.category(c) != "Cf")  # invisible characters
    text = re.sub(r"\s*[\u2012-\u2015]\s*", ", ", text)  # dashes are pauses
    text = re.sub(r"[\u2010\u2011]", "-", text).replace("\u2026", "...")
    text = re.sub(r"\$(\d+)(?:\.00)?", r"\1 dollars", text)
    text = re.sub(r"[*_#`|]", "", text)
    text = " ".join(text.split())
    if "?" in text:  # one question at a time, and nothing after it
        text = text[: text.index("?") + 1]
    if len(text) > MAX_CHARS:
        cut = max(text.rfind(end, 0, MAX_CHARS) for end in (". ", "! "))
        text = text[: cut + 1] if cut > 0 else text[:MAX_CHARS].rsplit(" ", 1)[0] + "."
    return text


def is_broken(text: str) -> bool:
    """Models sometimes collapse into endless dots or repeat themselves. `text` is uncleaned."""
    visible = [c for c in text if not c.isspace() and unicodedata.category(c) != "Cf"]
    if not visible or sum(c.isalnum() for c in visible) < 0.7 * len(visible):
        return True
    words = re.findall(r"\w+", text.lower())
    return len(words) >= 24 and len(set(words)) < len(words) / 3

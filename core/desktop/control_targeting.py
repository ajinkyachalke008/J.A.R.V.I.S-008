"""
Safe semantic control targeting adapted from OpenSky's control-map approach.

OpenSky reference: https://github.com/saadkamal/opensky
Adapted for JARVIS's Python / PyQt6 / pywinauto desktop runtime.
See third_party/opensky/LICENSE for the retained MIT notice.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, List, Optional, Sequence, Tuple

# Keep this list intentionally narrow: these controls have predictable
# activation semantics and are suitable for name-based targeting.
_ACTIONABLE_ROLES = {
    "Button": "button",
    "Hyperlink": "link",
    "CheckBox": "checkbox",
    "RadioButton": "radio",
    "MenuItem": "menuitem",
    "TabItem": "tab",
}

_SENSITIVE_NAME = re.compile(
    r"(?:@|://|www\\.|"
    r"\\b(?:password|passcode|secret|token|api[ _-]?key|verification code|otp)\\b|"
    r"\\b(?:sk-|gh[pousr]_|xox[baprs]-|bearer\\b)|"
    r"[\\w-]{26,}|(?:\\d[ -]?){6,})",
    re.IGNORECASE,
)

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
}


def clean_control_name(value: Any, limit: int = 96) -> str:
    """Return a short, safe accessibility label; never return likely secrets."""
    if not isinstance(value, str):
        return ""
    name = " ".join(value.strip().split())
    if not name or len(name) > limit:
        return ""
    if any(unicodedata.category(char) in ("Cc", "Cf") for char in name):
        return ""
    if _SENSITIVE_NAME.search(name):
        return ""
    return name


def normalize_control_name(value: Any) -> str:
    """Normalize a safe label for exact, case-insensitive matching."""
    return " ".join(clean_control_name(value).casefold().split())


def actionable_role(control_type: Any) -> Optional[str]:
    """Map a pywinauto UIA control type to a supported semantic role."""
    if not isinstance(control_type, str):
        return None
    return _ACTIONABLE_ROLES.get(control_type.strip())


def resolve_unique_control(
    elements: Sequence[Any],
    query: str,
) -> Tuple[Optional[Any], str]:
    """
    Resolve one actionable control by exact accessible name.

    Returns (element, status), where status is matched, not_found,
    ambiguous, or invalid_query. Substring/fuzzy matches are deliberately
    rejected so JARVIS never silently chooses the first similar control.
    """
    normalized_query = normalize_control_name(query)
    if not normalized_query:
        return None, "invalid_query"

    matches: List[Any] = []
    for element in elements:
        if not getattr(element, "is_enabled", False):
            continue
        if not getattr(element, "is_visible", False):
            continue
        if actionable_role(getattr(element, "control_type", None)) is None:
            continue
        name = normalize_control_name(getattr(element, "name", ""))
        if name and name == normalized_query:
            matches.append(element)

    if not matches:
        return None, "not_found"
    if len(matches) != 1:
        return None, "ambiguous"
    return matches[0], "matched"


def ordered_control_targets(
    elements: Sequence[Any],
    limit: int = 48,
) -> List[Tuple[int, Any]]:
    """
    Return visible actionable controls in reading order for a future
    numbered-control overlay. The original UIA element stays local.
    """
    safe_limit = max(1, min(int(limit), 48))
    candidates = []
    for element in elements:
        if not getattr(element, "is_enabled", False):
            continue
        if not getattr(element, "is_visible", False):
            continue
        if actionable_role(getattr(element, "control_type", None)) is None:
            continue
        if not clean_control_name(getattr(element, "name", "")):
            continue
        rect = getattr(element, "rect", None)
        if not isinstance(rect, (tuple, list)) or len(rect) != 4:
            continue
        left, top, right, bottom = rect
        if right - left < 3 or bottom - top < 3:
            continue
        candidates.append(element)

    candidates.sort(key=lambda element: (element.rect[1], element.rect[0]))
    return list(enumerate(candidates[:safe_limit], start=1))


def _number_value(value: str) -> Optional[int]:
    if re.fullmatch(r"\\d{1,2}", value):
        return int(value)
    words = value.replace("-", " ").split()
    if len(words) == 1:
        return _NUMBER_WORDS.get(words[0])
    if len(words) == 2:
        tens = _NUMBER_WORDS.get(words[0])
        units = _NUMBER_WORDS.get(words[1])
        if tens in (20, 30, 40) and units is not None and 1 <= units <= 9:
            return tens + units
    return None


def parse_number_command(command: str, active: bool = False) -> Any:
    """
    Parse the local numbered-target vocabulary used by OpenSky.

    Returns 'show', 'hide', an integer 1..48, 'invalid', or None when the
    phrase is not a numbered-control command.
    """
    if not isinstance(command, str):
        return "invalid" if active else None
    text = " ".join(command.casefold().strip().rstrip(".!?").split())
    if text in ("show numbers", "show the numbers"):
        return "show"
    if text in ("hide numbers", "hide the numbers"):
        return "hide"

    match = re.fullmatch(r"click(?: number)?\\s+(.+)", text)
    if not match:
        return "invalid" if active and text == "click" else None

    number = _number_value(match.group(1).strip())
    if number is None or not 1 <= number <= 48:
        return "invalid"
    return number


__all__ = [
    "actionable_role",
    "clean_control_name",
    "normalize_control_name",
    "ordered_control_targets",
    "parse_number_command",
    "resolve_unique_control",
]

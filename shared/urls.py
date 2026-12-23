import re
from django.urls import re_path

_CONVERTER_REGEX = {
    "uuid": "[0-9a-fA-F-]+",
    "slug": "[-a-zA-Z0-9_]+",
    "int": "[0-9]+",
    "str": "[^/]+",
    None: "[^/]+",
}


def _replace_converter(match: re.Match) -> str:
    kind = match.group(1)
    name = match.group(2)
    inner = _CONVERTER_REGEX.get(kind, "[^/]+")
    return f"(?P<{name}>{inner})"


def flex_path(pattern: str, view, name: str | None = None):
    """Register an endpoint matching both with and without a trailing slash."""
    cleaned = pattern.lstrip("^").rstrip("/$")
    converted = re.sub(
        r"<(?:(uuid|slug|int|str):)?([a-zA-Z_][a-zA-Z0-9_]*)>",
        _replace_converter,
        cleaned,
    )
    if not converted:
        return re_path(r"^/?$", view, name=name)
    return re_path(rf"^{converted}/?$", view, name=name)

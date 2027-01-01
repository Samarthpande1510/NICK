"""Small edits to strategies written as text."""

import re


def exit_wins(text: str) -> str:
    """Puts `on_conflict_exit` on every entry line that doesn't say what wins yet."""
    return re.sub(
        r"^(?!.*on_conflict_)(.*\bentry (?:long|short) when .*\))[ \t]*$",
        r"\1 on_conflict_exit",
        text,
        flags=re.MULTILINE,
    )

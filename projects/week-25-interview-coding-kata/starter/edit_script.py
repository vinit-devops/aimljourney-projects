"""Dynamic programming: the shortest diff between two versions of a prompt."""


def edit_script(old: list[str], new: list[str]) -> list[tuple[str, str]]:
    """Return ("keep" | "remove" | "add", word) steps that turn old into new.

    Use as few "remove" and "add" steps as possible."""
    raise NotImplementedError

"""A shared text as a replicated growable array (RGA), a small sequence CRDT.

A position such as "character 5" changes when somebody else types. So each character gets a
permanent name, and an edit says "after the character named X". Replicas that have received the
same edits show the same text, in whatever order the edits arrived.
"""

from dataclasses import dataclass, field

Name = tuple[int, str]  # A counter that only grows, plus the replica, so names never collide.


@dataclass(frozen=True)
class Insert:
    name: Name
    after: Name | None
    char: str


@dataclass(frozen=True)
class Delete:
    target: Name


Edit = Insert | Delete


@dataclass
class Cell:
    name: Name
    char: str
    deleted: bool = False


@dataclass
class Replica:
    id: str
    cells: list[Cell] = field(default_factory=list)
    counter: int = 0
    waiting: list[Edit] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "".join(cell.char for cell in self.cells if not cell.deleted)

    def insert(self, index: int, text: str) -> list[Insert]:
        """Type `text` at a visible position. Returns the edits to send to the others."""
        visible = [cell.name for cell in self.cells if not cell.deleted]
        if not 0 <= index <= len(visible):
            raise IndexError(f"position {index} is outside the text")
        after = visible[index - 1] if index else None
        edits = []
        for char in text:
            edit = Insert((self.counter + 1, self.id), after, char)
            self._apply(edit)
            edits.append(edit)
            after = edit.name
        return edits

    def delete(self, index: int, count: int = 1) -> list[Delete]:
        visible = [cell.name for cell in self.cells if not cell.deleted]
        if index < 0 or count < 0 or index + count > len(visible):
            raise IndexError(f"cannot delete {count} characters at {index}")
        edits = [Delete(name) for name in visible[index : index + count]]
        for edit in edits:
            self._apply(edit)
        return edits

    def receive(self, edits: list[Edit]) -> None:
        """Apply edits in any order, any number of times. Early ones wait for what they need."""
        self.waiting += edits
        progress = True
        while progress:
            still_waiting = [edit for edit in self.waiting if not self._apply(edit)]
            progress = len(still_waiting) < len(self.waiting)
            self.waiting = still_waiting

    def _place(self, name: Name) -> int | None:
        return next((i for i, cell in enumerate(self.cells) if cell.name == name), None)

    def _apply(self, edit: Edit) -> bool:
        if isinstance(edit, Delete):
            place = self._place(edit.target)
            if place is None:
                return False
            # Keep the cell as a tombstone. Someone may be typing right after this character.
            self.cells[place].deleted = True
            return True
        if self._place(edit.name) is not None:
            return True  # A repeated delivery changes nothing.
        place = 0
        if edit.after is not None:
            found = self._place(edit.after)
            if found is None:
                return False
            place = found + 1
        # Two people typed at the same place. Larger names go first, on every replica alike.
        while place < len(self.cells) and self.cells[place].name > edit.name:
            place += 1
        self.cells.insert(place, Cell(edit.name, edit.char))
        self.counter = max(self.counter, edit.name[0])
        return True


def by_position(text: str, edits: list[tuple[int, str]]) -> str:
    """The tempting shortcut: replay "insert at position n" as it arrives. It diverges."""
    for index, addition in edits:
        text = text[:index] + addition + text[index:]
    return text

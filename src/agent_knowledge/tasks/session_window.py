"""In-memory consolidation schedule for one task (docs/session-memory.md, section 4)."""


class Window:
    """Keep the same instance across compactions and task switches."""

    def __init__(self, dynamic: bool = False) -> None:
        if type(dynamic) is not bool:
            raise ValueError("invalid_dynamic")
        self._dynamic = dynamic
        self.interval = 4
        self.turns = 0
        self.runs = 0
        self._changes = 0
        self._added_bytes = 0
        self._previous_empty = False

    def finish_turn(self, *, changes: int, added_bytes: int,
                    pressure: float | None = None) -> bool:
        """Return True only when a window closes with useful changes."""
        if type(changes) is not int or changes < 0:
            raise ValueError("invalid_changes")
        if type(added_bytes) is not int or added_bytes < 0:
            raise ValueError("invalid_added_bytes")
        if pressure is not None and (type(pressure) not in (int, float) or not 0 <= pressure <= 1):
            raise ValueError("invalid_pressure")

        # A drop in pressure must not postpone the current deadline.
        high_pressure = pressure is not None and pressure >= 0.70
        if self._dynamic and high_pressure:
            self.interval = 2

        self.turns += 1
        self._changes += changes
        self._added_bytes += added_bytes
        if self.turns < self.interval and self._added_bytes < 4 * 1024:
            return False

        has_changes = self._changes > 0
        if has_changes:
            self.runs += 1

        if self._dynamic:
            if high_pressure or self._changes >= 3:
                self.interval = 2
            elif not has_changes and self._previous_empty:
                self.interval = 8
            else:
                self.interval = 4
            self._previous_empty = not has_changes

        self.turns = self._changes = self._added_bytes = 0
        return has_changes

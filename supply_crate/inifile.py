"""An INI file (GameUserSettings.ini, Game.ini) as lines, edited in place so comments, order and unknown keys survive.

The same rules as the page's IniFile (editor/js/ini-files.js): sections and keys are found without case, a key's
values are its lines in file order, and an edit changes only the lines it must.
"""


class IniLines:
    """An INI file's lines (a BOM and Windows line ends are dropped); text() gives the file back."""

    def __init__(self, text: str) -> None:
        self.lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if self.lines and self.lines[-1] == "":
            self.lines.pop()

    def text(self) -> str:
        """The file's text now, ending with a line end."""
        return "\n".join(self.lines) + "\n"

    def range(self, section: str) -> tuple[int, int] | None:
        """(header line, line after the section's last) of [SECTION], or None."""
        start, want = None, section.lower()
        for i, line in enumerate(self.lines):
            t = line.strip()
            if t.startswith("[") and t.endswith("]"):
                if start is not None:
                    return start, i
                if t[1:-1].lower() == want:
                    start = i
        return None if start is None else (start, len(self.lines))

    @staticmethod
    def key_value(line: str) -> tuple[str, str] | None:
        """A line's (key, value), or None for a blank, comment or section line."""
        t = line.strip()
        if not t or t[0] in ";#[" or "=" not in t:
            return None
        k, v = t.split("=", 1)
        return k.strip(), v.strip()

    def index(self, section: str, key: str) -> list[int]:
        """The line numbers of KEY in [SECTION]."""
        r = self.range(section)
        if r is None:
            return []
        want = key.lower()
        out = []
        for i in range(r[0] + 1, r[1]):
            kv = self.key_value(self.lines[i])
            if kv and kv[0].lower() == want:
                out.append(i)
        return out

    def get_all(self, section: str, key: str) -> list[str]:
        """Every value of KEY in [SECTION], in file order ([] when it isn't set)."""
        return [self._entry(i)[1] for i in self.index(section, key)]

    def _entry(self, i: int) -> tuple[str, str]:
        """(key, value) of line I, which index() found, so it is a key line."""
        kv = self.key_value(self.lines[i])
        return kv if kv else ("", "")

    def _insert_point(self, r: tuple[int, int]) -> int:
        """Where a new line goes in section R: after its last line that isn't blank."""
        e = r[1]
        while e > r[0] + 1 and not self.lines[e - 1].strip():
            e -= 1
        return e

    def _end_with_blank_line(self) -> None:
        """A blank line before a new section, unless the file is empty or already ends with one."""
        if self.lines and self.lines[-1].strip():
            self.lines.append("")

    def set(self, section: str, key: str, value: str) -> None:
        """Make KEY in [SECTION] one line with VALUE (its first line changed, the others dropped; added if missing)."""
        ix = self.index(section, key)
        if ix:
            self.lines[ix[0]] = f"{self._entry(ix[0])[0]}={value}"
            for i in reversed(ix[1:]):
                del self.lines[i]
            return
        r = self.range(section)
        if r is None:
            self._end_with_blank_line()
            self.lines += [f"[{section}]", f"{key}={value}"]
            return
        self.lines.insert(self._insert_point(r), f"{key}={value}")

    def set_all(self, section: str, key: str, values: list[str]) -> None:
        """Make KEY in [SECTION] a list of VALUES, one line each ([] drops it); in place if the count is the same."""
        ix = self.index(section, key)
        if ix and len(ix) == len(values):
            for i, v in zip(ix, values, strict=True):
                self.lines[i] = f"{self._entry(i)[0]}={v}" if self._entry(i)[1] != v else self.lines[i]
            return
        if ix:
            at = ix[0]
            for i in reversed(ix):
                del self.lines[i]
        else:
            r = self.range(section)
            if r is not None:
                at = self._insert_point(r)
            elif not values:
                return
            else:
                self._end_with_blank_line()
                self.lines.append(f"[{section}]")
                at = len(self.lines)
        self.lines[at:at] = [f"{key}={v}" for v in values]

    def put(self, section: str, key: str, values: list[str]) -> None:
        """Give KEY in [SECTION] these VALUES as the page's presets do: one value with set, others with set_all."""
        if len(values) == 1:
            self.set(section, key, values[0])
        else:
            self.set_all(section, key, values)

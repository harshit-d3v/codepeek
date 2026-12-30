"""Bounded implementation excerpts for exact symbols in a dynamic MCP batch."""

from retrieval import live


def without_docstring(source, start):
    """Omit only a standalone multiline Python docstring above real statements."""
    from syntax import parser

    tree = parser("python").parse(source.lstrip(" \t").encode())
    root = tree.root_node
    if root.has_error or root.named_child_count != 1:
        return source
    node = root.named_child(0)
    if node.type not in ("function_definition", "class_definition"):
        return source
    body = node.child_by_field_name("body")
    if not body:
        return source
    statements = [s for s in body.named_children if s.type != "comment"]
    if len(statements) < 2:
        return source
    first = statements[0]
    if first.type != "expression_statement" or first.named_child_count != 1:
        return source
    literal = first.named_child(0)
    # No bytes, templates, interpolated strings, or other expressions.
    if literal.type != "string" or literal.child(0).text.lower().rstrip(b"\"'") not in (
        b"",
        b"r",
        b"u",
    ):
        return source
    lo, hi = literal.start_point.row, literal.end_point.row
    lines = source.split("\n")
    if lo == 0 or hi - lo < 2 or lines[lo][: literal.start_point.column].strip():
        return source
    if lines[hi].encode()[literal.end_point.column :].strip():
        return source
    lines[lo : hi + 1] = [
        " " * literal.start_point.column + f"# docstring omitted through line {start + hi}"
    ]
    return "\n".join(lines)


class Excerpts:
    """One short-lived reader per batch. Keep at most one verified file in memory."""

    def __init__(self, db, root, expired):
        self.db, self.root, self.expired = db, root, expired
        self.path = None
        self.remaining = 64000
        self.reads = 32

    def get(self, row, full):
        path, start, end = row["path"], row["line"], row["end"]
        if self.expired():
            raise RuntimeError("request interrupted")
        if self.path != path:
            self.reads -= 1
            if self.reads < 0:
                raise ValueError("too many source files")
            (digest,) = self.db.execute(
                "select fingerprint from files where path=?", (path,)
            ).fetchone()
            self.lines = live(self.root, path, digest)
            self.path = path
        if not 1 <= start <= end <= len(self.lines):
            raise ValueError("invalid source range")
        source = "\n".join(self.lines[start - 1 : end])
        if not full and row["lang"] == "python" and len(source.encode()) <= 64000:
            source = without_docstring(source, start)
        self.remaining -= len(source.encode())
        if self.remaining < 0:
            raise ValueError("source budget exceeded")
        if full:
            return dict(row, source=source)
        return [path, start, end, source]

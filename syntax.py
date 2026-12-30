"""Convert concrete grammar nodes into named tokens and ranges for Blood."""

import json
from functools import lru_cache

import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Parser

REVISION = "receiver-1"

EXTRA = {"rust", "go", "java", "c", "cpp", "php", "ruby", "kotlin", "swift", "csharp", "dart"}
SUPPORTED = EXTRA | {"python", "javascript", "typescript"}


@lru_cache(maxsize=16)
def parser(lang):
    if lang in EXTRA:
        import importlib

        module = importlib.import_module("tree_sitter_" + ("c_sharp" if lang == "csharp" else lang))
        return Parser(Language((module.language_php if lang == "php" else module.language)()))
    grammar = {
        "python": tree_sitter_python.language,
        "javascript": tree_sitter_javascript.language,
        "typescript": tree_sitter_typescript.language_typescript,
        "tsx": tree_sitter_typescript.language_tsx,
    }
    return Parser(Language(grammar[lang]()))


def events(lang, data):
    tree = parser(lang).parse(data)
    # Node.parent walks down from the root, which takes quadratic time in deeply nested code.
    stack = [(tree.root_node, None, None)]
    items = []
    definitions = set()

    def emit(node, name, kind, alias=""):
        if not name:
            raise ValueError("AST node without a name")
        if len(items) >= 100000:
            raise ValueError("AST event limit")
        items.append(
            dict(
                tag=kind,
                name=name.text.decode()[:512],
                line=name.start_point.row + 1,
                col=name.start_point.column + 1,
                end=node.end_point.row + 1,
                first=node.start_byte,
                last=node.end_byte,
                alias=alias,
            )
        )

    while stack:
        n, p, above = stack.pop()
        t = n.type
        field = n.child_by_field_name
        if n.is_error or n.is_missing:
            emit(n, n, "error")
            continue
        if t in ("import_statement", "import_from_statement"):
            module = field("module_name") or field("source")
            if module:
                namespace = next(
                    (
                        g
                        for c in n.named_children
                        for g in c.named_children
                        if g.type == "namespace_import" and g.named_children
                    ),
                    None,
                )
                emit(
                    n, module, "import", namespace.named_children[-1].text.decode() if namespace else ""
                )
                for item in n.children_by_field_name("name"):
                    if lang == "python" and module.text.strip(b".") == b"":
                        emit(
                            n,
                            item.child_by_field_name("name") or item,
                            "relative_module",
                            (item.child_by_field_name("alias") or item).text.decode(),
                        )
                    emit(
                        n,
                        item.child_by_field_name("name") or item,
                        "binding",
                        (item.child_by_field_name("alias") or item).text.decode(),
                    )
                if field("source"):
                    for clause in n.named_children:
                        for group in clause.named_children:
                            for item in group.named_children:
                                if item.type == "import_specifier":
                                    emit(
                                        n,
                                        item.child_by_field_name("name"),
                                        "binding",
                                        (item.child_by_field_name("alias") or item).text.decode(),
                                    )
            else:
                for item in n.children_by_field_name("name"):
                    emit(
                        n,
                        item.child_by_field_name("name") or item,
                        "import",
                        (item.child_by_field_name("alias") or item).text.decode(),
                    )
            continue
        name = field("name")
        if t == "assignment":
            name = field("left")
        if t == "function_definition" and field("declarator"):
            name = field("declarator")
            while name.child_by_field_name("declarator"):
                name = name.child_by_field_name("declarator")
        if name and name.type in (
            "identifier",
            "type_identifier",
            "property_identifier",
            "field_identifier",
            "name",
            "simple_identifier",
        ):
            definitions.add(name.id)
            value = field("value") or field("right")
            emit(
                n,
                name,
                "arrow_function"
                if value and value.type in ("arrow_function", "lambda", "function_expression")
                else t,
            )
        if t in ("identifier", "property_identifier", "type_identifier"):
            if (
                n.id in definitions
                or p.child_by_field_name("name") == n
                or (p.type == "assignment" and p.child_by_field_name("left") == n)
            ):
                continue
            target = (
                p if p.type in ("attribute", "member_expression") and p.named_children[-1] == n else n
            )
            call = (p if target == n else above).child_by_field_name("function") == target
            receiver = ""
            if target != n:
                obj = target.child_by_field_name("object")
                receiver = obj.text.decode() if obj and obj.end_byte - obj.start_byte <= 512 else "?"
            emit(n, n, "call" if call else "ref", receiver)
        stack.extend(reversed([(k, n, p) for k in n.children if k.is_named or k.is_missing]))
    return json.dumps(items, ensure_ascii=False).encode()

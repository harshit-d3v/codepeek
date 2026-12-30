"""Optional Tk shell. Source and graph operations use the same read-only index."""

import json
import re
import tkinter as tk

from adapter import core, lookup, relationship
from appearance import Appearance, DARK, GraphCanvas, MONO
from retrieval import live, report

BG, PANEL, FG, ACCENT = DARK[:4]


def call_sites(db, symbol, limit=75):
    """Show evidence at call sites. Never infer a unique callee from a bare name."""
    path, line = symbol["path"], symbol["line"]
    location = f"{path}:{line}"
    owner = symbol["qualified"]
    sites = []
    for row in relationship(db, "callers", symbol["name"], limit, 0):
        if location in (row["candidates"] or "").split(","):
            sites.append(("in", row["owner"] or "<module>", row))
    for row in relationship(db, "callees", owner, limit, 0):
        if row["path"] == path and row["owner"] == owner and line <= row["line"] <= symbol["end"]:
            sites.append(("out", row["original"], row))
    return sites


class Desktop:
    def __init__(self, db, root):
        self.db, self.root = db, root
        w = self.window = tk.Tk()
        w.title("CodePeek  /  " + root.name)
        w.geometry("1150x720")
        w.configure(bg=BG)
        w.option_add("*Font", f"{{{MONO}}} 10")
        bar = tk.Frame(w, bg=BG)
        bar.pack(fill="x", padx=16, pady=16)
        tk.Label(bar, text="CodePeek", bg=BG, fg=ACCENT, font=(MONO, 16, "bold")).pack(
            side="left"
        )
        self.input = tk.Entry(bar, bg=PANEL, fg=FG, insertbackground=ACCENT, relief="flat")
        self.input.pack(side="left", fill="x", expand=True, padx=18, ipady=8)
        for text, action in [
            ("Search", self.search),
            ("Files", self.files),
            ("Impact", self.impact),
            ("Imports", self.graph),
            ("Calls", self.calls),
            ("Stats", self.stats),
        ]:
            tk.Button(bar, text=text, command=action, relief="flat", bg=PANEL, fg=FG, padx=10).pack(
                side="left", padx=2
            )
        self.list = tk.Listbox(
            w,
            width=36,
            bg=PANEL,
            fg=FG,
            selectbackground="#295c53",
            relief="flat",
            exportselection=False,
        )
        self.list.pack(side="left", fill="y", padx=(16, 0), pady=(0, 16))
        self.text = tk.Text(w, bg=BG, fg=FG, relief="flat", wrap="none", padx=20, pady=8)
        self.text.tag_configure("match", background="#213f40")
        self.text.tag_configure("keyword", foreground=ACCENT)
        self.canvas = GraphCanvas(w, bg=BG, highlightthickness=0)
        self.list.bind("<<ListboxSelect>>", self.preview)
        w.bind("<Control-g>", lambda _: self.calls())
        self.input.bind("<Return>", lambda _: self.search())
        w.bind("<Control-f>", lambda _: self.input.focus_set())
        self.canvas.bind("<ButtonPress-1>", lambda e: self.canvas.scan_mark(e.x, e.y))
        self.canvas.bind("<B1-Motion>", lambda e: self.canvas.scan_dragto(e.x, e.y, gain=1))

        def zoom(e):
            # X11 numbers the wheel buttons, Windows sends one event with a signed delta.
            k = 1.1 if e.num == 4 or e.delta > 0 else 0.91
            self.canvas.scale("all", self.canvas.canvasx(e.x), self.canvas.canvasy(e.y), k, k)

        for event in ("<Button-4>", "<Button-5>", "<MouseWheel>"):
            self.canvas.bind(event, zoom)
        self.appearance = Appearance(self, bar)
        self.input.focus_set()
        self.files()
        self.stats()

    def display(self, body, line=0):
        self.canvas.pack_forget()
        t = self.text
        t.pack(fill="both", expand=True)
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("1.0", body)
        if line:
            t.tag_add("match", f"{line}.0", f"{line + 1}.0")
            for m in re.finditer(
                r"\b(def|fn|let|pub|class|import|return|if|for|function|const|export|struct)\b",
                body[:32000],
            ):
                t.tag_add("keyword", f"1.0+{m.start()}c", f"1.0+{m.end()}c")
            t.see(f"{line}.0")
        t.configure(state="disabled")

    def populate(self, rows):
        self.rows = rows
        self.list.delete(0, "end")
        for r in rows:
            self.list.insert("end", "  " + r.get("qualified", "") + "  " + r["path"])
        if rows:
            self.list.selection_set(0)
            self.preview()
        else:
            self.display("No matches")

    def preview(self, *_):
        if not self.list.curselection():
            return
        row = self.rows[self.list.curselection()[0]]
        self.preview_row(row)

    def preview_row(self, row):
        path = row["path"]
        try:
            digest = self.db.execute("select fingerprint from files where path=?", (path,)).fetchone()
            if not digest:
                raise ValueError("Index changed")
            self.display("\n".join(live(self.root, path, digest[0])), row.get("line", 1))
        except (ValueError, OSError) as e:
            self.display(str(e))

    def stats(self):
        self.display(str(self.root) + "\n\n" + json.dumps(report(self.db, "stats", 50, 0), indent=3))

    def search(self):
        self.populate(lookup(self.db, "search", self.input.get(), 100))

    def files(self):
        self.populate(report(self.db, "map", 500, 0))

    def impact(self):
        self.populate(relationship(self.db, "impact", self.input.get(), 100, 0))

    def calls(self):
        if not self.list.curselection():
            return
        row = self.rows[self.list.curselection()[0]]
        if row.get("kind") not in ("function", "method", "constructor"):
            self.display("Search for a function or method and select a result to see calls.")
            return
        sites = call_sites(self.db, row)
        nodes = {"focus": row}
        labels = {"focus": row["qualified"][-22:] + "\n" + row["path"][-22:]}
        edges = []
        for i, (direction, name, site) in enumerate(sites):
            key = str(i)
            nodes[key] = site
            labels[key] = name[-22:] + "\n" + site["status"] + " · L" + str(site["line"])
            a, b = (key, "focus") if direction == "in" else ("focus", key)
            edges.append(dict(source=a, target=b))
        self.render_graph("focus", edges, labels, lambda key: self.preview_row(nodes[key]))
        caption = "Callers   →   selected symbol   →   callees     •     Double-click to view source"
        if not sites:
            caption = "No matching call sites in the candidate window"
        self.canvas.create_text(390, 16, text=caption, fill=FG, tags="caption")

    def graph(self, focus=None):
        if focus is None:
            if not self.list.curselection():
                return
            focus = self.rows[self.list.curselection()[0]]["path"]
        edges = [
            dict(r)
            for r in self.db.execute(
                "select path source,target from dependencies where path=? or target=? order by 1,2 limit 150",
                (focus, focus),
            )
        ]
        labels = {path: path[-21:] for e in edges for path in e.values()}
        labels[focus] = focus[-21:]
        self.render_graph(focus, edges, labels, self.graph)

    def render_graph(self, focus, edges, labels, activate):
        net = dict(edges=edges, roots=[focus], cycles=False, depth=1)
        nodes = json.loads(core("layout", json.dumps(net).encode()))
        xy = {n["path"]: (n["x"], n["y"]) for n in nodes}
        self.text.pack_forget()
        c = self.canvas
        c.pack(fill="both", expand=True)
        c.delete("all")
        c.configure(scrollregion=(0, 0, 840, max(y for _, y in xy.values()) + 50))
        c.xview_moveto(0)
        c.yview_moveto(0)
        for e in edges:
            x, y = xy[e["source"]]
            u, v = xy[e["target"]]
            d = 96 if u > x else -96
            c.create_line(x + d, y, u - d, v, fill=ACCENT, arrow="last", width=2)
        for path, (x, y) in xy.items():
            box = c.create_rectangle(
                x - 96,
                y - 19,
                x + 96,
                y + 19,
                fill=PANEL,
                outline=ACCENT if path == focus else "#475864",
            )
            label = c.create_text(x, y, text=labels[path], fill=FG, justify="center", tags="node")
            for item in (box, label):
                c.tag_bind(item, "<Double-Button-1>", lambda _, p=path: activate(p))

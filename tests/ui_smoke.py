from test_vectors import adapter, root

from desktop import Desktop

app = Desktop(adapter.connect(root, False), root)
app.input.insert(0, "lookup")
app.search()
app.window.update()
assert "def lookup" in app.text.get("1.0", "end")
app.graph()
app.window.update()
assert len(app.canvas.find_all()) > 2
app.input.delete(0, "end")
app.input.insert(0, "login path:fixtures/example/src/auth.py")
app.search()
app.calls()
app.window.update()
labels = [app.canvas.itemcget(item, "text") for item in app.canvas.find_withtag("node")]
assert any("handle_request" in label for label in labels), labels
assert any("normalize" in label for label in labels), labels
assert any("unresolved" in label for label in labels), labels
caller = next(
    node
    for node in app.canvas.find_withtag("node")
    if "handle_request" in app.canvas.itemcget(node, "text")
)
x, y = map(int, app.canvas.coords(caller))
for _ in range(2):
    app.canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    app.canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
    app.window.update()
assert "def handle_request" in app.text.get("1.0", "end")
app.impact()
app.stats()
app.window.destroy()
print("desktop smoke passed")

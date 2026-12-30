"""Run under Xvfb after indexing the checkout."""

from test_vectors import adapter, root
from desktop import Desktop
from appearance import DARK, LIGHT

db = adapter.connect(root, False)
app = Desktop(db, root)
try:
    app.input.insert(0, "lookup")
    app.search()
    app.window.update()
    app.graph()
    app.window.update()
    settings = app.appearance
    assert app.text.cget("background") == DARK[0]
    settings.menu.invoke(0)
    settings.menu.invoke(1)
    settings.menu.invoke(5)
    assert app.text.cget("wrap") == "word"
    assert settings.face.cget("size") == 14
    for _ in range(2):
        labels = [i for i in app.canvas.find_all() if app.canvas.type(i) == "text"]
        assert labels and all(app.canvas.itemcget(i, "fill") == LIGHT[2] for i in labels)
        app.graph()
    settings.menu.invoke(0)
    assert app.canvas.cget("background") == DARK[0]
    assert app.input.get() == "lookup"
    print("desktop settings passed")
finally:
    app.window.destroy()
    db.close()

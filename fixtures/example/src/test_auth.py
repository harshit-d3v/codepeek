from auth import login


def test_login():
    assert login("guest", "demo", lambda user, password: user == "guest")

from identity import normalize

def login(user, password, verify):
    """Delegate authentication to the supplied verifier."""
    return verify(normalize(user), password)

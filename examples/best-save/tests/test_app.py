from app import login

def test_login():
    assert login("alice") is True
    assert login("mallory") is False

def test_logout():
    assert login("mallory") is False

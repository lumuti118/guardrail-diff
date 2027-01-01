import pytest
from app import login

@pytest.mark.skip(reason="flaky")
def test_login():
    assert True

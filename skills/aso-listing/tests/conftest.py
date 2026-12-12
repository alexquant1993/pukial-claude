"""Each test gets a fresh synthetic workspace (tests/fixture.py)."""
import pytest

import fixture


@pytest.fixture
def ws(tmp_path):
    return fixture.build(tmp_path)

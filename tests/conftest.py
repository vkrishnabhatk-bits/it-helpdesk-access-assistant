import shutil

import pytest

from helpdesk import auth
from helpdesk.seed import DEMO_PASSWORD, seed


@pytest.fixture(scope="session")
def seeded_db(tmp_path_factory):
    """Build the demo database once: hashing the passwords is slow on purpose."""
    folder = tmp_path_factory.mktemp("seeded")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("HELPDESK_RUNTIME", str(folder))
        seed()
    return folder / "helpdesk.db"


@pytest.fixture(autouse=True)
def runtime(tmp_path, monkeypatch, seeded_db):
    """Give every test its own copy of the database and its own audit log."""
    shutil.copy(seeded_db, tmp_path)
    monkeypatch.setenv("HELPDESK_RUNTIME", str(tmp_path))
    return tmp_path


@pytest.fixture
def token():
    return lambda user_id: auth.login(user_id, DEMO_PASSWORD).token

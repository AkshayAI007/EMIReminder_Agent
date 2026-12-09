from types import SimpleNamespace

import pytest

from lumen_agent.main import borrower_id_for


def ctx(metadata="", room=""):
    return SimpleNamespace(job=SimpleNamespace(metadata=metadata), room=SimpleNamespace(name=room))


@pytest.mark.parametrize(
    ("metadata", "room", "expected"),
    [
        ('{"borrower_id": "B005"}', "lumen-B003-abc", "B005"),  # metadata wins
        ("", "lumen-B003-abc", "B003"),
        ("not json", "playground-room", "B001"),
    ],
)
def test_borrower_selection(metadata, room, expected, monkeypatch):
    monkeypatch.delenv("LUMEN_BORROWER_ID", raising=False)
    assert borrower_id_for(ctx(metadata, room)) == expected


def test_borrower_from_env(monkeypatch):
    monkeypatch.setenv("LUMEN_BORROWER_ID", "B007")
    assert borrower_id_for(ctx()) == "B007"

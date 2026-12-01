"""Text that comes from a connection is escaped before it is put into a page."""
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.mark.parametrize("script", ["logs.js", "monitor.js"])
def test_device_labels_and_user_ids_are_never_inserted_raw(script):
    source = (WEB / script).read_text(encoding="utf-8")
    raw = re.findall(r"\$\{\s*(?:[a-z]\.)(?:device|dev|user|text|why|llm_error)[^}]*\}", source)
    assert raw == []

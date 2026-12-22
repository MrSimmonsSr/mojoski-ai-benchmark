"""Independent checks for overlapping task requirements."""
from types import SimpleNamespace
import pytest
from tools.coding import replace


@pytest.mark.parametrize("old,success", [("333", True), ("33", False), ("absent", False),
                                         ("3", False), ("\r\n", False)])
def test_literal_replacement_preserves_surroundings(old, success):
    path = "src/example.py"
    initial = "header\r\n333\r\nend"
    workspace = SimpleNamespace(files={path: initial})
    result = replace(workspace, dict(path=path, old=old, new="4"))
    assert result["ok"] is success
    assert workspace.files == {path: "header\r\n4\r\nend" if success else initial}

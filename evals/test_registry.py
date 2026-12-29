import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_registry


def test_registry_format_and_list():
    caps = ash_registry.format_capabilities()
    lines = [ln for ln in caps.splitlines() if ln.strip()]
    assert 1 <= len(lines) <= 6
    assert "amazon" in caps.lower()
    assert "GREEN" not in caps and "YELLOW" not in caps and "RED" not in caps
    assert "[" not in caps and "]" not in caps
    assert ".py" not in caps and "ash_" not in caps.lower()
    files = ash_registry.list_ash_files()
    assert "src/ash_policy.py" in files
    assert "src/ash_registry.py" in files


def test_read_ash_file_allows_src_and_blocks_traversal():
    ok, content = ash_registry.read_ash_file("src/ash_registry.py", max_chars=500)
    assert ok and "FeatureSpec" in content
    ok_bad, _ = ash_registry.read_ash_file("../.env")
    assert not ok_bad
    ok_env, _ = ash_registry.read_ash_file(".env")
    assert not ok_env

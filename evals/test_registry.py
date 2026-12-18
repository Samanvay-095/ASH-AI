import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_registry


def test_registry_format_and_list():
    caps = ash_registry.format_capabilities()
    assert "ASH capabilities:" in caps
    assert "[GREEN]" in caps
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

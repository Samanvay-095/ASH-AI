"""Guard & safety tests for shared path resolution (ash_paths.py + ash_policy.py)."""
from __future__ import annotations

import re
from pathlib import Path

import ash_paths as paths
import ash_policy as policy


_HARDCODED_USER_PATH_RX = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9._-]+", re.I)


def _find_hardcoded_user_paths(target_dir: Path) -> list[str]:
    hits = []
    for p in sorted(target_dir.glob("*.py")):
        for i, ln in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
            if _HARDCODED_USER_PATH_RX.search(ln):
                hits.append(f"{p.name}:{i}: {ln.strip()}")
    return hits


def test_no_hardcoded_user_paths_in_src():
    src_dir = Path(__file__).resolve().parent.parent / "src"
    hits = _find_hardcoded_user_paths(src_dir)
    assert hits == [], f"Hard-coded user paths remain: {hits}"


def test_hardcoded_user_path_guard_catches_fake_paths(tmp_path):
    fake_bs = tmp_path / "fake_backslash.py"
    fake_bs.write_text('REPO = r"C:\\Users\\alice\\ASH-AI"\n', encoding="utf-8")
    fake_fs = tmp_path / "fake_slash.py"
    fake_fs.write_text('REPO = "C:/Users/bob/ASH-AI"\n', encoding="utf-8")
    hits = _find_hardcoded_user_paths(tmp_path)
    assert len(hits) == 2, f"Expected guard to catch both fake paths, got: {hits}"

def test_missing_paths_section_uses_defaults(tmp_path, monkeypatch):
    monkeypatch.delenv("ASH_REPO_ROOT", raising=False)
    monkeypatch.delenv("ASH_VENV_PY", raising=False)
    cfg = tmp_path / "config.toml"
    cfg.write_text('[intelligence]\ndefault_model = "qwen3.5:4b"\n', encoding="utf-8")

    assert paths.get_repo_root(cfg) == paths.DEFAULT_REPO_ROOT
    assert paths.get_policy_repo_root(cfg) == paths.DEFAULT_REPO_ROOT.resolve()
    venv = paths.get_venv_python(cfg)
    assert venv.name.lower().startswith("python")


def test_general_paths_support_config_and_env_overrides(tmp_path, monkeypatch):
    cfg = tmp_path / "config.toml"
    custom_repo = tmp_path / "my_repo"
    custom_py = tmp_path / "python.exe"
    cfg.write_text(
        f'[paths]\nrepo_root = "{custom_repo.as_posix()}"\nvenv_python = "{custom_py.as_posix()}"\n',
        encoding="utf-8",
    )
    monkeypatch.delenv("ASH_REPO_ROOT", raising=False)
    monkeypatch.delenv("ASH_VENV_PY", raising=False)
    assert paths.get_repo_root(cfg) == custom_repo
    assert paths.get_venv_python(cfg) == custom_py

    env_repo = tmp_path / "env_repo"
    monkeypatch.setenv("ASH_REPO_ROOT", str(env_repo))
    assert paths.get_repo_root(cfg) == env_repo


def test_policy_path_never_widened_by_env_or_bad_config(tmp_path, monkeypatch):
    default_root = paths.DEFAULT_REPO_ROOT.resolve()

    # 1. Environment variable must NEVER affect policy repo root
    for bad_env in ("C:\\", str(Path.home()), "C:\\Windows", str(tmp_path)):
        monkeypatch.setenv("ASH_REPO_ROOT", bad_env)
        resolved = paths.get_policy_repo_root(tmp_path / "missing.toml")
        assert resolved == default_root
        assert not policy.is_in_workspace(Path("C:/Windows/System32/cmd.exe"), (resolved,))
        assert not policy.is_in_workspace(Path.home() / "Documents" / "secret.txt", (resolved,))

    monkeypatch.delenv("ASH_REPO_ROOT", raising=False)

    # 2. Bad or widening config.toml [paths].repo_root values must be rejected
    bad_configs = [
        "C:\\",
        str(Path.home()),
        str(Path.home().parent),
        "C:\\Windows",
        "../..",
        str(tmp_path),  # exists, but is not an ASH-AI repo
    ]
    for idx, bad_val in enumerate(bad_configs):
        cfg = tmp_path / f"bad_{idx}.toml"
        escaped = bad_val.replace("\\", "\\\\")
        cfg.write_text(f'[paths]\nrepo_root = "{escaped}"\n', encoding="utf-8")
        resolved = paths.get_policy_repo_root(cfg)
        assert resolved == default_root, f"Bad config widened policy root: {bad_val} -> {resolved}"
        assert not policy.is_in_workspace(Path("C:/Windows/System32/cmd.exe"), (resolved,))
        assert not policy.is_in_workspace(Path.home() / "Documents" / "secret.txt", (resolved,))
def test_devtools_repo_root_ignores_env_override(tmp_path, monkeypatch):
    import importlib
    import ash_devtools as devtools

    default_root = paths.DEFAULT_REPO_ROOT.resolve()
    monkeypatch.setenv("ASH_REPO_ROOT", str(tmp_path))
    importlib.reload(devtools)
    try:
        assert devtools.REPO_ROOT == default_root
        assert devtools.REPORTS_DIR == default_root / "reports"
    finally:
        monkeypatch.delenv("ASH_REPO_ROOT", raising=False)
        importlib.reload(devtools)

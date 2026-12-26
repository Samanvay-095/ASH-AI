"""Global pytest isolation: prevent any test from writing to real user notes/DBs/logs."""
from __future__ import annotations

from pathlib import Path
import pytest


@pytest.fixture(autouse=True)
def _isolate_real_user_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    iso = tmp_path / "_isolated_runtime"
    iso.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("LOCALAPPDATA", str(iso))

    try:
        import ash_ops as _ops
        monkeypatch.setattr(_ops, "NOTES_FILE", iso / "Ash_Notes.md")
    except Exception:
        pass

    try:
        import ash_vault as _vault
        monkeypatch.setattr(_vault, "DB_PATH", iso / "knowledge_vault.db")
        monkeypatch.setattr(_vault, "VAULT_DIR", iso / "Ash_Vault")
        monkeypatch.setattr(_vault, "YT_NOTES_DIR", iso / "Ash_Vault" / "YouTube")
    except Exception:
        pass

    try:
        import ash_tasks as _tasks
        monkeypatch.setattr(_tasks, "TASKS_DB_PATH", iso / "tasks.db")
    except Exception:
        pass

    try:
        import ash_memory as _mem
        monkeypatch.setattr(_mem, "MEMORY_DB_PATH", iso / "memory.db")
        monkeypatch.setattr(_mem, "AUDIT_DB_PATH", iso / "audit.db")
    except Exception:
        pass

    try:
        import ash_confidence as _conf
        _orig_rec = _conf.record_confidence_mistake

        def _isolated_record(*args, **kwargs):
            if kwargs.get("log_path") is None and len(args) < 7:
                kwargs["log_path"] = iso / "confidence_mistakes.jsonl"
            return _orig_rec(*args, **kwargs)

        monkeypatch.setattr(_conf, "record_confidence_mistake", _isolated_record)
    except Exception:
        pass

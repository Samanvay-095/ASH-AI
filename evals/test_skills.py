import sys
from pathlib import Path

sys.path.insert(0, str(Path(r"C:\Users\krish\ASH-AI\src")))
import ash_skills


def test_list_and_load_skills_and_block_traversal(tmp_path):
    (tmp_path / "demo-skill.md").write_text(
        "# Demo Skill\nDescription: Quick demo.\nMode: council\n\nDo the demo.\n",
        encoding="utf-8",
    )
    items = ash_skills.list_skills(skills_dir=tmp_path)
    assert len(items) == 1
    assert items[0]["name"] == "demo-skill"
    assert items[0]["description"] == "Quick demo."

    loaded = ash_skills.load_skill("demo-skill", skills_dir=tmp_path)
    assert loaded and loaded["instructions"] == "Do the demo."
    assert ash_skills.load_skill("../secret", skills_dir=tmp_path) is None
    assert ash_skills.load_skill("missing", skills_dir=tmp_path) is None


def test_run_skill_enforces_local_mode_for_private_prompts(tmp_path):
    (tmp_path / "review.md").write_text(
        "# Review\nDescription: Code review.\nMode: council\n\nCheck bugs.\n",
        encoding="utf-8",
    )
    seen = []

    def fake_council(prompt, mode="council"):
        seen.append((mode, prompt))
        return {"ok": True, "answers": {"Ollama": "Looks clean."}, "merged": "[Ollama] Looks clean.", "notes": []}

    pub = ash_skills.run_skill("review", "def add(a, b): return a + b", skills_dir=tmp_path, council_fn=fake_council)
    assert pub["ok"] and pub["mode"] == "council"

    priv = ash_skills.run_skill("review", "Check C:\\Users\\krish\\secret.py", skills_dir=tmp_path, council_fn=fake_council)
    assert priv["ok"] and priv["mode"] == "local"
    assert seen[0][0] == "council" and seen[1][0] == "local"


def test_handle_skill_command_routes_cleanly(tmp_path):
    (tmp_path / "chess-prep.md").write_text(
        "# Chess Prep\nDescription: Opening plans.\nMode: council\n\nGive 2 lines.\n",
        encoding="utf-8",
    )
    assert "chess-prep" in (ash_skills.handle_skill_command("list skills", skills_dir=tmp_path) or "")
    assert "Opening plans." in (ash_skills.handle_skill_command("show skill chess-prep", skills_dir=tmp_path) or "")
    assert ash_skills.handle_skill_command("what's eating ram", skills_dir=tmp_path) is None

    def fake_council(prompt, mode="council"):
        return {"ok": True, "answers": {"Ollama": "Play 1.b3", "Gemini": "Play 1.b3"}, "merged": "1.b3", "notes": []}

    out = ash_skills.handle_skill_command("run skill chess-prep Nimzowitsch-Larsen", skills_dir=tmp_path, council_fn=fake_council)
    assert out and "Ran skill 'chess-prep'" in out

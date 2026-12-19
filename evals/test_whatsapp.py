import json
import sys
from pathlib import Path

SRC = Path(r"C:\Users\krish\ASH-AI\src")
ROOT = Path(r"C:\Users\krish\ASH-AI")
sys.path.insert(0, str(SRC))

import ash_policy as pol
import ash_screen_agent as scr
import ash_whatsapp as wa


def _ctx(tmp_path: Path) -> pol.PolicyContext:
    return pol.PolicyContext(turn_id="wa-test", task_id="task-wa", audit_db=tmp_path / "audit.db")


def test_resolve_raw_phone_numbers_and_txt_and_json_contacts(tmp_path):
    jp = tmp_path / "whatsapp_contacts.json"
    tp = tmp_path / "whatsapp_contacts.txt"
    jp.write_text(json.dumps({"Sabhya": "9876543210", "Ayush": "+91 91234 56789"}), encoding="utf-8")
    tp.write_text(
        "# Local WhatsApp contacts\n"
        "Mom: 98111-22233\n"
        "Ayush = 919999988888\n"
        "Aditya, +91 90000 11111\n",
        encoding="utf-8",
    )

    # Raw 10-digit and +91 numbers resolve directly without being saved
    assert wa.resolve_recipient("9876501234", json_path=jp, txt_path=tp) == ("+919876501234", "919876501234")
    assert wa.resolve_recipient("+91 98765-01234", json_path=jp, txt_path=tp) == ("+919876501234", "919876501234")

    # TXT contacts work and override JSON on same name
    assert wa.resolve_recipient("mom", json_path=jp, txt_path=tp) == ("Mom", "919811122233")
    assert wa.resolve_recipient("Ayush", json_path=jp, txt_path=tp) == ("Ayush", "919999988888")
    assert wa.resolve_recipient("aditya", json_path=jp, txt_path=tp) == ("Aditya", "919000011111")

    # JSON-only contact still resolves
    assert wa.resolve_recipient("sabhya", json_path=jp, txt_path=tp) == ("Sabhya", "919876543210")

    # Unknown name returns None
    assert wa.resolve_recipient("UnknownPerson", json_path=jp, txt_path=tp) is None


def test_exact_confirm_matching_prevents_accidental_triggers():
    assert wa.is_confirm_reply("yes") is True
    assert wa.is_confirm_reply("Yes, send it!") is True
    assert wa.is_confirm_reply("yesterday I saw him") is False
    assert wa.is_confirm_reply("yes wait dont send") is False
    assert wa.is_cancel_reply("cancel") is True
    assert wa.is_cancel_reply("nope.") is True


def test_send_wa_aborts_enter_when_whatsapp_not_focused(tmp_path):
    opened = []
    pressed = []
    res = wa.send_whatsapp_message(
        "+919876543210",
        "919876543210",
        "On my way",
        auto_send=True,
        focus_timeout_s=0.15,
        settle_s=0.0,
        ctx=_ctx(tmp_path),
        open_uri_fn=lambda u: opened.append(u),
        foreground_fn=lambda: scr.ForegroundWindow(1, 100, "chrome.exe", "WhatsApp Web - Chrome"),
        press_enter_fn=lambda: pressed.append("ENTER"),
        sleep_fn=lambda s: None,
    )
    assert len(opened) == 1
    assert res["ok"] is False and res["sent"] is False and res["draft_opened"] is True
    assert pressed == []  # Must NEVER press Enter into Chrome or another app


def test_send_wa_aborts_if_focus_drifts_before_enter(tmp_path):
    wins = iter([
        scr.ForegroundWindow(10, 200, "whatsapp.exe", "WhatsApp"),
        scr.ForegroundWindow(20, 300, "powershell.exe", "Windows PowerShell"),
    ])
    pressed = []
    res = wa.send_whatsapp_message(
        "Mom",
        "919811122233",
        "Reached hostel",
        auto_send=True,
        focus_timeout_s=0.5,
        settle_s=0.0,
        ctx=_ctx(tmp_path),
        open_uri_fn=lambda u: None,
        foreground_fn=lambda: next(wins),
        press_enter_fn=lambda: pressed.append("ENTER"),
        sleep_fn=lambda s: None,
    )
    assert res["sent"] is False
    assert pressed == []


def test_send_wa_succeeds_only_when_whatsapp_desktop_holds_focus(tmp_path):
    opened = []
    pressed = []
    res = wa.send_whatsapp_message(
        "Mom",
        "919811122233",
        "Reached hostel",
        auto_send=True,
        focus_timeout_s=0.5,
        settle_s=0.0,
        ctx=_ctx(tmp_path),
        open_uri_fn=lambda u: opened.append(u),
        foreground_fn=lambda: scr.ForegroundWindow(10, 200, "whatsapp.root.exe", "WhatsApp"),
        press_enter_fn=lambda: pressed.append("ENTER"),
        sleep_fn=lambda s: None,
    )
    assert res["ok"] is True and res["sent"] is True
    assert opened == ["whatsapp://send?phone=919811122233&text=Reached%20hostel"]
    assert pressed == ["ENTER"]
    assert "Recipient=Mom" in res["preview"]


def test_whatsapp_contacts_files_protected_and_gitignored():
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8-sig")
    assert "whatsapp_contacts.txt" in gi
    assert "whatsapp_contacts.json" in gi
    assert pol.is_protected_path(wa.WA_TXT_PATH) is True
    assert pol.is_protected_path(wa.WA_JSON_PATH) is True

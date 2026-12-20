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
def test_strip_india_prefix_handles_plus91_and_keeps_dial_uri_valid():
    assert wa.strip_india_prefix("+91 98765 43210") == "9876543210"
    assert wa.strip_india_prefix("+919876543210") == "9876543210"
    assert wa.strip_india_prefix("919876543210") == "9876543210"
    assert wa.strip_india_prefix("0091-98765-43210") == "9876543210"
    assert wa.strip_india_prefix("+91 09876543210") == "9876543210"
    assert wa.strip_india_prefix("09876543210") == "9876543210"
    assert wa.strip_india_prefix("+91 98765 43210 ::: +91 91111 22222") == "9876543210"
    # Non-Indian international number stays intact (digits only)
    assert wa.strip_india_prefix("+1 (415) 555-0199") == "14155550199"
    # WhatsApp URI automatically re-adds 91 (without '+') when dialing
    assert wa.build_whatsapp_uri("9876543210", "Hi") == "whatsapp://send?phone=919876543210&text=Hi"


def test_import_and_clean_csv_json_and_txt_strips_plus91_with_backup(tmp_path):
    # 1. Google Contacts CSV
    csv_in = tmp_path / "contacts.csv"
    csv_in.write_text(
        "First Name,Last Name,Phone 1 - Value\n"
        "Sabhya,Sharma,+91 98765 43210\n"
        "Ayush,Verma,91-91234-56789 ::: +91 90000 00001\n"
        "Rohan,A,09811122233\n"
        "Rohan,B,+91 98111 22244\n"
        "NoPhone,Person,\n",
        encoding="utf-8",
    )
    out_json = tmp_path / "whatsapp_contacts.json"
    res = wa.import_and_clean_contacts(csv_in, output_path=out_json)
    assert res["ok"] is True
    assert res["total_saved"] == 4
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["Sabhya Sharma"] == "9876543210"
    assert saved["Ayush Verma"] == "9123456789"
    assert saved["Rohan A"] == "9811122233"
    assert saved["Rohan B"] == "9811122244"

    # 2. Cleaning an existing JSON file in place creates a .bak backup and strips +91
    out_json.write_text(json.dumps({"Mom": "+91 98765-00001", "Dad": "9876500002"}), encoding="utf-8")
    res_json = wa.import_and_clean_contacts(out_json)
    assert res_json["ok"] is True
    assert res_json["backup"].endswith(".bak")
    cleaned = json.loads(out_json.read_text(encoding="utf-8"))
    assert cleaned == {"Mom": "9876500001", "Dad": "9876500002"}

    # 3. Cleaning a .txt file in place strips +91
    txt_in = tmp_path / "whatsapp_contacts.txt"
    txt_in.write_text("Mom: +91 98765 00001\nFriend = 09123456789\n", encoding="utf-8")
    res_txt = wa.import_and_clean_contacts(txt_in)
    assert res_txt["ok"] is True
    txt_out = txt_in.read_text(encoding="utf-8")
    assert "+91" not in txt_out
    assert "Mom: 9876500001" in txt_out
    assert "Friend: 9123456789" in txt_out


def test_first_name_unique_match_and_duplicate_name_safety(tmp_path):
    jp = tmp_path / "whatsapp_contacts.json"
    tp = tmp_path / "whatsapp_contacts.txt"
    jp.write_text(
        json.dumps({
            "Sabhya Sharma": "9876543210",
            "Rohan Verma": "9811122233",
            "Rohan Singh": "9811122244",
        }),
        encoding="utf-8",
    )
    # Unique first name resolves cleanly
    assert wa.resolve_recipient("sabhya", json_path=jp, txt_path=tp) == ("Sabhya Sharma", "919876543210")
    # Ambiguous first name refuses to guess
    assert wa.resolve_recipient("rohan", json_path=jp, txt_path=tp) is None
    # Full name resolves unambiguously
    assert wa.resolve_recipient("Rohan Singh", json_path=jp, txt_path=tp) == ("Rohan Singh", "919811122244")
def test_import_and_clean_repairs_trailing_comma_json(tmp_path):
    broken = tmp_path / "whatsapp_contacts.json"
    broken.write_text('{\n  "Mom": "+91 98765 00001",\n  "Dad": "919876500002",\n}\n', encoding="utf-8")
    res = wa.import_and_clean_contacts(broken)
    assert res["ok"] is True
    assert res["repaired_json"] is True
    assert res["total_saved"] == 2
    reloaded = json.loads(broken.read_text(encoding="utf-8"))
    assert reloaded == {"Mom": "9876500001", "Dad": "9876500002"}
def test_parse_wa_send_command_handles_natural_phrasing_and_skips_notifications():
    assert wa.parse_wa_send_command("send me on whatsapp : hello") == ("me", "hello")
    assert wa.parse_wa_send_command('send message to me on whatsapp , message : "hello"') == ("me", "hello")
    assert wa.parse_wa_send_command("send 9876543210 on whatsapp: on my way") == ("9876543210", "on my way")
    assert wa.parse_wa_send_command("whatsapp Sabhya saying match starts at 5") == ("Sabhya", "match starts at 5")
    assert wa.parse_wa_send_command("send hello to me on whatsapp") == ("me", "hello")
    assert wa.parse_wa_send_command("send a whatsapp message to Mom: happy new year") == ("Mom", "happy new year")

    # Notifications and drafts must NOT be treated as direct send commands
    assert wa.parse_wa_send_command("check my whatsapp notifications") is None
    assert wa.parse_wa_send_command("read whatsapp messages") is None
    assert wa.parse_wa_send_command("draft a whatsapp message to Sabhya") is None
    assert wa.parse_wa_send_command("send message to me on whatsapp") is None

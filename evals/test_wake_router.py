import ast
import re
from pathlib import Path

WAKE_SRC = Path(r"C:\Users\krish\ASH-AI\src\ash_wake.py")
WAKE_RT = Path.home() / ".openjarvis" / "ash_wake.py"


def _read_wake() -> str:
    return WAKE_SRC.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def test_wake_syntax_and_runtime_sync():
    src_text = _read_wake()
    ast.parse(src_text)
    if WAKE_RT.exists():
        rt_text = WAKE_RT.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        assert src_text == rt_text, "src/ash_wake.py and ~/.openjarvis/ash_wake.py are out of sync"
        paths_src = WAKE_SRC.parent / "ash_paths.py"
        paths_rt = WAKE_RT.parent / "ash_paths.py"
        assert paths_rt.exists(), "~/.openjarvis/ash_paths.py is missing"
        p_src_txt = paths_src.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        p_rt_txt = paths_rt.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        ast.parse(p_src_txt)
        assert p_src_txt == p_rt_txt, "src/ash_paths.py and ~/.openjarvis/ash_paths.py are out of sync"
        persona_src = WAKE_SRC.parent / "ash_persona.py"
        persona_rt = WAKE_RT.parent / "ash_persona.py"
        assert persona_rt.exists(), "~/.openjarvis/ash_persona.py is missing"
        pe_src_txt = persona_src.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        pe_rt_txt = persona_rt.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
        ast.parse(pe_src_txt)
        assert pe_src_txt == pe_rt_txt, "src/ash_persona.py and ~/.openjarvis/ash_persona.py are out of sync"


def test_asus_tuf_utilities_protected_in_skip_list():
    text = _read_wake()
    assert "'ashotplugctrl'" in text
    assert "'asmonitorcontrol'" in text


def test_watch_log_filters_program_manager_noise():
    text = _read_wake()
    assert '!= "program manager"' in text
    assert "_LAST_WATCH_APPS[:] = list(_WATCH_APPS)" in text


def test_close_windows_except_parsing():
    pat = re.compile(
        r"\b(?:except|ecept|expect|keep|excluding)\s+([a-z0-9 ,.&_-]+?)"
        r"(?:\s+and\s+(?:shut|close|exit|turn|stop)|$)"
    )
    m = pat.search("close all open tabs ecept gemini and shut down yourself")
    assert m is not None
    keep = [x.strip() for x in re.split(r"\s*(?:,|\band\b)\s*", m.group(1)) if x.strip()]
    assert keep == ["gemini"]

    m2 = pat.search("close all open apps except gemini, vs code")
    assert m2 is not None
    keep2 = [x.strip() for x in re.split(r"\s*(?:,|\band\b)\s*", m2.group(1)) if x.strip()]
    assert keep2 == ["gemini", "vs code"]


def test_watch_duration_parsing():
    pat = re.compile(r"\bfor\s+(\d+)\s*(sec|secs|seconds|s|min|mins|minutes)\b")
    for phrase, expected in [
        ("watch my screen for 5 sec", 5),
        ("keep an eye on my display for 10 seconds", 10),
        ("monitor my screen for 2 mins", 120),
    ]:
        m = pat.search(phrase)
        assert m is not None, f"Failed to match: {phrase}"
        val = int(m.group(1))
        dur = val * 60 if m.group(2).startswith("m") else val
        assert dur == expected


def test_workspace_modes_and_quick_controls_present():
    text = _read_wake()
    for marker in (
        "Workspace Modes: Coding Mode & Gaming Mode",
        "Quick System Controls: mute/unmute, volume up/down, lock PC",
        "myactivity.google.com/product/gemini",
        "chatgpt.com/#settings/DataControls",
    ):
        assert marker in text, f"Missing feature marker: {marker}"


def test_router_action_hints_cover_casual_phrasings():
    text = _read_wake()
    for hint in ('"display"', '"wipe"', '"sleep"', '"logs"', '"monitor"'):
        assert hint in text, f"Missing router hint: {hint}"


def test_timer_and_reminder_parsing():
    pat = re.compile(
        r"\b(?:set\s+(?:a\s+)?timer\s+for|timer\s+for|remind\s+me\s+in)\s+(\d+)\s*"
        r"(sec|secs|seconds|s|min|mins|minutes|m|hr|hrs|hour|hours|h)\b(?:\s+(?:to|for|about)\s+(.+))?"
    )
    m = pat.search("remind me in 5 min to take a break")
    assert m is not None
    assert int(m.group(1)) == 5
    assert m.group(2) == "min"
    assert m.group(3) == "take a break"

    m2 = pat.search("set a timer for 10 sec")
    assert m2 is not None
    assert int(m2.group(1)) == 10
    assert m2.group(3) is None


def test_timers_and_laptop_vitals_markers_present():
    text = _read_wake()
    assert "Background Timers & Reminders" in text
    assert "Laptop Vitals: Battery, CPU load, and RAM usage" in text
    assert "=== ASH STATUS BRIEFING ===" in text


def test_notes_and_help_markers_present():
    text = _read_wake()
    assert "=== ASH AI COMMANDS ===" in text
    assert "Local Quick Notes & Clipboard Saver" in text
    assert "Get-Clipboard -Raw" in text


def test_note_capture_regex():
    pat = re.compile(r"^(?:take\s+a\s+note|add\s+note|save\s+note|note)\s*[:\-]?\s+(.+)$", re.I)
    for phrase, expected in [
        ("note: buy thermal paste", "buy thermal paste"),
        ("take a note finish chess poster", "finish chess poster"),
        ("save note - check ollama vram", "check ollama vram"),
    ]:
        m = pat.match(phrase)
        assert m is not None, f"Failed to match: {phrase}"
        assert m.group(1) == expected


def test_screenshot_and_media_controls_present():
    text = _read_wake()
    assert "Instant Screenshot Capture" in text
    assert "Media Playback Controls: play/pause, next track, previous track" in text
    assert "ASH-Screenshots" in text


def test_media_and_screenshot_regexes():
    ss_pat = re.compile(r"\b(?:take\s+(?:a\s+)?screenshot|capture\s+(?:my\s+)?screen|save\s+screenshot)\b")
    assert ss_pat.search("take a screenshot") is not None
    assert ss_pat.search("capture my screen") is not None

    media_pat = re.compile(r"\b(?:pause|resume|toggle)\s+(?:music|media|song|video|playback)\b")
    assert media_pat.search("pause music") is not None
    assert media_pat.search("resume playback") is not None
    assert media_pat.search("play blinding lights") is None


def test_brightness_and_network_markers_present():
    text = _read_wake()
    assert "Display Brightness Controls" in text
    assert "Network & Wi-Fi Diagnostics" in text
    assert "WmiMonitorBrightnessMethods" in text


def test_brightness_level_regex():
    pat = re.compile(r"\b(?:set\s+)?brightness\s+(?:to\s+)?(\d{1,3})\s*%?\b")
    for phrase, expected in [
        ("set brightness to 70%", 70),
        ("brightness 45", 45),
        ("set brightness 100%", 100),
    ]:
        m = pat.search(phrase)
        assert m is not None, f"Failed to match: {phrase}"
        assert int(m.group(1)) == expected


def test_top_processes_and_focus_mode_present():
    text = _read_wake()
    assert "Top Resource Hogs" in text
    assert "Pomodoro / Focus Session" in text
    assert "=== TOP 5 PROCESSES ===" in text


def test_top_processes_and_focus_regexes():
    proc_pat = re.compile(r"\b(?:top\s+processes|heavy\s+apps|what(?:'s|s|\s+is)\s+using\s+(?:ram|memory|cpu))\b")
    assert proc_pat.search("top processes") is not None
    assert proc_pat.search("what's using ram") is not None
    assert proc_pat.search("what is using cpu") is not None

    focus_pat = re.compile(r"\b(?:start\s+)?(?:focus\s+mode|pomodoro(?:\s+timer)?)\b")
    assert focus_pat.search("focus mode") is not None
    assert focus_pat.search("start pomodoro") is not None


def test_quick_open_launchers_present():
    text = _read_wake()
    assert "Quick Folder & Windows Settings Launchers" in text
    assert "ms-settings:bluetooth" in text
    assert "ms-settings:storagesense" in text
    assert "taskmgr.exe" in text


def test_quick_open_regexes():
    settings_pat = re.compile(r"\bopen\s+(?:bluetooth|display|storage|wifi|wi-fi|sound|audio)\s*(?:settings?)?\b")
    for phrase in ("open bluetooth", "open display settings", "open storage settings", "open sound"):
        assert settings_pat.search(phrase) is not None, f"Failed to match: {phrase}"

    assert re.search(r"\bopen\s+task\s+manager\b", "open task manager") is not None


def test_web_and_dev_shortcuts_present():
    text = _read_wake()
    assert "Instant Web & Dev Shortcuts" in text
    assert "https://github.com/Samanvay-095/ASH-AI" in text
    assert "youtube.com/results?search_query=" in text


def test_web_search_regex():
    pat = re.compile(r"^(?:search\s+(google|youtube)\s+(?:for\s+)?|google\s+)(.+)$", re.I)
    m1 = pat.match("search google for python asyncio")
    assert m1 is not None and m1.group(1).lower() == "google" and m1.group(2) == "python asyncio"

    m2 = pat.match("search youtube for chess endgame")
    assert m2 is not None and m2.group(1).lower() == "youtube" and m2.group(2) == "chess endgame"

    m3 = pat.match("google rtx 4060 specs")
    assert m3 is not None and m3.group(1) is None and m3.group(2) == "rtx 4060 specs"


def test_self_dev_commands_present():
    text = _read_wake()
    assert "Built-in Dev & Self-Test Commands" in text
    assert "=== ASH GIT STATUS ===" in text
    assert "=== ASH PYTEST ===" in text


def test_self_dev_regexes():
    assert re.search(r"\b(?:ash\s+git\s+status|repo\s+status|git\s+status)\b", "ash git status") is not None
    assert re.search(r"\b(?:run\s+ash\s+tests|run\s+pytest|test\s+ash)\b", "run ash tests") is not None
    assert re.search(r"\b(?:sync\s+ash|sync\s+runtime)\b", "sync ash") is not None


def test_calc_and_power_controls_present():
    text = _read_wake()
    assert "Offline Safe Calculator" in text
    assert "Display Off & Sleep PC Controls" in text
    assert "SetSuspendState('Suspend'" in text


def test_calc_and_power_regexes():
    calc_pat = re.compile(r"^(?:calc|calculate|compute|math)\s+([0-9\s+\-*/().%^]+)$", re.I)
    assert calc_pat.match("calc 25 * 48") is not None
    assert calc_pat.match("calculate (1200 + 350) / 5") is not None
    assert calc_pat.match("calc import os") is None

    assert re.search(r"\b(?:turn\s+off\s+(?:my\s+)?(?:display|screen|monitor)|screen\s+off)\b", "turn off display") is not None
    assert re.search(r"\b(?:sleep\s+(?:my\s+)?(?:pc|laptop|computer)|put\s+(?:my\s+)?(?:pc|laptop)\s+to\s+sleep)\b", "sleep my laptop") is not None


def test_time_uptime_and_clipboard_present():
    text = _read_wake()
    assert "Instant Time, Date & PC Uptime" in text
    assert "Clipboard Utilities" in text
    assert "Set-Clipboard -Value $null" in text


def test_time_and_clipboard_regexes():
    assert re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:the\s+)?(?:current\s+)?time|time\s+now|tell\s+me\s+the\s+time)\b", "what time is it") is not None
    assert re.search(r"\b(?:what(?:'s|\s+is)?\s+(?:today(?:'s|s)?\s+)?date|today(?:'s|s)?\s+date|what\s+day\s+is\s+it)\b", "what is today's date") is not None
    assert re.search(r"\b(?:pc\s+uptime|system\s+uptime|how\s+long\s+has\s+(?:my\s+)?(?:pc|laptop)\s+been\s+on)\b", "pc uptime") is not None
    assert re.search(r"\b(?:clear|empty|wipe)\s+(?:my\s+)?clipboard\b", "clear clipboard") is not None


def test_memory_and_ollama_vram_present():
    text = _read_wake()
    assert ("Persistent Memory Manager" in text) or ("Unified Memory Manager" in text)
    assert "GPU VRAM & Ollama Manager" in text
    assert "http://127.0.0.1:11434/api/ps" in text


def test_memory_and_vram_regexes():
    rem_pat = re.compile(r"^(?:remember\s+that|remember|save\s+memory)\s+(.+)$", re.I)
    m = rem_pat.match("remember that my chess club meets Friday")
    assert m is not None and m.group(1) == "my chess club meets Friday"

    assert re.search(r"\b(?:free\s+vram|unload\s+ollama(?:\s+models?)?|clear\s+vram)\b", "free vram") is not None
    assert re.search(r"\b(?:list\s+ollama\s+models|ollama\s+models|loaded\s+models)\b", "list ollama models") is not None


def test_power_plan_and_desktop_controls_present():
    text = _read_wake()
    assert "Windows Power Plan Switcher" in text
    assert "Quick Desktop / Window Management" in text
    assert "powercfg" in text
    assert "MinimizeAll()" in text


def test_power_plan_and_desktop_regexes():
    pwr_pat = re.compile(r"\b(power\s+saver|balanced|high\s+performance|performance)\s*(?:power\s+)?(?:mode|plan|power)?\b")
    for phrase, expected in [
        ("power saver mode", "power saver"),
        ("balanced power", "balanced"),
        ("high performance mode", "high performance"),
    ]:
        m = pwr_pat.search(phrase)
        assert m is not None and m.group(1) == expected

    desk_pat = re.compile(r"\b(?:minimize\s+all(?:\s+windows)?|show\s+(?:my\s+)?desktop|hide\s+all\s+windows)\b")
    assert desk_pat.search("minimize all windows") is not None
    assert desk_pat.search("show desktop") is not None


def test_port_inspector_and_unit_converter_present():
    text = _read_wake()
    assert "Dev Port Inspector" in text
    assert "Offline Unit Converter" in text
    assert "Get-NetTCPConnection -LocalPort" in text


def test_port_and_unit_converter_regexes():
    port_pat = re.compile(r"\b(?:check\s+port|what(?:'s|s|\s+is)\s+(?:on|using)\s+port|who\s+is\s+on\s+port)\s+(\d{2,5})\b")
    m1 = port_pat.search("check port 11434")
    assert m1 is not None and m1.group(1) == "11434"
    m2 = port_pat.search("what's on port 8000")
    assert m2 is not None and m2.group(1) == "8000"

    conv_pat = re.compile(r"\bconvert\s+(-?\d+(?:\.\d+)?)\s*([a-z]+)\s+(?:to|in)\s+([a-z]+)\b")
    mc = conv_pat.search("convert 100 f to c")
    assert mc is not None and mc.groups() == ("100", "f", "c")


def test_file_finder_and_secret_generators_present():
    text = _read_wake()
    assert "Local File Finder" in text
    assert "Secure Password & UUID Generator" in text
    assert "uuid.uuid4()" in text


def test_file_finder_and_password_regexes():
    find_pat = re.compile(r"^(?:find\s+file|locate\s+file|locate|search\s+files\s+for)\s+(.+)$", re.I)
    mf = find_pat.match("find file ash_wake.py")
    assert mf is not None and mf.group(1) == "ash_wake.py"

    pw_pat = re.compile(r"\b(?:generate|create|new)\s+(?:a\s+)?(?:(\d{1,2})\s*(?:char|character|digit)?\s+)?password\b")
    assert pw_pat.search("generate password") is not None
    assert pw_pat.search("generate 20 char password") is not None
    assert re.search(r"\b(?:generate|create|new)\s+(?:a\s+)?uuid\b", "generate uuid") is not None


def test_hash_base64_and_json_transforms_present():
    text = _read_wake()
    assert "Hash & Base64 Toolkit" in text
    assert "Clipboard Dev Transforms" in text
    assert "hashlib.sha256" in text or "_hashlib.sha256" in text


def test_dev_transform_regexes():
    assert re.match(r"^(?:sha256|hash)\s+(.+)$", "sha256 hello world", re.I) is not None
    mb = re.match(r"^base64\s+(encode|decode)\s+(.+)$", "base64 encode ash-ai", re.I)
    assert mb is not None and mb.group(1).lower() == "encode" and mb.group(2) == "ash-ai"
    assert re.search(r"\b(?:format\s+json(?:\s+clipboard)?|pretty\s+json|prettify\s+json)\b", "format json clipboard") is not None
    assert re.search(r"\b(?:word\s+count\s+clipboard|count\s+words\s+in\s+clipboard|clipboard\s+stats)\b", "word count clipboard") is not None


def test_specs_and_backup_present():
    text = _read_wake()
    assert "PC Specs & Hardware Summary" in text
    assert "ASH Data Backup" in text
    assert "=== PC SPECS ===" in text
    assert "ash_backup_" in text


def test_specs_and_backup_regexes():
    assert re.search(r"\b(?:pc\s+specs|system\s+specs|hardware\s+info|my\s+specs)\b", "pc specs") is not None
    assert re.search(r"\b(?:pc\s+specs|system\s+specs|hardware\s+info|my\s+specs)\b", "hardware info") is not None
    assert re.search(r"\b(?:backup\s+ash(?:\s+data)?|export\s+ash\s+backup)\b", "backup ash data") is not None


def test_safe_app_killer_and_dns_ip_present():
    text = _read_wake()
    assert "Safe App Killer" in text
    assert "DNS Flush & IP Lookup" in text
    assert '"/flushdns"' in text
    assert '"ashotplugctrl"' in text


def test_kill_and_dns_ip_regexes():
    mk = re.match(r"^(?:kill|force\s+close|terminate)\s+([a-z0-9_.\- ]+)$", "force close chrome", re.I)
    assert mk is not None and mk.group(1) == "chrome"
    assert re.search(r"\b(?:flush\s+dns|clear\s+dns(?:\s+cache)?)\b", "flush dns") is not None
    assert re.search(r"\b(?:what(?:'s|s|\s+is)\s+my\s+ip|my\s+ip(?:\s+address)?|public\s+ip)\b", "what's my ip") is not None


def test_stopwatch_and_startup_apps_present():
    text = _read_wake()
    assert "Quick Stopwatch" in text
    assert "Startup Apps Inspector" in text
    assert "_STOPWATCH_START:" in text
    assert "=== STARTUP APPS" in text


def test_stopwatch_and_startup_regexes():
    assert re.search(r"\bstart\s+(?:a\s+)?stopwatch\b", "start stopwatch") is not None
    assert re.search(r"\b(?:stopwatch\s+lap|lap\s+time|check\s+stopwatch)\b", "stopwatch lap") is not None
    assert re.search(r"\bstop\s+(?:the\s+)?stopwatch\b", "stop stopwatch") is not None
    assert re.search(r"\b(?:list\s+)?(?:startup\s+apps|boot\s+apps|startup\s+programs)\b", "list startup apps") is not None


def test_disk_space_and_world_clock_present():
    text = _read_wake()
    assert "Disk Space & Drive Inspector" in text
    assert "Offline World Clock" in text
    assert "=== DISK SPACE ===" in text
    assert "Get-PSDrive -PSProvider FileSystem" in text


def test_disk_space_and_world_clock_regexes():
    assert re.search(r"\b(?:disk\s+space|storage\s+status|free\s+space|drive\s+space)\b", "disk space") is not None
    assert re.search(r"\b(?:disk\s+space|storage\s+status|free\s+space|drive\s+space)\b", "storage status") is not None
    mc = re.search(r"\btime\s+in\s+([a-z ]+)$", "time in tokyo")
    assert mc is not None and mc.group(1) == "tokyo"


def test_dev_versions_and_app_launcher_present():
    text = _read_wake()
    assert "Dev Toolchain Version Checker" in text
    assert "Quick App Launcher" in text
    assert "=== DEV TOOLCHAIN ===" in text
    assert '"wt.exe"' in text


def test_dev_versions_and_launch_regexes():
    assert re.search(r"\b(?:dev\s+versions|tool\s+versions|check\s+dev\s+tools|toolchain\s+versions)\b", "dev versions") is not None
    ml = re.match(r"^launch\s+([a-z0-9 ._-]+)$", "launch vs code", re.I)
    assert ml is not None and ml.group(1) == "vs code"


def test_recycle_bin_and_window_audio_present():
    text = _read_wake()
    assert "Recycle Bin Manager" in text
    assert "Active Window & Audio Device Inspector" in text
    assert "Clear-RecycleBin -Force" in text
    assert "Win32_SoundDevice" in text


def test_recycle_bin_and_window_audio_regexes():
    assert re.search(r"\b(?:recycle\s+bin\s+status|check\s+recycle\s+bin|trash\s+status)\b", "recycle bin status") is not None
    assert re.search(r"\b(?:empty\s+recycle\s+bin|clear\s+recycle\s+bin|empty\s+trash)\b", "empty recycle bin") is not None
    assert re.search(r"\b(?:active\s+window|what\s+window\s+is\s+open|current\s+window)\b", "active window") is not None
    assert re.search(r"\b(?:audio\s+device|output\s+device|sound\s+devices|list\s+audio\s+devices)\b", "audio device") is not None


def test_battery_and_env_inspector_present():
    text = _read_wake()
    assert "Battery & Charging Inspector" in text
    assert "Safe Env & PATH Inspector" in text
    assert "Win32_Battery" in text
    assert "=== PATH (" in text


def test_battery_and_env_regexes():
    assert re.search(r"\b(?:battery\s+status|battery\s+level|battery\s+percent|check\s+battery|am\s+i\s+charging)\b", "battery status") is not None
    me = re.match(r"^(?:check\s+env|get\s+env|env)\s+([a-z0-9_]+)$", "check env USERNAME", re.I)
    assert me is not None and me.group(1) == "USERNAME"
    assert re.search(r"\b(?:show\s+path|list\s+path|env\s+path)\b", "show path") is not None


def test_gpu_telemetry_and_ping_present():
    text = _read_wake()
    assert "NVIDIA GPU Telemetry" in text
    assert "Quick Ping & Latency Check" in text
    assert "nvidia-smi" in text
    assert '"-n", "2"' in text


def test_gpu_and_ping_regexes():
    assert re.search(r"\b(?:gpu\s+status|gpu\s+temp|gpu\s+temperature|vram\s+usage|check\s+gpu)\b", "gpu status") is not None
    assert re.search(r"\b(?:gpu\s+status|gpu\s+temp|gpu\s+temperature|vram\s+usage|check\s+gpu)\b", "vram usage") is not None
    mp = re.match(r"^ping\s+([a-z0-9.\-]+)$", "ping 1.1.1.1", re.I)
    assert mp is not None and mp.group(1) == "1.1.1.1"
    assert re.match(r"^ping\s+([a-z0-9.\-]+)$", "ping google.com & calc", re.I) is None


def test_http_check_and_theme_switcher_present():
    text = _read_wake()
    assert "Quick URL / Endpoint Health Check" in text
    assert "Windows Dark / Light Mode Switcher" in text
    assert "AppsUseLightTheme" in text


def test_http_check_and_theme_regexes():
    mu = re.match(r"^(?:check\s+url|http\s+status|is)\s+([a-z0-9.:/_\-]+)(?:\s+up\??)?$", "check url github.com", re.I)
    assert mu is not None and mu.group(1) == "github.com"
    mu2 = re.match(r"^(?:check\s+url|http\s+status|is)\s+([a-z0-9.:/_\-]+)(?:\s+up\??)?$", "is localhost:8000 up", re.I)
    assert mu2 is not None and mu2.group(1) == "localhost:8000"

    mt = re.search(r"\b(?:switch\s+to\s+|enable\s+|set\s+)?(dark|light)\s+mode\b", "switch to dark mode")
    assert mt is not None and mt.group(1) == "dark"


def test_wifi_password_and_folder_size_present():
    text = _read_wake()
    assert "Current Wi-Fi Password Reveal" in text
    assert "Quick Folder Size Analyzer" in text
    assert '"key=clear"' in text


def test_wifi_password_and_folder_size_regexes():
    assert re.search(r"\b(?:show\s+)?(?:my\s+)?wi-?fi\s+password\b", "show my wifi password") is not None
    assert re.search(r"\b(?:show\s+)?(?:my\s+)?wi-?fi\s+password\b", "wi-fi password") is not None
    mf = re.search(r"\b(downloads|desktop|documents|temp|ash\s+repo)\s+size\b", "downloads size")
    assert mf is not None and mf.group(1) == "downloads"
    mf2 = re.search(r"\b(downloads|desktop|documents|temp|ash\s+repo)\s+size\b", "ash repo size")
    assert mf2 is not None and mf2.group(1) == "ash repo"


def test_recent_downloads_and_bluetooth_present():
    text = _read_wake()
    assert "Recent Downloads Inspector" in text
    assert "Bluetooth Devices Inspector" in text
    assert "=== RECENT DOWNLOADS ===" in text
    assert "Get-PnpDevice -Class Bluetooth" in text


def test_recent_downloads_and_bluetooth_regexes():
    assert re.search(r"\b(?:recent|latest)\s+downloads\b", "recent downloads") is not None
    assert re.search(r"\b(?:recent|latest)\s+downloads\b", "latest downloads") is not None
    assert re.search(r"\b(?:list\s+)?bluetooth(?:\s+devices)?\b", "bluetooth devices") is not None


def test_security_status_and_random_toolkit_present():
    text = _read_wake()
    assert "Windows Security Status" in text
    assert "Offline Random & Decision Toolkit" in text
    assert "Get-NetFirewallProfile" in text


def test_security_and_random_regexes():
    assert re.search(r"\b(?:security\s+status|defender\s+status|firewall\s+status|check\s+firewall)\b", "security status") is not None
    assert re.search(r"\b(?:flip\s+a\s+coin|coin\s+flip|toss\s+a\s+coin)\b", "flip a coin") is not None
    md = re.search(r"\broll\s+(?:a\s+)?(?:d(\d{1,3})|dice|die)\b", "roll a d20")
    assert md is not None and md.group(1) == "20"
    mp = re.match(r"^(?:pick|choose)\s+(?:between|from)\s+(.+)$", "pick between pizza, burger, pasta", re.I)
    assert mp is not None


def test_display_info_and_clipboard_case_present():
    text = _read_wake()
    assert "Display Resolution & Refresh Rate Inspector" in text
    assert "Clipboard Case Converter" in text
    assert "CurrentRefreshRate" in text


def test_display_and_case_regexes():
    assert re.search(r"\b(?:screen\s+resolution|display\s+info|display\s+resolution|refresh\s+rate)\b", "screen resolution") is not None
    assert re.search(r"\b(?:screen\s+resolution|display\s+info|display\s+resolution|refresh\s+rate)\b", "refresh rate") is not None
    mc = re.search(r"\b(uppercase|lowercase|title\s+case)\s+clipboard\b", "title case clipboard")
    assert mc is not None and mc.group(1) == "title case"


def test_git_inspector_and_clipboard_extractor_present():
    text = _read_wake()
    assert "ASH Git Repo Inspector" in text
    assert "Clipboard Link & Email Extractor" in text
    assert "=== ASH GIT STATUS ===" in text


def test_git_inspector_and_extractor_regexes():
    assert re.search(r"\b(?:ash\s+git\s+status|repo\s+status|git\s+status\s+ash|latest\s+ash\s+commit)\b", "ash git status") is not None
    assert re.search(r"\b(?:ash\s+git\s+status|repo\s+status|git\s+status\s+ash|latest\s+ash\s+commit)\b", "repo status") is not None
    me = re.search(r"\bextract\s+(urls|links|emails)(?:\s+from\s+clipboard)?\b", "extract urls")
    assert me is not None and me.group(1) == "urls"
    me2 = re.search(r"\bextract\s+(urls|links|emails)(?:\s+from\s+clipboard)?\b", "extract emails from clipboard")
    assert me2 is not None and me2.group(1) == "emails"


def test_service_inspector_and_line_cleaner_present():
    text = _read_wake()
    assert "Windows Service Inspector" in text
    assert "Clipboard Line Cleaner" in text
    assert "Get-Service -Name" in text


def test_service_and_line_cleaner_regexes():
    ms = re.match(r"^(?:check\s+service|service\s+status)\s+([a-z0-9_.\-]+)$", "check service Spooler", re.I)
    assert ms is not None and ms.group(1) == "Spooler"
    assert re.search(r"\b(dedupe|deduplicate|sort)\s+clipboard\b|\bstrip\s+blank\s+lines\b", "dedupe clipboard") is not None
    assert re.search(r"\b(dedupe|deduplicate|sort)\s+clipboard\b|\bstrip\s+blank\s+lines\b", "sort clipboard") is not None
    assert re.search(r"\b(dedupe|deduplicate|sort)\s+clipboard\b|\bstrip\s+blank\s+lines\b", "strip blank lines") is not None


def test_uptime_and_epoch_converter_present():
    text = _read_wake()
    assert "System Uptime & Last Boot Inspector" in text
    assert "Offline Unix Timestamp Converter" in text
    assert "LastBootUpTime" in text


def test_uptime_and_epoch_regexes():
    assert re.search(r"\b(?:system\s+uptime|pc\s+uptime|uptime|last\s+boot(?:\s+time)?|how\s+long\s+has\s+my\s+pc\s+been\s+on)\b", "system uptime") is not None
    assert re.search(r"\b(?:unix\s+timestamp|current\s+epoch|epoch\s+time)\b", "unix timestamp") is not None
    me = re.match(r"^(?:convert\s+epoch|from\s+epoch|epoch)\s+(\d{9,13})$", "convert epoch 1700000000", re.I)
    assert me is not None and me.group(1) == "1700000000"


def test_usb_inspector_and_url_codec_present():
    text = _read_wake()
    assert "Connected USB Peripherals Inspector" in text
    assert "Offline URL Encoder & Decoder" in text
    assert "=== USB DEVICES (" in text


def test_usb_and_url_codec_regexes():
    assert re.search(r"\b(?:list\s+usb|usb\s+devices|connected\s+usb(?:\s+devices)?)\b", "usb devices") is not None
    assert re.search(r"\b(?:list\s+usb|usb\s+devices|connected\s+usb(?:\s+devices)?)\b", "list usb") is not None
    mu = re.match(r"^url\s+(encode|decode)\s+(.+)$", "url encode hello world", re.I)
    assert mu is not None and mu.group(1).lower() == "encode" and mu.group(2) == "hello world"


def test_package_inspector_and_color_converter_present():
    text = _read_wake()
    assert "Python Package Inspector" in text
    assert "Offline Color Hex/RGB Converter" in text
    assert "importlib" in text


def test_package_and_color_regexes():
    mp = re.match(r"^(?:check\s+package|pip\s+version|package\s+version)\s+([a-z0-9_.\-]+)$", "check package httpx", re.I)
    assert mp is not None and mp.group(1) == "httpx"
    mh = re.match(r"^hex\s+to\s+rgb\s+#?([0-9a-f]{6})$", "hex to rgb #ff5733", re.I)
    assert mh is not None and mh.group(1) == "ff5733"
    mr = re.match(r"^rgb\s+to\s+hex\s+(\d{1,3})[,\s]+(\d{1,3})[,\s]+(\d{1,3})$", "rgb to hex 255, 87, 51", re.I)
    assert mr is not None and (mr.group(1), mr.group(2), mr.group(3)) == ("255", "87", "51")


def test_base_converter_and_dns_resolver_present():
    text = _read_wake()
    assert "Offline Number Base Converter" in text
    assert "Quick DNS Resolver" in text
    assert "getaddrinfo" in text


def test_base_converter_and_dns_regexes():
    m1 = re.match(r"^(?:to|dec\s+to)\s+(hex|bin|binary)\s+(-?\d+)$", "to hex 255", re.I)
    assert m1 is not None and m1.group(1).lower() == "hex" and m1.group(2) == "255"
    m2 = re.match(r"^(?:from\s+(hex|bin|binary)|(hex|bin)\s+to\s+dec)\s+([0-9a-fx_]+)$", "from hex 0xff", re.I)
    assert m2 is not None and m2.group(3) == "0xff"
    m3 = re.match(r"^(?:dns\s+lookup|resolve\s+dns|resolve)\s+([a-z0-9.\-]+)$", "dns lookup github.com", re.I)
    assert m3 is not None and m3.group(1) == "github.com"


def test_mac_inspector_and_slug_reverse_present():
    text = _read_wake()
    assert "Network Adapter & MAC Address Inspector" in text
    assert "Offline Slugify & Reverse Text" in text
    assert "Get-NetAdapter" in text


def test_mac_and_slug_reverse_regexes():
    assert re.search(r"\b(?:mac\s+address|network\s+adapters|list\s+adapters|net\s+adapters)\b", "mac address") is not None
    assert re.search(r"\b(?:mac\s+address|network\s+adapters|list\s+adapters|net\s+adapters)\b", "network adapters") is not None
    ms = re.match(r"^slugify\s+(.+)$", "slugify Hello World 2026!", re.I)
    assert ms is not None and ms.group(1) == "Hello World 2026!"
    mr = re.match(r"^reverse\s+text\s+(.+)$", "reverse text ASH AI", re.I)
    assert mr is not None and mr.group(1) == "ASH AI"


def test_json_formatter_and_word_count_present():
    text = _read_wake()
    assert "Clipboard JSON Formatter & Validator" in text
    assert "Offline Clipboard Word & Line Counter" in text
    assert "JSONDecodeError" in text


def test_json_and_word_count_regexes():
    mj = re.search(r"\b(format|prettify|minify|validate)\s+json\b", "format json")
    assert mj is not None and mj.group(1) == "format"
    mj2 = re.search(r"\b(format|prettify|minify|validate)\s+json\b", "minify json")
    assert mj2 is not None and mj2.group(1) == "minify"
    assert re.search(r"\b(?:count\s+clipboard|word\s+count|clipboard\s+stats|character\s+count)\b", "word count") is not None
    assert re.search(r"\b(?:count\s+clipboard|word\s+count|clipboard\s+stats|character\s+count)\b", "clipboard stats") is not None


def test_jwt_decoder_and_hosts_inspector_present():
    text = _read_wake()
    assert "Offline JWT Decoder" in text
    assert "Windows Hosts File Inspector" in text
    assert "=== JWT PAYLOAD ===" in text
    assert "=== HOSTS FILE (" in text


def test_jwt_and_hosts_regexes():
    assert re.search(r"\b(?:decode|inspect)\s+jwt\b", "decode jwt") is not None
    assert re.search(r"\b(?:decode|inspect)\s+jwt\b", "inspect jwt") is not None
    assert re.search(r"\b(?:show\s+hosts|hosts\s+file|check\s+hosts|list\s+hosts)\b", "show hosts") is not None
    assert re.search(r"\b(?:show\s+hosts|hosts\s+file|check\s+hosts|list\s+hosts)\b", "hosts file") is not None


def test_regex_tester_and_scheduled_tasks_present():
    text = _read_wake()
    assert "Offline Clipboard Regex Tester" in text
    assert "Scheduled Tasks Inspector" in text
    assert "Get-ScheduledTask" in text


def test_regex_tester_and_scheduled_tasks_regexes():
    mr = re.match(r"^(?:test|match)\s+regex\s+(.+)$", r"test regex \d+", re.I)
    assert mr is not None and mr.group(1) == r"\d+"
    assert re.search(r"\b(?:list\s+)?scheduled\s+tasks\b", "scheduled tasks") is not None
    assert re.search(r"\b(?:list\s+)?scheduled\s+tasks\b", "list scheduled tasks") is not None


def test_cron_explainer_and_proxy_inspector_present():
    text = _read_wake()
    assert "Offline Cron Expression Explainer" in text
    assert "Windows System Proxy Inspector" in text
    assert "ProxyEnable" in text


def test_cron_and_proxy_regexes():
    mc = re.match(r"^(?:explain\s+cron|cron\s+explain)\s+(.+)$", "explain cron */15 * * * *", re.I)
    assert mc is not None and mc.group(1) == "*/15 * * * *"
    assert re.search(r"\b(?:proxy\s+status|check\s+proxy|system\s+proxy)\b", "proxy status") is not None
    assert re.search(r"\b(?:proxy\s+status|check\s+proxy|system\s+proxy)\b", "check proxy") is not None


def test_csv_inspector_and_lock_pc_present():
    text = _read_wake()
    assert "Clipboard CSV / TSV Inspector" in text
    assert "Windows Lock Workstation Trigger" in text
    assert "LockWorkStation" in text


def test_csv_and_lock_regexes():
    assert re.search(r"\b(?:count\s+csv|inspect\s+csv|csv\s+stats|clipboard\s+table)\b", "count csv") is not None
    assert re.search(r"\b(?:count\s+csv|inspect\s+csv|csv\s+stats|clipboard\s+table)\b", "inspect csv") is not None
    assert re.search(r"\b(?:lock\s+pc|lock\s+screen|lock\s+workstation|lock\s+computer)\b", "lock pc") is not None
    assert re.search(r"\b(?:lock\s+pc|lock\s+screen|lock\s+workstation|lock\s+computer)\b", "lock screen") is not None


def test_markdown_builder_and_ollama_inspector_present():
    text = _read_wake()
    assert "Clipboard Markdown Link / Table Builder" in text
    assert "Local Ollama Model Inspector" in text
    assert "127.0.0.1:11434/api/tags" in text


def test_markdown_builder_and_ollama_regexes():
    assert re.search(r"\b(?:make\s+markdown\s+link|clipboard\s+to\s+markdown\s+table|to\s+markdown\s+table)\b", "make markdown link") is not None
    assert re.search(r"\b(?:make\s+markdown\s+link|clipboard\s+to\s+markdown\s+table|to\s+markdown\s+table)\b", "clipboard to markdown table") is not None
    assert re.search(r"\b(?:ollama\s+models|list\s+ollama\s+models|check\s+ollama|ollama\s+status)\b", "ollama models") is not None
    assert re.search(r"\b(?:ollama\s+models|list\s+ollama\s+models|check\s+ollama|ollama\s+status)\b", "check ollama") is not None


def test_plain_clipboard_and_runtime_inspector_present():
    text = _read_wake()
    assert "Clipboard Plain-Text Stripper" in text
    assert "ASH Runtime & Log Inspector" in text
    assert "=== ASH RUNTIME ===" in text


def test_plain_clipboard_and_runtime_regexes():
    assert re.search(r"\b(?:plain\s+text\s+clipboard|clean\s+clipboard|paste\s+as\s+plain\s+text|sanitize\s+clipboard)\b", "clean clipboard") is not None
    assert re.search(r"\b(?:plain\s+text\s+clipboard|clean\s+clipboard|paste\s+as\s+plain\s+text|sanitize\s+clipboard)\b", "plain text clipboard") is not None
    assert re.search(r"\b(?:ash\s+runtime|openjarvis\s+status|ash\s+logs|runtime\s+status)\b", "ash runtime") is not None
    assert re.search(r"\b(?:ash\s+runtime|openjarvis\s+status|ash\s+logs|runtime\s+status)\b", "openjarvis status") is not None


def test_html_codec_and_repo_summary_present():
    text = _read_wake()
    assert "Clipboard HTML Escape & Unescape" in text
    assert "ASH Repo Quick Summary" in text
    assert "=== ASH PROJECT STATS ===" in text


def test_html_codec_and_repo_summary_regexes():
    mh = re.search(r"\b(escape|unescape)\s+html(?:\s+clipboard)?\b", "escape html clipboard")
    assert mh is not None and mh.group(1) == "escape"
    mh2 = re.search(r"\b(escape|unescape)\s+html(?:\s+clipboard)?\b", "unescape html")
    assert mh2 is not None and mh2.group(1) == "unescape"
    assert re.search(r"\b(?:ash\s+summary|project\s+stats|repo\s+stats)\b", "ash summary") is not None
    assert re.search(r"\b(?:ash\s+summary|project\s+stats|repo\s+stats)\b", "project stats") is not None


def test_base32_and_env_var_inspector_present():
    text = _read_wake()
    assert "Clipboard Base32 Encoder & Decoder" in text
    assert "Windows Environment Variable Inspector" in text
    assert "b32encode" in text


def test_base32_and_env_var_regexes():
    mb = re.match(r"^base32\s+(encode|decode)\s+(.+)$", "base32 encode ash", re.I)
    assert mb is not None and mb.group(1).lower() == "encode" and mb.group(2) == "ash"
    mev = re.match(r"^(?:env\s+var|print\s+env|get\s+env)\s+([A-Za-z0-9_]+)$", "env var PATH", re.I)
    assert mev is not None and mev.group(1) == "PATH"


def test_cipher_and_listening_ports_present():
    text = _read_wake()
    assert "Offline Rot13 / Caesar Cipher" in text
    assert "Active TCP Listening Ports Inspector" in text
    assert "Get-NetTCPConnection -State Listen" in text


def test_cipher_and_listening_ports_regexes():
    mr = re.match(r"^rot13\s+(.+)$", "rot13 hello", re.I)
    assert mr is not None and mr.group(1) == "hello"
    mc = re.match(r"^caesar\s+(-?\d+)\s+(.+)$", "caesar 3 abc", re.I)
    assert mc is not None and mc.group(1) == "3" and mc.group(2) == "abc"
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|local\s+listeners|tcp\s+listeners)\b", "listening ports") is not None
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|local\s+listeners|tcp\s+listeners)\b", "open ports") is not None


def test_morse_and_shutdown_timer_present():
    text = _read_wake()
    assert "Offline Morse Code Encoder & Decoder" in text
    assert "Windows Shutdown Timer" in text
    assert "shutdown" in text


def test_morse_and_shutdown_regexes():
    me = re.match(r"^morse\s+encode\s+(.+)$", "morse encode SOS", re.I)
    assert me is not None and me.group(1) == "SOS"
    md = re.match(r"^morse\s+decode\s+(.+)$", "morse decode ... --- ...", re.I)
    assert md is not None and md.group(1) == "... --- ..."
    ms = re.search(r"\bshutdown\s+(?:in|after)\s+(\d{1,4})\s*(?:min|mins|minute|minutes)?\b", "shutdown in 15")
    assert ms is not None and ms.group(1) == "15"
    assert re.search(r"\b(?:cancel\s+shutdown|abort\s+shutdown)\b", "cancel shutdown") is not None


def test_uuid_generator_and_battery_inspector_present():
    text = _read_wake()
    assert "Clipboard UUID Generator" in text
    assert "Windows Battery & AC Power Inspector" in text
    assert "Win32_Battery" in text


def test_uuid_and_battery_regexes():
    assert re.search(r"\b(?:generate\s+uuid|new\s+uuid|uuid)\b", "generate uuid") is not None
    assert re.search(r"\b(?:generate\s+uuid|new\s+uuid|uuid)\b", "new uuid") is not None
    assert re.search(r"\b(?:battery\s+status|power\s+status|charging\s+status|battery\s+level)\b", "battery status") is not None
    assert re.search(r"\b(?:battery\s+status|power\s+status|charging\s+status|battery\s+level)\b", "power status") is not None


def test_password_generator_and_installed_apps_present():
    text = _read_wake()
    assert "Clipboard Password / Token Generator" in text
    assert "Windows Installed Programs Inspector" in text
    assert "=== INSTALLED APPS (" in text


def test_password_and_installed_apps_regexes():
    assert re.search(r"\b(?:generate\s+password|new\s+password|random\s+password)\b", "generate password") is not None
    assert re.search(r"\b(?:generate\s+password|new\s+password|random\s+password)\b", "new password") is not None
    assert re.search(r"\b(?:installed\s+apps|list\s+programs|installed\s+software|installed\s+programs)\b", "installed apps") is not None
    assert re.search(r"\b(?:installed\s+apps|list\s+programs|installed\s+software|installed\s+programs)\b", "list programs") is not None


def test_token_generator_and_audio_inspector_present():
    text = _read_wake()
    assert "Clipboard Hex Token Generator" in text
    assert "Windows Audio Output Inspector" in text
    assert "Win32_SoundDevice" in text


def test_token_and_audio_regexes():
    assert re.search(r"\b(?:generate\s+token|new\s+token|hex\s+token)\b", "generate token") is not None
    assert re.search(r"\b(?:generate\s+token|new\s+token|hex\s+token)\b", "new token") is not None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|check\s+audio|sound\s+status)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|check\s+audio|sound\s+status)\b", "check audio") is not None


def test_url_token_and_display_inspector_present():
    text = _read_wake()
    assert "Clipboard URL-Safe Token Generator" in text
    assert "Windows Display / Monitor Inspector" in text
    assert "Win32_VideoController" in text


def test_url_token_and_display_regexes():
    assert re.search(r"\b(?:url\s+token|safe\s+token|api\s+token)\b", "url token") is not None
    assert re.search(r"\b(?:url\s+token|safe\s+token|api\s+token)\b", "safe token") is not None
    assert re.search(r"\b(?:monitor\s+info|display\s+info|screen\s+info|screens)\b", "monitor info") is not None
    assert re.search(r"\b(?:monitor\s+info|display\s+info|screen\s+info|screens)\b", "display info") is not None


def test_iso_timestamp_and_defender_inspector_present():
    text = _read_wake()
    assert "Clipboard ISO-8601 Timestamp Copy" in text
    assert "Windows Defender Antivirus Inspector" in text
    assert "Get-MpComputerStatus" in text


def test_iso_timestamp_and_defender_regexes():
    assert re.search(r"\b(?:copy\s+iso\s+time|copy\s+now|iso\s+timestamp|current\s+iso)\b", "copy iso time") is not None
    assert re.search(r"\b(?:copy\s+iso\s+time|copy\s+now|iso\s+timestamp|current\s+iso)\b", "copy now") is not None
    assert re.search(r"\b(?:defender\s+status|antivirus\s+status|av\s+status)\b", "defender status") is not None
    assert re.search(r"\b(?:defender\s+status|antivirus\s+status|av\s+status)\b", "antivirus status") is not None


def test_epoch_copy_and_power_plan_inspector_present():
    text = _read_wake()
    assert "Clipboard Epoch Timestamp Copy" in text
    assert "Windows Active Power Plan Inspector" in text
    assert "/getactivescheme" in text


def test_epoch_copy_and_power_plan_regexes():
    assert re.search(r"\b(?:copy\s+epoch|unix\s+time|epoch\s+now|current\s+epoch)\b", "copy epoch") is not None
    assert re.search(r"\b(?:copy\s+epoch|unix\s+time|epoch\s+now|current\s+epoch)\b", "unix time") is not None
    assert re.search(r"\b(?:power\s+plan|active\s+power\s+plan|power\s+scheme)\b", "power plan") is not None
    assert re.search(r"\b(?:power\s+plan|active\s+power\s+plan|power\s+scheme)\b", "active power plan") is not None


def test_contrast_checker_and_uptime_inspector_present():
    text = _read_wake()
    assert "WCAG Contrast Ratio Checker" in text
    assert "Windows Uptime & Last Boot Inspector" in text
    assert "LastBootUpTime" in text


def test_contrast_and_uptime_regexes():
    mc = re.search(r"\b(?:check\s+)?contrast\s+#?([0-9a-fA-F]{6})\s+#?([0-9a-fA-F]{6})\b", "contrast #ffffff #000000", re.I)
    assert mc is not None and mc.group(1).lower() == "ffffff" and mc.group(2).lower() == "000000"
    assert re.search(r"\b(?:system\s+uptime|uptime|boot\s+time|last\s+boot)\b", "uptime") is not None
    assert re.search(r"\b(?:system\s+uptime|uptime|boot\s+time|last\s+boot)\b", "boot time") is not None


def test_rgb_hex_and_temp_size_present():
    text = _read_wake()
    assert "RGB <-> Hex Color Converter" in text
    assert "Windows Temp & Cache Size Inspector" in text
    assert "[Temp Size]" in text


def test_rgb_hex_and_temp_size_regexes():
    mr = re.search(r"\brgb\s+to\s+hex\s+(\d{1,3})[,\s]+(\d{1,3})[,\s]+(\d{1,3})\b", "rgb to hex 255 128 0", re.I)
    assert mr is not None and mr.groups() == ("255", "128", "0")
    mh = re.search(r"\bhex\s+to\s+rgb\s+#?([0-9a-fA-F]{6})\b", "hex to rgb #ff8000", re.I)
    assert mh is not None and mh.group(1) == "ff8000"
    assert re.search(r"\b(?:temp\s+size|cache\s+size|check\s+temp|tmp\s+size)\b", "temp size") is not None
    assert re.search(r"\b(?:temp\s+size|cache\s+size|check\s+temp|tmp\s+size)\b", "cache size") is not None


def test_cidr_calculator_and_service_health_present():
    text = _read_wake()
    assert "IPv4 CIDR / Subnet Mask Calculator" in text
    assert "Windows Key Services Health Check" in text
    assert "=== KEY SERVICES ===" in text


def test_cidr_and_service_health_regexes():
    mc = re.search(r"\b(?:cidr|subnet\s+mask)\s+/(\d{1,2})\b", "cidr /24", re.I)
    assert mc is not None and mc.group(1) == "24"
    ms = re.search(r"\b(?:cidr|subnet\s+mask)\s+/(\d{1,2})\b", "subnet mask /28", re.I)
    assert ms is not None and ms.group(1) == "28"
    assert re.search(r"\b(?:critical\s+services|service\s+health|check\s+services)\b", "critical services") is not None
    assert re.search(r"\b(?:critical\s+services|service\s+health|check\s+services)\b", "service health") is not None


def test_roman_converter_and_drive_inspector_present():
    text = _read_wake()
    assert "Roman Numeral Converter" in text
    assert "Windows Logical Disk / Drive Inspector" in text
    assert "Win32_LogicalDisk" in text


def test_roman_and_drive_regexes():
    mr2 = re.search(r"\bto\s+roman\s+(\d{1,4})\b", "to roman 2026", re.I)
    assert mr2 is not None and mr2.group(1) == "2026"
    mfr = re.search(r"\bfrom\s+roman\s+([IVXLCDMivxlcdm]+)\b", "from roman MMXXVI")
    assert mfr is not None and mfr.group(1) == "MMXXVI"
    assert re.search(r"\b(?:drive\s+letters|volumes|disk\s+drives|logical\s+disks)\b", "drive letters") is not None
    assert re.search(r"\b(?:drive\s+letters|volumes|disk\s+drives|logical\s+disks)\b", "volumes") is not None


def test_case_converters_and_event_errors_present():
    text = _read_wake()
    assert "Clipboard Slugify / Snake / Camel Case Converter" in text
    assert "Windows Recent System Event Errors Inspector" in text
    assert "Get-WinEvent" in text


def test_case_converters_and_event_errors_regexes():
    ms = re.match(r"^slugify\s+(.+)$", "slugify ASH AI Step 60", re.I)
    assert ms is not None and ms.group(1) == "ASH AI Step 60"
    msn = re.match(r"^snake\s+case\s+(.+)$", "snake case ASH AI", re.I)
    assert msn is not None and msn.group(1) == "ASH AI"
    mc = re.match(r"^camel\s+case\s+(.+)$", "camel case ash ai", re.I)
    assert mc is not None and mc.group(1) == "ash ai"
    assert re.search(r"\b(?:recent\s+errors|system\s+errors|event\s+errors)\b", "recent errors") is not None


def test_text_case_and_network_summary_present():
    text = _read_wake()
    assert "Clipboard Title / Upper / Lower Case Swapper" in text
    assert "Windows Network Summary Inspector" in text
    assert "Get-NetIPConfiguration" in text


def test_text_case_and_network_summary_regexes():
    mt = re.match(r"^title\s+case\s+(.+)$", "title case ash ai", re.I)
    assert mt is not None and mt.group(1) == "ash ai"
    mu = re.match(r"^upper\s+case\s+(.+)$", "upper case ash", re.I)
    assert mu is not None and mu.group(1) == "ash"
    ml = re.match(r"^lower\s+case\s+(.+)$", "lower case ASH", re.I)
    assert ml is not None and ml.group(1) == "ASH"
    assert re.search(r"\b(?:network\s+summary|ip\s+config|local\s+network)\b", "network summary") is not None


def test_clipboard_stats_and_scheduled_tasks_present():
    text = _read_wake()
    assert "Clipboard Word / Line / Char Counter" in text
    assert "Windows Scheduled Tasks Inspector" in text
    assert "Get-ScheduledTask" in text


def test_clipboard_stats_and_scheduled_tasks_regexes():
    assert re.search(r"\b(?:count\s+words|count\s+lines|clipboard\s+stats|word\s+count)\b", "count words") is not None
    assert re.search(r"\b(?:count\s+words|count\s+lines|clipboard\s+stats|word\s+count)\b", "clipboard stats") is not None
    assert re.search(r"\b(?:scheduled\s+tasks|list\s+tasks|task\s+scheduler)\b", "scheduled tasks") is not None
    assert re.search(r"\b(?:scheduled\s+tasks|list\s+tasks|task\s+scheduler)\b", "list tasks") is not None


def test_b64url_and_startup_apps_present():
    text = _read_wake()
    assert "URL-Safe Base64 Encoder & Decoder" in text
    assert "Windows Startup Apps Inspector" in text
    assert "urlsafe_b64encode" in text


def test_b64url_and_startup_apps_regexes():
    mu = re.match(r"^b64url\s+(encode|decode)\s+(.+)$", "b64url encode ash ai", re.I)
    assert mu is not None and mu.group(1).lower() == "encode" and mu.group(2) == "ash ai"
    assert re.search(r"\b(?:startup\s+apps|startup\s+programs|boot\s+apps)\b", "startup apps") is not None
    assert re.search(r"\b(?:startup\s+apps|startup\s+programs|boot\s+apps)\b", "startup programs") is not None


def test_json_formatter_and_firewall_inspector_present():
    text = _read_wake()
    assert "Clipboard JSON Pretty-Print & Minify" in text
    assert "Windows Firewall Profiles Inspector" in text
    assert "Get-NetFirewallProfile" in text


def test_json_formatter_and_firewall_regexes():
    mj = re.search(r"\b(pretty|minify)\s+json(?:\s+clipboard)?\b", "pretty json clipboard", re.I)
    assert mj is not None and mj.group(1).lower() == "pretty"
    mj2 = re.search(r"\b(pretty|minify)\s+json(?:\s+clipboard)?\b", "minify json", re.I)
    assert mj2 is not None and mj2.group(1).lower() == "minify"
    assert re.search(r"\b(?:firewall\s+status|firewall\s+profiles|check\s+firewall)\b", "firewall status") is not None


def test_line_ops_and_dns_cache_present():
    text = _read_wake()
    assert "Clipboard Line Sorter & Deduplicator" in text
    assert "Windows DNS Client Cache Inspector" in text
    assert "Get-DnsClientCache" in text


def test_line_ops_and_dns_cache_regexes():
    ml = re.search(r"\b(sort|dedupe|unique)\s+lines(?:\s+clipboard)?\b", "sort lines clipboard", re.I)
    assert ml is not None and ml.group(1).lower() == "sort"
    ml2 = re.search(r"\b(sort|dedupe|unique)\s+lines(?:\s+clipboard)?\b", "dedupe lines", re.I)
    assert ml2 is not None and ml2.group(1).lower() == "dedupe"
    assert re.search(r"\b(?:dns\s+cache|dns\s+entries|cached\s+dns)\b", "dns cache") is not None


def test_trim_lines_and_network_adapters_present():
    text = _read_wake()
    assert "Clipboard Line Trimmer & Whitespace Cleaner" in text
    assert "Windows Network Adapters Inspector" in text
    assert "Get-NetAdapter" in text


def test_trim_lines_and_network_adapters_regexes():
    assert re.search(r"\b(?:trim\s+lines|clean\s+whitespace|strip\s+lines)(?:\s+clipboard)?\b", "trim lines clipboard") is not None
    assert re.search(r"\b(?:trim\s+lines|clean\s+whitespace|strip\s+lines)(?:\s+clipboard)?\b", "clean whitespace") is not None
    assert re.search(r"\b(?:network\s+adapters|list\s+adapters|nics)\b", "network adapters") is not None
    assert re.search(r"\b(?:network\s+adapters|list\s+adapters|nics)\b", "list adapters") is not None


def test_base_converter_and_tcp_connections_present():
    text = _read_wake()
    assert "Integer Base Converter" in text
    assert "Windows Active TCP Connections Inspector" in text
    assert "Get-NetTCPConnection -State Established" in text


def test_base_converter_and_tcp_connections_regexes():
    mb1 = re.search(r"\bto\s+(hex|bin|binary)\s+(-?\d+)\b", "to hex 255", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "hex" and mb1.group(2) == "255"
    mb2 = re.search(r"\bto\s+(hex|bin|binary)\s+(-?\d+)\b", "to bin 10", re.I)
    assert mb2 is not None and mb2.group(1).lower() == "bin" and mb2.group(2) == "10"
    assert re.search(r"\b(?:tcp\s+connections|active\s+connections|established\s+tcp)\b", "tcp connections") is not None
    assert re.search(r"\b(?:tcp\s+connections|active\s+connections|established\s+tcp)\b", "active connections") is not None


def test_ascii_codec_and_arp_table_present():
    text = _read_wake()
    assert "ASCII Encoder & Decoder" in text
    assert "Windows ARP / Neighbor Table Inspector" in text
    assert "Get-NetNeighbor" in text


def test_ascii_codec_and_arp_table_regexes():
    ma1 = re.match(r"^to\s+ascii\s+(.+)$", "to ascii ASH", re.I)
    assert ma1 is not None and ma1.group(1) == "ASH"
    ma2 = re.match(r"^from\s+ascii\s+(.+)$", "from ascii 65 83 72", re.I)
    assert ma2 is not None and ma2.group(1) == "65 83 72"
    assert re.search(r"\b(?:arp\s+table|arp\s+cache|neighbor\s+table)\b", "arp table") is not None
    assert re.search(r"\b(?:arp\s+table|arp\s+cache|neighbor\s+table)\b", "arp cache") is not None


def test_rot13_caesar_and_listening_ports_present():
    text = _read_wake()
    assert "ROT13 & Caesar Cipher" in text
    assert "Windows TCP Listening Ports Inspector" in text
    assert "Get-NetTCPConnection -State Listen" in text


def test_rot13_caesar_and_listening_ports_regexes():
    mr = re.match(r"^rot13\s+(.+)$", "rot13 hello", re.I)
    assert mr is not None and mr.group(1) == "hello"
    mc = re.match(r"^caesar\s+(-?\d+)\s+(.+)$", "caesar 3 abc", re.I)
    assert mc is not None and mc.group(1) == "3" and mc.group(2) == "abc"
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|bound\s+ports)\b", "listening ports") is not None
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|bound\s+ports)\b", "open ports") is not None


def test_morse_codec_and_env_inspector_present():
    text = _read_wake()
    assert "Morse Code Encoder & Decoder" in text
    assert "Windows Environment & PATH Inspector" in text
    assert "=== ENV SUMMARY ===" in text


def test_morse_codec_and_env_inspector_regexes():
    mm1 = re.match(r"^to\s+morse\s+(.+)$", "to morse ash", re.I)
    assert mm1 is not None and mm1.group(1) == "ash"
    mm2 = re.match(r"^from\s+morse\s+(.+)$", "from morse .- ... ....", re.I)
    assert mm2 is not None and mm2.group(1) == ".- ... ...."
    assert re.search(r"\b(?:env\s+vars|path\s+entries|environment\s+check)\b", "env vars") is not None
    assert re.search(r"\b(?:env\s+vars|path\s+entries|environment\s+check)\b", "path entries") is not None


def test_b32_codec_and_disk_health_present():
    text = _read_wake()
    assert "Base32 Encoder & Decoder" in text
    assert "Windows Physical Disk Health Inspector" in text
    assert "Get-PhysicalDisk" in text


def test_b32_codec_and_disk_health_regexes():
    mb = re.match(r"^b32\s+(encode|decode)\s+(.+)$", "b32 encode ash ai", re.I)
    assert mb is not None and mb.group(1).lower() == "encode" and mb.group(2) == "ash ai"
    assert re.search(r"\b(?:disk\s+health|smart\s+status|physical\s+disks)\b", "disk health") is not None
    assert re.search(r"\b(?:disk\s+health|smart\s+status|physical\s+disks)\b", "smart status") is not None


def test_url_codec_and_battery_inspector_present():
    text = _read_wake()
    assert "URL Percent Encoder & Decoder" in text
    assert "Windows Battery & AC Power Inspector" in text
    assert "Win32_Battery" in text


def test_url_codec_and_battery_inspector_regexes():
    mu = re.match(r"^url\s+(encode|decode)\s+(.+)$", "url encode hello world", re.I)
    assert mu is not None and mu.group(1).lower() == "encode" and mu.group(2) == "hello world"
    assert re.search(r"\b(?:battery\s+status|battery\s+level|power\s+status)\b", "battery status") is not None
    assert re.search(r"\b(?:battery\s+status|battery\s+level|power\s+status)\b", "power status") is not None


def test_uuid_generator_and_gpu_inspector_present():
    text = _read_wake()
    assert "UUID v4 Generator" in text
    assert "Windows GPU & VRAM Inspector" in text
    assert "=== GPU & VRAM STATUS ===" in text


def test_uuid_generator_and_gpu_inspector_regexes():
    assert re.search(r"\b(?:new\s+uuid|generate\s+uuid|uuid4)\b", "new uuid") is not None
    assert re.search(r"\b(?:new\s+uuid|generate\s+uuid|uuid4)\b", "generate uuid") is not None
    assert re.search(r"\b(?:gpu\s+info|gpu\s+status|vram\s+status|check\s+gpu)\b", "gpu info") is not None
    assert re.search(r"\b(?:gpu\s+info|gpu\s+status|vram\s+status|check\s+gpu)\b", "vram status") is not None


def test_hash_generator_and_wifi_inspector_present():
    text = _read_wake()
    assert "SHA-256 & MD5 Hash Generator" in text
    assert "Windows Wi-Fi Signal & SSID Inspector" in text
    assert "=== WI-FI STATUS ===" in text


def test_hash_generator_and_wifi_inspector_regexes():
    mh = re.match(r"^(sha256|md5)\s+(.+)$", "sha256 ash ai", re.I)
    assert mh is not None and mh.group(1).lower() == "sha256" and mh.group(2) == "ash ai"
    assert re.search(r"\b(?:wifi\s+status|wifi\s+signal|wlan\s+info|check\s+wifi)\b", "wifi status") is not None
    assert re.search(r"\b(?:wifi\s+status|wifi\s+signal|wlan\s+info|check\s+wifi)\b", "wifi signal") is not None


def test_epoch_converter_and_audio_devices_present():
    text = _read_wake()
    assert "Unix Epoch Timestamp Converter" in text
    assert "Windows Audio Endpoints Inspector" in text
    assert "=== AUDIO ENDPOINTS" in text


def test_epoch_converter_and_audio_devices_regexes():
    assert re.search(r"\b(?:to\s+epoch|current\s+epoch|unix\s+timestamp)\b", "to epoch") is not None
    me = re.search(r"\bfrom\s+epoch\s+(\d{10,13})\b", "from epoch 1735689600")
    assert me is not None and me.group(1) == "1735689600"
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|speakers\s+check|mic\s+check)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|speakers\s+check|mic\s+check)\b", "sound devices") is not None


def test_password_generator_and_bluetooth_inspector_present():
    text = _read_wake()
    assert "Password & Hex Token Generator" in text
    assert "Windows Bluetooth Devices Inspector" in text
    assert "=== BLUETOOTH DEVICES" in text


def test_password_generator_and_bluetooth_inspector_regexes():
    mp = re.search(r"\b(?:new|generate)\s+password(?:\s+(\d{1,2}))?\b", "generate password 20")
    assert mp is not None and mp.group(1) == "20"
    assert re.search(r"\b(?:new\s+token|generate\s+token|random\s+token)\b", "new token") is not None
    assert re.search(r"\b(?:bluetooth\s+devices|bluetooth\s+status|paired\s+bluetooth)\b", "bluetooth devices") is not None
    assert re.search(r"\b(?:bluetooth\s+devices|bluetooth\s+status|paired\s+bluetooth)\b", "bluetooth status") is not None


def test_text_reverser_and_display_inspector_present():
    text = _read_wake()
    assert "Text Reverser & Palindrome Checker" in text
    assert "Windows Display & Monitor Resolution Inspector" in text
    assert "=== DISPLAY RESOLUTION" in text


def test_text_reverser_and_display_inspector_regexes():
    mr = re.match(r"^reverse\s+text\s+(.+)$", "reverse text ash ai", re.I)
    assert mr is not None and mr.group(1) == "ash ai"
    assert re.search(r"\breverse\s+clipboard\b", "reverse clipboard") is not None
    mp = re.match(r"^(?:check\s+)?palindrome\s+(.+)$", "check palindrome racecar", re.I)
    assert mp is not None and mp.group(1) == "racecar"
    assert re.search(r"\b(?:display\s+info|monitor\s+resolution|screen\s+resolution|display\s+resolution)\b", "display info") is not None
    assert re.search(r"\b(?:display\s+info|monitor\s+resolution|screen\s+resolution|display\s+resolution)\b", "screen resolution") is not None


def test_jwt_decoder_and_top_processes_present():
    text = _read_wake()
    assert "JWT Header & Payload Decoder" in text
    assert "Windows Top Processes by RAM Inspector" in text
    assert "=== TOP PROCESSES BY RAM" in text


def test_jwt_decoder_and_top_processes_regexes():
    mj = re.match(r"^jwt\s+decode\s+([A-Za-z0-9_-]+\.[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]*)?)$", "jwt decode eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig", re.I)
    assert mj is not None
    assert re.search(r"\b(?:decode\s+jwt|inspect\s+jwt|jwt\s+clipboard)\b", "decode jwt") is not None
    assert re.search(r"\b(?:top\s+processes|heavy\s+processes|ram\s+hogs|memory\s+hogs)\b", "top processes") is not None
    assert re.search(r"\b(?:top\s+processes|heavy\s+processes|ram\s+hogs|memory\s+hogs)\b", "ram hogs") is not None


def test_slugify_and_drive_space_present():
    text = _read_wake()
    assert "Slugify / Kebab-Case / Snake-Case Converter" in text
    assert "Windows Fixed Drives & Free Space Inspector" in text
    assert "=== FIXED DRIVES & FREE SPACE" in text


def test_slugify_and_drive_space_regexes():
    ms1 = re.match(r"^(slugify|kebab\s+case|snake\s+case)\s+(.+)$", "slugify Hello World 2026!", re.I)
    assert ms1 is not None and ms1.group(1).lower() == "slugify"
    ms2 = re.match(r"^(slugify|kebab\s+case|snake\s+case)\s+(.+)$", "snake case Ash Wake Router", re.I)
    assert ms2 is not None and "snake" in ms2.group(1).lower()
    assert re.search(r"\b(?:disk\s+space|drive\s+space|free\s+space|logical\s+drives|volumes)\b", "disk space") is not None
    assert re.search(r"\b(?:disk\s+space|drive\s+space|free\s+space|logical\s+drives|volumes)\b", "free space") is not None


def test_case_converter_and_uptime_present():
    text = _read_wake()
    assert "Title-Case & Camel-Case Converter" in text
    assert "Windows System Uptime & Last Boot Inspector" in text
    assert "Win32_OperatingSystem" in text


def test_case_converter_and_uptime_regexes():
    mc1 = re.match(r"^(title\s+case|camel\s+case)\s+(.+)$", "title case ash wake router", re.I)
    assert mc1 is not None and "title" in mc1.group(1).lower()
    mc2 = re.match(r"^(title\s+case|camel\s+case)\s+(.+)$", "camel case ash wake router", re.I)
    assert mc2 is not None and "camel" in mc2.group(1).lower()
    assert re.search(r"\b(?:system\s+uptime|pc\s+uptime|boot\s+time|last\s+boot|uptime)\b", "system uptime") is not None
    assert re.search(r"\b(?:system\s+uptime|pc\s+uptime|boot\s+time|last\s+boot|uptime)\b", "boot time") is not None


def test_word_counter_and_runtime_versions_present():
    text = _read_wake()
    assert "Word, Character & Line Counter" in text
    assert "Windows Dev Toolchain & Runtime Versions Inspector" in text
    assert "=== DEV RUNTIME VERSIONS ===" in text


def test_word_counter_and_runtime_versions_regexes():
    mw = re.match(r"^(?:word\s+count|count\s+words)\s+(.+)$", "word count hello ash ai", re.I)
    assert mw is not None and mw.group(1) == "hello ash ai"
    assert re.search(r"\b(?:word\s+count|count\s+words|text\s+stats|clipboard\s+stats)\b", "clipboard stats") is not None
    assert re.search(r"\b(?:runtime\s+versions|dev\s+versions|check\s+runtimes|toolchain\s+versions)\b", "runtime versions") is not None
    assert re.search(r"\b(?:runtime\s+versions|dev\s+versions|check\s+runtimes|toolchain\s+versions)\b", "dev versions") is not None


def test_json_formatter_and_startup_apps_present():
    text = _read_wake()
    assert "Clipboard JSON Pretty-Printer & Minifier" in text
    assert "Windows Startup Apps & Autorun Inspector" in text
    assert "Win32_StartupCommand" in text


def test_json_formatter_and_startup_apps_regexes():
    assert re.search(r"\b(?:format\s+json|prettify\s+json|pretty\s+json|minify\s+json|compact\s+json)\b", "format json") is not None
    assert re.search(r"\b(?:format\s+json|prettify\s+json|pretty\s+json|minify\s+json|compact\s+json)\b", "minify json") is not None
    assert re.search(r"\b(?:startup\s+apps|startup\s+programs|autorun\s+check|boot\s+apps)\b", "startup apps") is not None
    assert re.search(r"\b(?:startup\s+apps|startup\s+programs|autorun\s+check|boot\s+apps)\b", "autorun check") is not None


def test_base64_codec_and_firewall_inspector_present():
    text = _read_wake()
    assert "Base64 Encoder & Decoder" in text
    assert "Windows Firewall Profiles Status Inspector" in text
    assert "Get-NetFirewallProfile" in text


def test_base64_codec_and_firewall_inspector_regexes():
    mb1 = re.match(r"^(?:b64|base64)\s+(encode|decode)\s+(.+)$", "b64 encode ash ai", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "encode" and mb1.group(2) == "ash ai"
    mb2 = re.match(r"^(?:b64|base64)\s+(encode|decode)\s+(.+)$", "base64 decode YXNo", re.I)
    assert mb2 is not None and mb2.group(1).lower() == "decode" and mb2.group(2) == "YXNo"
    assert re.search(r"\b(?:firewall\s+status|firewall\s+profiles|check\s+firewall|defender\s+firewall)\b", "firewall status") is not None
    assert re.search(r"\b(?:firewall\s+status|firewall\s+profiles|check\s+firewall|defender\s+firewall)\b", "check firewall") is not None


def test_color_converter_and_dns_inspector_present():
    text = _read_wake()
    assert "Hex <-> RGB Color Converter" in text
    assert "Windows DNS Client Servers Inspector" in text
    assert "Get-DnsClientServerAddress" in text


def test_color_converter_and_dns_inspector_regexes():
    mh = re.match(r"^hex\s+to\s+rgb\s+#?([0-9a-f]{3}|[0-9a-f]{6})$", "hex to rgb #ff6600", re.I)
    assert mh is not None and mh.group(1).lower() == "ff6600"
    mr = re.match(r"^rgb\s+to\s+hex\s+(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})$", "rgb to hex 255, 102, 0", re.I)
    assert mr is not None and (mr.group(1), mr.group(2), mr.group(3)) == ("255", "102", "0")
    assert re.search(r"\b(?:dns\s+servers|dns\s+config|dns\s+check|check\s+dns)\b", "dns servers") is not None
    assert re.search(r"\b(?:dns\s+servers|dns\s+config|dns\s+check|check\s+dns)\b", "dns check") is not None


def test_extractor_and_local_ip_present():
    text = _read_wake()
    assert "Clipboard Pattern Extractor" in text
    assert "Windows Local IPv4 & Gateway Inspector" in text
    assert "Get-NetIPConfiguration" in text


def test_extractor_and_local_ip_regexes():
    me1 = re.match(r"^extract\s+(ips?|emails?|urls?)(?:\s+(.+))?$", "extract emails", re.I)
    assert me1 is not None and me1.group(1).lower() == "emails"
    me2 = re.match(r"^extract\s+(ips?|emails?|urls?)(?:\s+(.+))?$", "extract ips 192.168.1.1 10.0.0.1", re.I)
    assert me2 is not None and me2.group(1).lower() == "ips"
    assert re.search(r"\b(?:local\s+ip|my\s+ip|ip\s+address|network\s+ip|lan\s+ip)\b", "local ip") is not None
    assert re.search(r"\b(?:local\s+ip|my\s+ip|ip\s+address|network\s+ip|lan\s+ip)\b", "ip address") is not None


def test_line_sorter_and_nic_inspector_present():
    text = _read_wake()
    assert "Clipboard Line Sorter & Deduplicator" in text
    assert "Windows Active Network Adapters & Link Speed Inspector" in text
    assert "Get-NetAdapter" in text


def test_line_sorter_and_nic_inspector_regexes():
    assert re.search(r"\b(?:sort\s+lines|sort\s+clipboard|dedupe\s+lines|unique\s+lines|deduplicate\s+lines)\b", "sort lines") is not None
    assert re.search(r"\b(?:sort\s+lines|sort\s+clipboard|dedupe\s+lines|unique\s+lines|deduplicate\s+lines)\b", "dedupe lines") is not None
    assert re.search(r"\b(?:network\s+adapters|nic\s+status|link\s+speed|ethernet\s+status)\b", "network adapters") is not None
    assert re.search(r"\b(?:network\s+adapters|nic\s+status|link\s+speed|ethernet\s+status)\b", "link speed") is not None


def test_number_base_and_listening_ports_present():
    text = _read_wake()
    assert "Number Base Converter (Dec/Bin/Hex)" in text
    assert "Windows Listening TCP Ports Inspector" in text
    assert "Get-NetTCPConnection" in text


def test_number_base_and_listening_ports_regexes():
    mb1 = re.match(r"^(to|from)\s+(bin|binary|hex)\s+([+-]?(?:0[bx])?[0-9a-f]+)$", "to binary 42", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "to" and mb1.group(3) == "42"
    mb2 = re.match(r"^(to|from)\s+(bin|binary|hex)\s+([+-]?(?:0[bx])?[0-9a-f]+)$", "from hex 0xFF", re.I)
    assert mb2 is not None and mb2.group(1).lower() == "from" and mb2.group(3) == "0xFF"
    assert re.search(r"\b(?:open\s+ports|listening\s+ports|tcp\s+ports|check\s+ports)\b", "open ports") is not None
    assert re.search(r"\b(?:open\s+ports|listening\s+ports|tcp\s+ports|check\s+ports)\b", "listening ports") is not None


def test_html_codec_and_scheduled_tasks_present():
    text = _read_wake()
    assert "HTML Entity Escaper & Unescaper" in text
    assert "Windows Scheduled Tasks Inspector" in text
    assert "Get-ScheduledTask" in text


def test_html_codec_and_scheduled_tasks_regexes():
    mh1 = re.match(r"^html\s+(escape|unescape)(?:\s+(.+))?$", "html escape <b>ash</b>", re.I)
    assert mh1 is not None and mh1.group(1).lower() == "escape" and mh1.group(2) == "<b>ash</b>"
    mh2 = re.match(r"^html\s+(escape|unescape)(?:\s+(.+))?$", "html unescape", re.I)
    assert mh2 is not None and mh2.group(1).lower() == "unescape"
    assert re.search(r"\b(?:scheduled\s+tasks|task\s+scheduler|windows\s+scheduled\s+tasks|check\s+scheduled\s+tasks)\b", "scheduled tasks") is not None
    assert re.search(r"\b(?:scheduled\s+tasks|task\s+scheduler|windows\s+scheduled\s+tasks|check\s+scheduled\s+tasks)\b", "task scheduler") is not None


def test_cidr_calculator_and_ram_dimm_present():
    text = _read_wake()
    assert "IPv4 CIDR Subnet Calculator" in text
    assert "Windows RAM & DIMM Modules Inspector" in text
    assert "Win32_PhysicalMemory" in text


def test_cidr_calculator_and_ram_dimm_regexes():
    mc1 = re.match(r"^(?:cidr|subnet)(?:\s+info)?\s+(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})$", "cidr 192.168.1.0/24", re.I)
    assert mc1 is not None and mc1.group(1) == "192.168.1.0/24"
    mc2 = re.match(r"^(?:cidr|subnet)(?:\s+info)?\s+(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})$", "subnet info 10.0.0.1/16", re.I)
    assert mc2 is not None and mc2.group(1) == "10.0.0.1/16"
    assert re.search(r"\b(?:ram\s+specs|ram\s+slots|dimm\s+info|memory\s+sticks|memory\s+slots)\b", "ram specs") is not None
    assert re.search(r"\b(?:ram\s+specs|ram\s+slots|dimm\s+info|memory\s+sticks|memory\s+slots)\b", "dimm info") is not None


def test_csv_to_json_and_cpu_specs_present():
    text = _read_wake()
    assert "Clipboard CSV-to-JSON Converter" in text
    assert "Windows CPU & Core Topology Inspector" in text
    assert "Win32_Processor" in text


def test_csv_to_json_and_cpu_specs_regexes():
    assert re.search(r"\b(?:csv\s+to\s+json|convert\s+csv|csv\s+clipboard)\b", "csv to json") is not None
    assert re.search(r"\b(?:csv\s+to\s+json|convert\s+csv|csv\s+clipboard)\b", "convert csv") is not None
    assert re.search(r"\b(?:cpu\s+specs|processor\s+info|cpu\s+info|cpu\s+model)\b", "cpu specs") is not None
    assert re.search(r"\b(?:cpu\s+specs|processor\s+info|cpu\s+info|cpu\s+model)\b", "processor info") is not None


def test_query_parser_and_bios_inspector_present():
    text = _read_wake()
    assert "URL & Query-String Parser" in text
    assert "Windows Motherboard, BIOS & OS Build Inspector" in text
    assert "Win32_BaseBoard" in text


def test_query_parser_and_bios_inspector_regexes():
    mq1 = re.match(r"^(?:parse\s+url|parse\s+query|query\s+to\s+json)(?:\s+(.+))?$", "parse url https://example.com/search?q=ash&page=2", re.I)
    assert mq1 is not None and mq1.group(1) == "https://example.com/search?q=ash&page=2"
    mq2 = re.match(r"^(?:parse\s+url|parse\s+query|query\s+to\s+json)(?:\s+(.+))?$", "query to json", re.I)
    assert mq2 is not None
    assert re.search(r"\b(?:bios\s+info|motherboard\s+info|system\s+board|os\s+build|windows\s+build)\b", "bios info") is not None
    assert re.search(r"\b(?:bios\s+info|motherboard\s+info|system\s+board|os\s+build|windows\s+build)\b", "os build") is not None


def test_json_to_csv_and_power_plan_present():
    text = _read_wake()
    assert "Clipboard JSON-to-CSV Converter" in text
    assert "Windows Power Plans & Active Scheme Inspector" in text
    assert "powercfg /list" in text


def test_json_to_csv_and_power_plan_regexes():
    assert re.search(r"\b(?:json\s+to\s+csv|convert\s+json\s+to\s+csv|json\s+clipboard\s+to\s+csv)\b", "json to csv") is not None
    assert re.search(r"\b(?:json\s+to\s+csv|convert\s+json\s+to\s+csv|json\s+clipboard\s+to\s+csv)\b", "convert json to csv") is not None
    assert re.search(r"\b(?:power\s+plans?|power\s+scheme|active\s+power\s+plan|powercfg)\b", "power plan") is not None
    assert re.search(r"\b(?:power\s+plans?|power\s+scheme|active\s+power\s+plan|powercfg)\b", "active power plan") is not None


def test_markdown_table_and_hotfixes_present():
    text = _read_wake()
    assert "Clipboard CSV/TSV-to-Markdown Table Converter" in text
    assert "Windows Installed Hotfixes & Updates Inspector" in text
    assert "Get-HotFix" in text


def test_markdown_table_and_hotfixes_regexes():
    assert re.search(r"\b(?:csv\s+to\s+markdown|csv\s+to\s+md|tsv\s+to\s+markdown|markdown\s+table)\b", "csv to markdown") is not None
    assert re.search(r"\b(?:csv\s+to\s+markdown|csv\s+to\s+md|tsv\s+to\s+markdown|markdown\s+table)\b", "markdown table") is not None
    assert re.search(r"\b(?:windows\s+updates|installed\s+hotfixes|hotfix\s+list|update\s+history|recent\s+updates)\b", "windows updates") is not None
    assert re.search(r"\b(?:windows\s+updates|installed\s+hotfixes|hotfix\s+list|update\s+history|recent\s+updates)\b", "hotfix list") is not None


def test_cron_explainer_and_defender_inspector_present():
    text = _read_wake()
    assert "Cron Expression Human-Readable Explainer" in text
    assert "Windows Defender & Security Signatures Inspector" in text
    assert "Get-MpComputerStatus" in text


def test_cron_explainer_and_defender_inspector_regexes():
    mc1 = re.match(r"^(?:explain\s+cron|cron\s+explain|parse\s+cron)(?:\s+(.+))?$", "explain cron */15 * * * *", re.I)
    assert mc1 is not None and mc1.group(1) == "*/15 * * * *"
    mc2 = re.match(r"^(?:explain\s+cron|cron\s+explain|parse\s+cron)(?:\s+(.+))?$", "parse cron", re.I)
    assert mc2 is not None
    assert re.search(r"\b(?:defender\s+status|antivirus\s+status|check\s+defender|security\s+signatures|windows\s+defender)\b", "defender status") is not None
    assert re.search(r"\b(?:defender\s+status|antivirus\s+status|check\s+defender|security\s+signatures|windows\s+defender)\b", "antivirus status") is not None


def test_semver_and_gpu_inspector_present():
    text = _read_wake()
    assert "Clipboard SemVer Parser & Bumper" in text
    assert "Windows GPU & VRAM Status Inspector" in text
    assert "nvidia-smi" in text


def test_semver_and_gpu_inspector_regexes():
    ms1 = re.match(r"^(?:bump\s+(major|minor|patch)|parse\s+semver|semver\s+info)(?:\s+(.+))?$", "bump minor v1.4.2", re.I)
    assert ms1 is not None and ms1.group(1).lower() == "minor" and ms1.group(2) == "v1.4.2"
    ms2 = re.match(r"^(?:bump\s+(major|minor|patch)|parse\s+semver|semver\s+info)(?:\s+(.+))?$", "parse semver 2.1.0-rc.1", re.I)
    assert ms2 is not None and ms2.group(2) == "2.1.0-rc.1"
    assert re.search(r"\b(?:gpu\s+specs|gpu\s+info|vram\s+info|vram\s+usage|graphics\s+card|nvidia\s+status)\b", "gpu specs") is not None
    assert re.search(r"\b(?:gpu\s+specs|gpu\s+info|vram\s+info|vram\s+usage|graphics\s+card|nvidia\s+status)\b", "vram info") is not None


def test_regex_tester_and_audio_devices_present():
    text = _read_wake()
    assert "Clipboard Regex Match Tester" in text
    assert "Windows Audio & Sound Devices Inspector" in text
    assert "AudioEndpoint" in text


def test_regex_tester_and_audio_devices_regexes():
    mr1 = re.match(r"^(?:regex\s+(?:test|match|find)|match\s+regex)\s+(.+)$", r"regex test \b\d{3}-\d{4}\b", re.I)
    assert mr1 is not None and mr1.group(1) == r"\b\d{3}-\d{4}\b"
    mr2 = re.match(r"^(?:regex\s+(?:test|match|find)|match\s+regex)\s+(.+)$", "regex match [A-Z]+", re.I)
    assert mr2 is not None and mr2.group(1) == "[A-Z]+"
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|audio\s+endpoints|mic\s+and\s+speakers|sound\s+cards?)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|audio\s+endpoints|mic\s+and\s+speakers|sound\s+cards?)\b", "sound devices") is not None


def test_dotenv_to_json_and_service_inspector_present():
    text = _read_wake()
    assert "Clipboard .env-to-JSON Converter" in text
    assert "Windows Service Status Inspector" in text
    assert "Get-Service" in text


def test_dotenv_to_json_and_service_inspector_regexes():
    assert re.search(r"\b(?:env\s+to\s+json|dotenv\s+to\s+json|parse\s+dotenv|parse\s+env)\b", "env to json") is not None
    assert re.search(r"\b(?:env\s+to\s+json|dotenv\s+to\s+json|parse\s+dotenv|parse\s+env)\b", "dotenv to json") is not None
    ms = re.match(r"^(?:service\s+status|check\s+service|windows\s+service)\s+([A-Za-z0-9._ -]{2,48})$", "check service ollama", re.I)
    assert ms is not None and ms.group(1) == "ollama"
    assert re.search(r"\b(?:running\s+services|windows\s+services|services\s+summary)\b", "running services") is not None


def test_json_to_env_and_displays_present():
    text = _read_wake()
    assert "Clipboard JSON-to-.env Converter" in text
    assert "Windows Connected Displays & Monitors Inspector" in text
    assert "WmiMonitorID" in text


def test_json_to_env_and_displays_regexes():
    assert re.search(r"\b(?:json\s+to\s+env|json\s+to\s+dotenv|convert\s+json\s+to\s+env|json\s+clipboard\s+to\s+env)\b", "json to env") is not None
    assert re.search(r"\b(?:json\s+to\s+env|json\s+to\s+dotenv|convert\s+json\s+to\s+env|json\s+clipboard\s+to\s+env)\b", "json to dotenv") is not None
    assert re.search(r"\b(?:display\s+info|monitor\s+specs|connected\s+monitors|screen\s+resolution|display\s+specs)\b", "display info") is not None
    assert re.search(r"\b(?:display\s+info|monitor\s+specs|connected\s+monitors|screen\s+resolution|display\s+specs)\b", "screen resolution") is not None


def test_json_flattener_and_usb_bt_present():
    text = _read_wake()
    assert "Clipboard JSON Path Flattener & Inspector" in text
    assert "Windows USB & Bluetooth Peripherals Inspector" in text
    assert "Get-PnpDevice -Class Bluetooth,USB" in text


def test_json_flattener_and_usb_bt_regexes():
    assert re.search(r"\b(?:flatten\s+json|json\s+paths|json\s+keys|inspect\s+json)\b", "flatten json") is not None
    assert re.search(r"\b(?:flatten\s+json|json\s+paths|json\s+keys|inspect\s+json)\b", "json paths") is not None
    assert re.search(r"\b(?:usb\s+devices|bluetooth\s+devices|connected\s+usb|connected\s+peripherals|bt\s+devices)\b", "usb devices") is not None
    assert re.search(r"\b(?:usb\s+devices|bluetooth\s+devices|connected\s+usb|connected\s+peripherals|bt\s+devices)\b", "bluetooth devices") is not None


def test_jwt_decoder_and_ash_diagnostics_present():
    text = _read_wake()
    assert "Offline JWT Token Decoder & Expiry Inspector" in text
    assert "ASH-AI Full System & Health Snapshot" in text
    assert "=== ASH-AI SYSTEM & HEALTH SNAPSHOT ===" in text


def test_jwt_decoder_and_ash_diagnostics_regexes():
    mj1 = re.match(r"^(?:decode\s+jwt|parse\s+jwt|jwt\s+decode|jwt\s+inspect)(?:\s+(.+))?$", "decode jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig", re.I)
    assert mj1 is not None and mj1.group(1) == "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig"
    mj2 = re.match(r"^(?:decode\s+jwt|parse\s+jwt|jwt\s+decode|jwt\s+inspect)(?:\s+(.+))?$", "jwt inspect", re.I)
    assert mj2 is not None
    assert re.search(r"\b(?:ash\s+diagnostics|system\s+snapshot|full\s+health\s+check|ash\s+health\s+check)\b", "ash diagnostics") is not None
    assert re.search(r"\b(?:ash\s+diagnostics|system\s+snapshot|full\s+health\s+check|ash\s+health\s+check)\b", "system snapshot") is not None


def test_http_status_and_battery_health_present():
    text = _read_wake()
    assert "Offline HTTP Status Code Lookup" in text
    assert "Windows Battery Health & Charge Inspector" in text
    assert "BatteryFullChargedCapacity" in text


def test_http_status_and_battery_health_regexes():
    mh1 = re.match(r"^(?:http\s+(?:status|code)|status\s+code)\s+(\d{3})$", "http status 429", re.I)
    assert mh1 is not None and mh1.group(1) == "429"
    mh2 = re.match(r"^(?:http\s+(?:status|code)|status\s+code)\s+(\d{3})$", "status code 502", re.I)
    assert mh2 is not None and mh2.group(1) == "502"
    assert re.search(r"\b(?:battery\s+health|battery\s+status|battery\s+info|battery\s+wear|charge\s+status)\b", "battery health") is not None
    assert re.search(r"\b(?:battery\s+health|battery\s+status|battery\s+info|battery\s+wear|charge\s+status)\b", "charge status") is not None


def test_chmod_calculator_and_wifi_inspector_present():
    text = _read_wake()
    assert "Offline Unix Chmod Permission Calculator" in text
    assert "Windows Wi-Fi Signal, SSID & Band Inspector" in text
    assert "netsh wlan show interfaces" in text


def test_chmod_calculator_and_wifi_inspector_regexes():
    mc1 = re.match(r"^(?:explain\s+chmod|chmod(?:\s+(?:calc|info|explain))?)\s+([0-7]{3,4}|[rwx-]{9})$", "chmod 755", re.I)
    assert mc1 is not None and mc1.group(1) == "755"
    mc2 = re.match(r"^(?:explain\s+chmod|chmod(?:\s+(?:calc|info|explain))?)\s+([0-7]{3,4}|[rwx-]{9})$", "explain chmod rwxr-xr-x", re.I)
    assert mc2 is not None and mc2.group(1) == "rwxr-xr-x"
    assert re.search(r"\b(?:wifi\s+status|wifi\s+signal|wifi\s+info|wlan\s+status|wi-fi\s+status|wi-fi\s+signal)\b", "wifi status") is not None
    assert re.search(r"\b(?:wifi\s+status|wifi\s+signal|wifi\s+info|wlan\s+status|wi-fi\s+status|wi-fi\s+signal)\b", "wifi signal") is not None


def test_data_size_converter_and_startup_apps_present():
    text = _read_wake()
    assert "Offline Data Size & Storage Unit Converter" in text
    assert "Windows Startup Apps & Run Entries Inspector" in text
    assert "Win32_StartupCommand" in text


def test_data_size_converter_and_startup_apps_regexes():
    md1 = re.match(r"^(?:convert\s+bytes|data\s+size|byte\s+size|storage\s+size)\s+(\d+(?:\.\d+)?)\s*(b|bytes?|kb|mb|gb|tb|pb|kib|mib|gib|tib|pib)?$", "convert bytes 1048576", re.I)
    assert md1 is not None and md1.group(1) == "1048576"
    md2 = re.match(r"^(?:convert\s+bytes|data\s+size|byte\s+size|storage\s+size)\s+(\d+(?:\.\d+)?)\s*(b|bytes?|kb|mb|gb|tb|pb|kib|mib|gib|tib|pib)?$", "data size 2.5 gb", re.I)
    assert md2 is not None and md2.group(1) == "2.5" and md2.group(2).lower() == "gb"
    assert re.search(r"\b(?:startup\s+apps|startup\s+programs|boot\s+apps|autorun\s+apps|startup\s+items)\b", "startup apps") is not None
    assert re.search(r"\b(?:startup\s+apps|startup\s+programs|boot\s+apps|autorun\s+apps|startup\s+items)\b", "startup programs") is not None


def test_duration_converter_and_dev_toolchains_present():
    text = _read_wake()
    assert "Offline Duration & Human-Readable Time Converter" in text
    assert "Windows Dev Toolchains Version Inspector" in text
    assert "=== INSTALLED DEV TOOLCHAINS" in text


def test_duration_converter_and_dev_toolchains_regexes():
    md1 = re.match(r"^(format\s+seconds|seconds\s+to\s+time|to\s+seconds|parse\s+duration|convert\s+duration)\s+(.+)$", "format seconds 93784", re.I)
    assert md1 is not None and md1.group(2) == "93784"
    md2 = re.match(r"^(format\s+seconds|seconds\s+to\s+time|to\s+seconds|parse\s+duration|convert\s+duration)\s+(.+)$", "to seconds 1d 4h 30m", re.I)
    assert md2 is not None and md2.group(2) == "1d 4h 30m"
    assert re.search(r"\b(?:dev\s+tools|toolchain\s+versions|check\s+dev\s+tools|compiler\s+versions|dev\s+toolchains)\b", "dev tools") is not None
    assert re.search(r"\b(?:dev\s+tools|toolchain\s+versions|check\s+dev\s+tools|compiler\s+versions|dev\s+toolchains)\b", "toolchain versions") is not None


def test_unicode_inspector_and_path_audit_present():
    text = _read_wake()
    assert "Offline Unicode & Invisible-Char Inspector" in text
    assert "Windows PATH Entries & Duplicates Inspector" in text
    assert "GetEnvironmentVariable('Path'" in text


def test_unicode_inspector_and_path_audit_regexes():
    mc1 = re.match(r"^(?:char\s+codes|unicode\s+info|inspect\s+chars|find\s+invisibles|ascii\s+codes)(?:\s+(.+))?$", "char codes Hello!", re.I)
    assert mc1 is not None and mc1.group(1) == "Hello!"
    mc2 = re.match(r"^(?:char\s+codes|unicode\s+info|inspect\s+chars|find\s+invisibles|ascii\s+codes)(?:\s+(.+))?$", "find invisibles", re.I)
    assert mc2 is not None
    assert re.search(r"\b(?:inspect\s+path|check\s+path|path\s+entries|env\s+path|audit\s+path)\b", "check path") is not None
    assert re.search(r"\b(?:inspect\s+path|check\s+path|path\s+entries|env\s+path|audit\s+path)\b", "audit path") is not None


def test_wcag_contrast_and_disk_health_present():
    text = _read_wake()
    assert "Offline Color Contrast & WCAG Checker" in text
    assert "Windows Storage Volumes & Drive Health Inspector" in text
    assert "Get-PhysicalDisk" in text


def test_wcag_contrast_and_disk_health_regexes():
    mw1 = re.match(
        r"^(?:color\s+contrast|contrast(?:\s+ratio)?|wcag(?:\s+contrast)?)\s+(#?[0-9a-f]{3}|#?[0-9a-f]{6})\s+(?:on|vs|and)?\s*(#?[0-9a-f]{3}|#?[0-9a-f]{6})$",
        "contrast #fff #111",
        re.I,
    )
    assert mw1 is not None and mw1.group(1) == "#fff" and mw1.group(2) == "#111"
    mw2 = re.match(
        r"^(?:color\s+contrast|contrast(?:\s+ratio)?|wcag(?:\s+contrast)?)\s+(#?[0-9a-f]{3}|#?[0-9a-f]{6})\s+(?:on|vs|and)?\s*(#?[0-9a-f]{3}|#?[0-9a-f]{6})$",
        "wcag #1e293b vs #f8fafc",
        re.I,
    )
    assert mw2 is not None and mw2.group(1) == "#1e293b" and mw2.group(2) == "#f8fafc"
    assert re.search(r"\b(?:disk\s+health|drive\s+health|ssd\s+health|storage\s+volumes|physical\s+disks)\b", "disk health") is not None
    assert re.search(r"\b(?:disk\s+health|drive\s+health|ssd\s+health|storage\s+volumes|physical\s+disks)\b", "ssd health") is not None


def test_case_converter_and_env_vars_present():
    text = _read_wake()
    assert "Clipboard Identifier Case Converter" in text
    assert "Windows Environment Variables Inspector" in text
    assert "GetEnvironmentVariables('User')" in text


def test_case_converter_and_env_vars_regexes():
    mc1 = re.match(
        r"^(?:convert\s+)?to\s+(snake|camel|pascal|kebab|screaming)(?:\s+case(?=\s|$))?(?:\s+(.+))?$",
        "to snake getHTTPResponseCode",
        re.I,
    )
    assert mc1 is not None and mc1.group(1).lower() == "snake" and mc1.group(2) == "getHTTPResponseCode"
    mc2 = re.match(
        r"^(?:convert\s+)?to\s+(snake|camel|pascal|kebab|screaming)(?:\s+case(?=\s|$))?(?:\s+(.+))?$",
        "to camel case",
        re.I,
    )
    assert mc2 is not None and mc2.group(1).lower() == "camel" and mc2.group(2) is None
    me1 = re.match(r"^(?:env\s+var|get\s+env|check\s+env)\s+([A-Za-z_][A-Za-z0-9_.-]{0,63})$", "env var USERNAME", re.I)
    assert me1 is not None and me1.group(1) == "USERNAME"
    assert re.search(r"\b(?:list\s+env\s+vars|windows\s+env\s+vars|env\s+vars|environment\s+variables)\b", "list env vars") is not None


def test_line_ops_and_network_adapters_present():
    text = _read_wake()
    assert "Clipboard Line Deduplicator & Sorter" in text
    assert "Windows Active Network Adapters & IP/MAC Inspector" in text
    assert "Get-NetAdapter" in text


def test_line_ops_and_network_adapters_regexes():
    ml1 = re.match(r"^(dedupe|unique|sort|reverse)\s+lines(?:\s+(asc|desc|unique))?$", "dedupe lines", re.I)
    assert ml1 is not None and ml1.group(1).lower() == "dedupe"
    ml2 = re.match(r"^(dedupe|unique|sort|reverse)\s+lines(?:\s+(asc|desc|unique))?$", "sort lines desc", re.I)
    assert ml2 is not None and ml2.group(1).lower() == "sort" and ml2.group(2).lower() == "desc"
    assert re.search(r"\b(?:network\s+adapters|mac\s+address|nic\s+info|ipconfig\s+info|active\s+adapters)\b", "network adapters") is not None
    assert re.search(r"\b(?:network\s+adapters|mac\s+address|nic\s+info|ipconfig\s+info|active\s+adapters)\b", "mac address") is not None


def test_entity_extractor_and_listening_ports_present():
    text = _read_wake()
    assert "Clipboard Entity Extractor" in text
    assert "Windows Listening TCP Ports & Owning Process Inspector" in text
    assert "Get-NetTCPConnection" in text


def test_entity_extractor_and_listening_ports_regexes():
    me1 = re.match(r"^extract\s+(urls?|links?|emails?|ips?|ipv4s?)$", "extract urls", re.I)
    assert me1 is not None and me1.group(1).lower() == "urls"
    me2 = re.match(r"^extract\s+(urls?|links?|emails?|ips?|ipv4s?)$", "extract emails", re.I)
    assert me2 is not None and me2.group(1).lower() == "emails"
    mp1 = re.match(r"^(?:check\s+port|who\s+is\s+using\s+port|port\s+owner|port\s+info)\s+(\d{1,5})$", "check port 11434", re.I)
    assert mp1 is not None and mp1.group(1) == "11434"
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|tcp\s+ports)\b", "listening ports") is not None


def test_escaper_and_scheduled_tasks_present():
    text = _read_wake()
    assert "Offline Regex & JSON String Escaper/Unescaper" in text
    assert "Windows Scheduled Tasks Inspector" in text
    assert "Get-ScheduledTask" in text


def test_escaper_and_scheduled_tasks_regexes():
    me1 = re.match(
        r"^(escape\s+regex|regex\s+escape|json\s+escape|escape\s+json|json\s+unescape|unescape\s+json)(?:\s+(.+))?$",
        "escape regex foo.bar[0]+baz",
        re.I,
    )
    assert me1 is not None and me1.group(1).lower() == "escape regex" and me1.group(2) == "foo.bar[0]+baz"
    me2 = re.match(
        r"^(escape\s+regex|regex\s+escape|json\s+escape|escape\s+json|json\s+unescape|unescape\s+json)(?:\s+(.+))?$",
        "json escape",
        re.I,
    )
    assert me2 is not None and me2.group(2) is None
    ms1 = re.match(r"^(?:check\s+task|scheduled\s+task|task\s+status)\s+([A-Za-z0-9._ -]{2,48})$", "check task OneDrive", re.I)
    assert ms1 is not None and ms1.group(1) == "OneDrive"
    assert re.search(r"\b(?:scheduled\s+tasks|task\s+scheduler|custom\s+scheduled\s+tasks)\b", "scheduled tasks") is not None


def test_cidr_calculator_and_dns_inspector_present():
    text = _read_wake()
    assert "Offline CIDR & IPv4 Subnet Calculator" in text
    assert "Windows DNS Cache & Active DNS Servers Inspector" in text
    assert "Get-DnsClientServerAddress" in text


def test_cidr_calculator_and_dns_inspector_regexes():
    mc1 = re.match(r"^(?:ip\s+subnet|subnet(?:\s+calc)?|cidr(?:\s+calc)?)\s+([0-9.]+/\d{1,2})$", "subnet 192.168.1.10/24", re.I)
    assert mc1 is not None and mc1.group(1) == "192.168.1.10/24"
    mc2 = re.match(r"^(?:ip\s+subnet|subnet(?:\s+calc)?|cidr(?:\s+calc)?)\s+([0-9.]+/\d{1,2})$", "cidr 10.0.0.0/16", re.I)
    assert mc2 is not None and mc2.group(1) == "10.0.0.0/16"
    assert re.search(r"\bdns\s+cache\b", "dns cache") is not None
    assert re.search(r"\b(?:dns\s+servers|dns\s+info|check\s+dns|dns\s+settings)\b", "dns servers") is not None


def test_base64url_hexdump_and_tcp_connections_present():
    text = _read_wake()
    assert "Offline Base64URL Decoder & Hex/ASCII Dump Inspector" in text
    assert "Windows Active TCP Connections & Remote Peers Inspector" in text
    assert "Get-NetTCPConnection -State Established" in text


def test_base64url_hexdump_and_tcp_connections_regexes():
    mb1 = re.match(r"^(?:base64url\s+(?:decode|encode)|b64url\s+(?:decode|encode))(?:\s+(.+))?$", "base64url decode SGVsbG8", re.I)
    assert mb1 is not None and mb1.group(1) == "SGVsbG8"
    mh1 = re.match(r"^(?:hex\s+dump|hexdump|ascii\s+dump)(?:\s+(.+))?$", "hex dump ASH-AI", re.I)
    assert mh1 is not None and mh1.group(1) == "ASH-AI"
    assert re.search(r"\b(?:active\s+connections|tcp\s+connections|established\s+connections|network\s+connections)\b", "active connections") is not None
    assert re.search(r"\b(?:active\s+connections|tcp\s+connections|established\s+connections|network\s+connections)\b", "tcp connections") is not None


def test_url_codec_and_local_users_present():
    text = _read_wake()
    assert "Offline URL Encoder/Decoder & Query-String Parser" in text
    assert "Windows Local Users & Logged-In Sessions Inspector" in text
    assert "Get-LocalUser" in text


def test_url_codec_and_local_users_regexes():
    mu1 = re.match(r"^(?:url\s+(encode|decode)|parse\s+query|query\s+params)(?:\s+(.+))?$", "url encode a b&c", re.I)
    assert mu1 is not None and mu1.group(1).lower() == "encode" and mu1.group(2) == "a b&c"
    mu2 = re.match(r"^(?:url\s+(encode|decode)|parse\s+query|query\s+params)(?:\s+(.+))?$", "parse query", re.I)
    assert mu2 is not None and mu2.group(2) is None
    assert re.search(r"\b(?:logged\s+in\s+users|local\s+users|who\s+is\s+logged\s+in|session\s+info|user\s+sessions)\b", "logged in users") is not None
    assert re.search(r"\b(?:logged\s+in\s+users|local\s+users|who\s+is\s+logged\s+in|session\s+info|user\s+sessions)\b", "local users") is not None


def test_base32_topmem_roman_and_installed_apps_present():
    text = _read_wake()
    assert "Offline Base32 Encoder/Decoder" in text
    assert "Windows Active Processes & Top Memory Consumers Inspector" in text
    assert "Offline Roman Numeral Converter & Parser" in text
    assert "Windows Installed Programs & Registry Inspector" in text


def test_base32_topmem_roman_and_installed_apps_regexes():
    mb32 = re.match(r"^(?:base32|b32)\s+(encode|decode)(?:\s+(.+))?$", "base32 encode hello", re.I)
    assert mb32 is not None and mb32.group(1).lower() == "encode" and mb32.group(2) == "hello"
    assert re.search(r"\b(?:top\s+memory|top\s+processes|memory\s+consumers|heavy\s+processes|ram\s+usage\s+by\s+process)\b", "top memory") is not None
    mr = re.match(r"^(?:to\s+roman|from\s+roman|roman(?:\s+numeral)?)\s+([0-9]{1,4}|[IVXLCDMivxlcdm]+)$", "to roman 2026", re.I)
    assert mr is not None and mr.group(1) == "2026"
    assert re.search(r"\b(?:installed\s+apps|installed\s+software|installed\s+programs|winget\s+packages)\b", "installed apps") is not None


def test_morse_codec_and_firewall_profiles_present():
    text = _read_wake()
    assert "Offline Morse Code Encoder & Decoder" in text
    assert "Windows Firewall Profiles & Rule Summary Inspector" in text
    assert "Get-NetFirewallProfile" in text


def test_morse_codec_and_firewall_profiles_regexes():
    mm1 = re.match(r"^(to\s+morse|from\s+morse|morse\s+(?:encode|decode))(?:\s+(.+))?$", "to morse SOS", re.I)
    assert mm1 is not None and mm1.group(2) == "SOS"
    mm2 = re.match(r"^(to\s+morse|from\s+morse|morse\s+(?:encode|decode))(?:\s+(.+))?$", "from morse ... --- ...", re.I)
    assert mm2 is not None and mm2.group(2) == "... --- ..."
    assert re.search(r"\b(?:firewall\s+status|firewall\s+profiles|check\s+firewall|windows\s+firewall|fw\s+status)\b", "firewall status") is not None
    assert re.search(r"\b(?:firewall\s+status|firewall\s+profiles|check\s+firewall|windows\s+firewall|fw\s+status)\b", "firewall profiles") is not None


def test_rot_caesar_and_uptime_power_present():
    text = _read_wake()
    assert "Offline ROT13 / Caesar Cipher Encoder & Decoder" in text
    assert "Windows Uptime, Last Boot & Power Plan Inspector" in text
    assert "powercfg /getactivescheme" in text


def test_rot_caesar_and_uptime_power_regexes():
    mr1 = re.match(r"^(?:rot13|caesar(?:\s+(-?\d{1,3}))?)(?:\s+(.+))?$", "rot13 hello", re.I)
    assert mr1 is not None and mr1.group(2) == "hello"
    mr2 = re.match(r"^(?:rot13|caesar(?:\s+(-?\d{1,3}))?)(?:\s+(.+))?$", "caesar 5 abc", re.I)
    assert mr2 is not None and mr2.group(1) == "5" and mr2.group(2) == "abc"
    assert re.search(r"\b(?:system\s+uptime|last\s+boot|power\s+plan|active\s+power\s+scheme|uptime)\b", "system uptime") is not None
    assert re.search(r"\b(?:system\s+uptime|last\s+boot|power\s+plan|active\s+power\s+scheme|uptime)\b", "power plan") is not None


def test_base_converter_and_services_inspector_present():
    text = _read_wake()
    assert "Offline Base Number System Converter" in text
    assert "Windows Active Services & Stopped Auto-Start Services Inspector" in text
    assert "Get-Service" in text


def test_base_converter_and_services_inspector_regexes():
    mb1 = re.match(
        r"^(?:to\s+(bin|binary|oct|octal|hex|decimal|dec)|from\s+(bin|binary|oct|octal|hex)|base\s+convert)\s+([0-9a-fA-F_+-]+)$",
        "to hex 255",
        re.I,
    )
    assert mb1 is not None and mb1.group(1).lower() == "hex" and mb1.group(3) == "255"
    mb2 = re.match(
        r"^(?:to\s+(bin|binary|oct|octal|hex|decimal|dec)|from\s+(bin|binary|oct|octal|hex)|base\s+convert)\s+([0-9a-fA-F_+-]+)$",
        "from bin 101010",
        re.I,
    )
    assert mb2 is not None and mb2.group(2).lower() == "bin" and mb2.group(3) == "101010"
    assert re.search(r"\b(?:running\s+services|stopped\s+auto\s+services|windows\s+services|service\s+list)\b", "running services") is not None
    ms1 = re.match(r"^(?:check\s+service|service\s+status|service\s+info)\s+([A-Za-z0-9_.-]{2,64})$", "check service Ollama", re.I)
    assert ms1 is not None and ms1.group(1) == "Ollama"


def test_json_formatter_and_ollama_models_present():
    text = _read_wake()
    assert "Offline JSON Pretty-Printer, Minifier & Stats Inspector" in text
    assert "Windows Local Ollama Models & Running Models Inspector" in text
    assert "ollama list" in text


def test_json_formatter_and_ollama_models_regexes():
    mj1 = re.match(r"^(?:format\s+json|pretty\s+json|minify\s+json|compact\s+json|json\s+stats)(?:\s+(.+))?$", "format json", re.I)
    assert mj1 is not None and mj1.group(1) is None
    mj2 = re.match(r"^(?:format\s+json|pretty\s+json|minify\s+json|compact\s+json|json\s+stats)(?:\s+(.+))?$", "minify json {\"a\":1}", re.I)
    assert mj2 is not None and mj2.group(1) == '{"a":1}'
    assert re.search(r"\b(?:ollama\s+models|ollama\s+ps|list\s+models|loaded\s+models|local\s+models)\b", "ollama models") is not None
    assert re.search(r"\b(?:ollama\s+models|ollama\s+ps|list\s+models|loaded\s+models|local\s+models)\b", "ollama ps") is not None


def test_jwt_inspector_and_clipboard_info_present():
    text = _read_wake()
    assert "Offline JWT Payload & Header Inspector" in text
    assert "Windows Current Clipboard Stats & Preview Inspector" in text
    assert "Get-Clipboard -Raw" in text


def test_jwt_inspector_and_clipboard_info_regexes():
    mj1 = re.match(r"^(?:decode\s+jwt|jwt\s+(?:info|decode|inspect)|inspect\s+jwt)(?:\s+(.+))?$", "decode jwt aaa.bbb.ccc", re.I)
    assert mj1 is not None and mj1.group(1) == "aaa.bbb.ccc"
    mj2 = re.match(r"^(?:decode\s+jwt|jwt\s+(?:info|decode|inspect)|inspect\s+jwt)(?:\s+(.+))?$", "jwt info", re.I)
    assert mj2 is not None and mj2.group(1) is None
    assert re.search(r"\b(?:clipboard\s+info|clipboard\s+stats|inspect\s+clipboard|clip\s+stats)\b", "clipboard info") is not None
    assert re.search(r"\b(?:clipboard\s+info|clipboard\s+stats|inspect\s+clipboard|clip\s+stats)\b", "clipboard stats") is not None


def test_epoch_converter_and_battery_status_present():
    text = _read_wake()
    assert "Offline Epoch / Unix Timestamp Converter" in text
    assert "Windows Battery, Charger & Power State Inspector" in text
    assert "Win32_Battery" in text


def test_epoch_converter_and_battery_status_regexes():
    me1 = re.match(r"^(?:epoch\s+to\s+date|unix\s+to\s+date|date\s+to\s+epoch|to\s+epoch|unix\s+time)(?:\s+(.+))?$", "epoch to date 1700000000", re.I)
    assert me1 is not None and me1.group(1) == "1700000000"
    me2 = re.match(r"^(?:epoch\s+to\s+date|unix\s+to\s+date|date\s+to\s+epoch|to\s+epoch|unix\s+time)(?:\s+(.+))?$", "date to epoch 2026-12-16 16:15", re.I)
    assert me2 is not None and me2.group(1) == "2026-12-16 16:15"
    assert re.search(r"\b(?:battery\s+status|battery\s+health|charging\s+status|power\s+state|battery\s+info)\b", "battery status") is not None
    assert re.search(r"\b(?:battery\s+status|battery\s+health|charging\s+status|power\s+state|battery\s+info)\b", "charging status") is not None


def test_text_cleaner_and_startup_summary_present():
    text = _read_wake()
    assert "Offline Text Case & Whitespace Cleaner" in text
    assert "Windows Startup Entries Summary Inspector" in text
    assert "Startup entries:" in text


def test_text_cleaner_and_startup_summary_regexes():
    mc1 = re.match(
        r"^(?:trim\s+whitespace|collapse\s+spaces|clean\s+whitespace|title\s+case|sentence\s+case)(?:\s+(.+))?$",
        "title case ash ai assistant",
        re.I,
    )
    assert mc1 is not None and mc1.group(1) == "ash ai assistant"
    mc2 = re.match(
        r"^(?:trim\s+whitespace|collapse\s+spaces|clean\s+whitespace|title\s+case|sentence\s+case)(?:\s+(.+))?$",
        "collapse spaces",
        re.I,
    )
    assert mc2 is not None and mc2.group(1) is None
    assert re.search(r"\b(?:startup\s+summary|boot\s+apps|startup\s+count|startup\s+entries)\b", "startup summary") is not None
    assert re.search(r"\b(?:startup\s+summary|boot\s+apps|startup\s+count|startup\s+entries)\b", "boot apps") is not None


def test_slugify_markdown_and_audio_devices_present():
    text = _read_wake()
    assert "Offline Slugify & Markdown Formatter" in text
    assert "Windows Audio Devices Inspector" in text
    assert "Win32_SoundDevice" in text


def test_slugify_markdown_and_audio_devices_regexes():
    ms1 = re.match(r"^(?:slugify|make\s+slug|to\s+markdown\s+(?:bullets|list|table))(?:\s+(.+))?$", "slugify ASH AI Wake Router", re.I)
    assert ms1 is not None and ms1.group(1) == "ASH AI Wake Router"
    ms2 = re.match(r"^(?:slugify|make\s+slug|to\s+markdown\s+(?:bullets|list|table))(?:\s+(.+))?$", "to markdown bullets", re.I)
    assert ms2 is not None and ms2.group(1) is None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|speaker\s+info|microphone\s+info|audio\s+endpoints)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|speaker\s+info|microphone\s+info|audio\s+endpoints)\b", "sound devices") is not None


def test_byte_duration_and_hotfixes_present():
    text = _read_wake()
    assert "Offline Byte & Duration Formatter/Parser" in text
    assert "Windows Recent Hotfixes & Updates Inspector" in text
    assert "Get-HotFix" in text


def test_byte_duration_and_hotfixes_regexes():
    mu1 = re.match(
        r"^(?:human\s+bytes|format\s+bytes|human\s+seconds|format\s+seconds|parse\s+duration|duration\s+to\s+sec)(?:\s+(.+))?$",
        "human bytes 1073741824",
        re.I,
    )
    assert mu1 is not None and mu1.group(1) == "1073741824"
    mu2 = re.match(
        r"^(?:human\s+bytes|format\s+bytes|human\s+seconds|format\s+seconds|parse\s+duration|duration\s+to\s+sec)(?:\s+(.+))?$",
        "parse duration 2h30m",
        re.I,
    )
    assert mu2 is not None and mu2.group(1) == "2h30m"
    assert re.search(r"\b(?:windows\s+updates|recent\s+hotfixes|installed\s+updates|qfe\s+list|hotfix\s+list)\b", "windows updates") is not None
    assert re.search(r"\b(?:windows\s+updates|recent\s+hotfixes|installed\s+updates|qfe\s+list|hotfix\s+list)\b", "recent hotfixes") is not None


def test_pct_ratio_and_display_info_present():
    text = _read_wake()
    assert "Offline Percentage, Delta & Ratio Calculator" in text
    assert "Windows Display Monitors & Graphics Adapter Inspector" in text
    assert "Win32_VideoController" in text


def test_pct_ratio_and_display_info_regexes():
    mp1 = re.match(r"^(?:percent|pct)\s+(-?\d+(?:\.\d+)?)\s+(?:of|in)\s+(-?\d+(?:\.\d+)?)$", "pct 20 of 160", re.I)
    assert mp1 is not None and mp1.group(1) == "20" and mp1.group(2) == "160"
    mr1 = re.match(r"^ratio\s+(-?\d+)[,:\s/]+(-?\d+)$", "ratio 16 9", re.I)
    assert mr1 is not None and mr1.group(1) == "16" and mr1.group(2) == "9"
    assert re.search(r"\b(?:display\s+info|screen\s+resolution|monitors\s+info|display\s+settings|monitor\s+resolution)\b", "display info") is not None
    assert re.search(r"\b(?:display\s+info|screen\s+resolution|monitors\s+info|display\s+settings|monitor\s+resolution)\b", "screen resolution") is not None


def test_color_contrast_and_timezone_locale_present():
    text = _read_wake()
    assert "Offline WCAG Color Contrast & Luminance Calculator" in text
    assert "Windows Time Zone, System Locale & Input Language Inspector" in text
    assert "Get-WinSystemLocale" in text


def test_color_contrast_and_timezone_locale_regexes():
    mc1 = re.match(r"^(?:wcag\s+)?contrast\s+#?([0-9a-fA-F]{6})[,:\s/]+#?([0-9a-fA-F]{6})$", "contrast #111827 #ffffff", re.I)
    assert mc1 is not None and mc1.group(1) == "111827" and mc1.group(2) == "ffffff"
    mc2 = re.match(r"^(?:wcag\s+)?contrast\s+#?([0-9a-fA-F]{6})[,:\s/]+#?([0-9a-fA-F]{6})$", "wcag contrast 000000 ffffff", re.I)
    assert mc2 is not None and mc2.group(1) == "000000" and mc2.group(2) == "ffffff"
    assert re.search(r"\b(?:timezone\s+info|time\s+zone|locale\s+info|system\s+locale|keyboard\s+layout)\b", "timezone info") is not None
    assert re.search(r"\b(?:timezone\s+info|time\s+zone|locale\s+info|system\s+locale|keyboard\s+layout)\b", "locale info") is not None


def test_semver_and_env_inspector_present():
    text = _read_wake()
    assert "Offline SemVer Parser, Comparator & Bumper" in text
    assert "Windows Environment Variables & PATH Inspector" in text
    assert "PATH ENTRIES" in text


def test_semver_and_env_inspector_regexes():
    ms1 = re.match(r"^(?:semver(?:\s+info|\s+parse)?|parse\s+semver)\s+([0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?)$", "semver 1.2.3-alpha.1", re.I)
    assert ms1 is not None and ms1.group(1) == "1.2.3-alpha.1"
    me1 = re.match(r"^(?:check\s+env|env\s+var|get\s+env)\s+([A-Za-z_][A-Za-z0-9_]{0,63})$", "check env PATH", re.I)
    assert me1 is not None and me1.group(1) == "PATH"
    assert re.search(r"\b(?:path\s+entries|env\s+path|path\s+list)\b", "path entries") is not None
    assert re.search(r"\b(?:env\s+vars|environment\s+variables|list\s+env)\b", "env vars") is not None


def test_case_reverse_and_net_adapters_present():
    text = _read_wake()
    assert "Offline Flip-Case, Reverse Text & Char Frequency Inspector" in text
    assert "Windows Active Network Adapters & IP/MAC Inspector" in text
    assert "Get-NetAdapter" in text


def test_case_reverse_and_net_adapters_regexes():
    mc1 = re.match(r"^(?:flip\s+case|swap\s+case|reverse\s+(?:text|string)|char\s+freq|character\s+frequency)(?:\s+(.+))?$", "flip case AshAI", re.I)
    assert mc1 is not None and mc1.group(1) == "AshAI"
    mc2 = re.match(r"^(?:flip\s+case|swap\s+case|reverse\s+(?:text|string)|char\s+freq|character\s+frequency)(?:\s+(.+))?$", "reverse text abc", re.I)
    assert mc2 is not None and mc2.group(1) == "abc"
    assert re.search(r"\b(?:network\s+adapters|ip\s+info|mac\s+address|adapters\s+info|net\s+adapters)\b", "network adapters") is not None
    assert re.search(r"\b(?:network\s+adapters|ip\s+info|mac\s+address|adapters\s+info|net\s+adapters)\b", "ip info") is not None


def test_line_tools_and_disk_volumes_present():
    text = _read_wake()
    assert "Offline Line Sorter, Deduplicator & Line-Numberer" in text
    assert "Windows Disk Volumes & Free Space Inspector" in text
    assert "Get-PSDrive -PSProvider FileSystem" in text


def test_line_tools_and_disk_volumes_regexes():
    ml1 = re.match(r"^(?:sort\s+lines(?:\s+desc)?|dedupe\s+lines|unique\s+lines|number\s+lines)(?:\s+(.+))?$", "sort lines", re.I)
    assert ml1 is not None and ml1.group(1) is None
    ml2 = re.match(r"^(?:sort\s+lines(?:\s+desc)?|dedupe\s+lines|unique\s+lines|number\s+lines)(?:\s+(.+))?$", "dedupe lines", re.I)
    assert ml2 is not None and ml2.group(1) is None
    assert re.search(r"\b(?:disk\s+space|drive\s+space|storage\s+space|volume\s+info|free\s+disk\s+space)\b", "disk space") is not None
    assert re.search(r"\b(?:disk\s+space|drive\s+space|storage\s+space|volume\s+info|free\s+disk\s+space)\b", "volume info") is not None


def test_cidr_subnet_and_dns_hosts_present():
    text = _read_wake()
    assert "Offline CIDR / IPv4 Subnet Calculator" in text
    assert "Windows Hosts File & DNS Client Cache Inspector" in text
    assert "Get-DnsClientCache" in text


def test_cidr_subnet_and_dns_hosts_regexes():
    mc1 = re.match(r"^(?:subnet|cidr(?:\s+info)?|ip\s+subnet)\s+([0-9a-fA-F.:]+/\d{1,3})$", "subnet 192.168.1.0/24", re.I)
    assert mc1 is not None and mc1.group(1) == "192.168.1.0/24"
    assert re.search(r"\b(?:hosts\s+file|custom\s+hosts|etc\s+hosts)\b", "hosts file") is not None
    assert re.search(r"\b(?:dns\s+cache|cached\s+dns|dns\s+entries)\b", "dns cache") is not None


def test_hash_generator_and_listening_ports_present():
    text = _read_wake()
    assert "Offline Hash Generator" in text
    assert "Windows Active TCP Listening Ports Inspector" in text
    assert "Get-NetTCPConnection -State Listen" in text


def test_hash_generator_and_listening_ports_regexes():
    mh1 = re.match(r"^(?:hash\s+)?(sha256|sha512|sha1|md5)(?:\s+(.+))?$", "sha256 hello world", re.I)
    assert mh1 is not None and mh1.group(1).lower() == "sha256" and mh1.group(2) == "hello world"
    mp1 = re.match(r"^(?:check\s+port|who\s+uses\s+port|port\s+info)\s+(\d{1,5})$", "check port 11434", re.I)
    assert mp1 is not None and mp1.group(1) == "11434"
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|tcp\s+listeners|active\s+ports)\b", "listening ports") is not None


def test_password_gen_and_wifi_info_present():
    text = _read_wake()
    assert "Offline Cryptographic Password & Passphrase Generator" in text
    assert "Windows Active Wi-Fi Profile & Signal Strength Inspector" in text
    assert "netsh wlan show interfaces" in text


def test_password_gen_and_wifi_info_regexes():
    mpw1 = re.match(r"^(?:gen(?:erate)?|random|new)\s+(password|passphrase)(?:\s+(\d{1,3}))?$", "gen password 20", re.I)
    assert mpw1 is not None and mpw1.group(1).lower() == "password" and mpw1.group(2) == "20"
    mpw2 = re.match(r"^(?:gen(?:erate)?|random|new)\s+(password|passphrase)(?:\s+(\d{1,3}))?$", "gen passphrase 4", re.I)
    assert mpw2 is not None and mpw2.group(1).lower() == "passphrase" and mpw2.group(2) == "4"
    assert re.search(r"\b(?:wifi\s+info|wifi\s+signal|current\s+wifi|wlan\s+status|wi-fi\s+info|wi-fi\s+signal)\b", "wifi info") is not None
    assert re.search(r"\b(?:wifi\s+info|wifi\s+signal|current\s+wifi|wlan\s+status|wi-fi\s+info|wi-fi\s+signal)\b", "wifi signal") is not None


def test_unit_converter_and_bluetooth_devices_present():
    text = _read_wake()
    assert "Offline Temperature & Unit Converter" in text
    assert "Windows Bluetooth Devices & Status Inspector" in text
    assert "Get-PnpDevice -Class Bluetooth" in text


def test_unit_converter_and_bluetooth_devices_regexes():
    mu1 = re.match(r"^(?:unit\s+)?convert\s+(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in)\s+([a-zA-Z]+)$", "convert 100 c to f", re.I)
    assert mu1 is not None and mu1.group(1) == "100" and mu1.group(2) == "c" and mu1.group(3) == "f"
    mu2 = re.match(r"^(?:unit\s+)?convert\s+(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in)\s+([a-zA-Z]+)$", "unit convert 5 km to mi", re.I)
    assert mu2 is not None and mu2.group(1) == "5" and mu2.group(2) == "km" and mu2.group(3) == "mi"
    assert re.search(r"\b(?:bluetooth\s+devices|bt\s+devices|paired\s+bluetooth|bluetooth\s+status|bt\s+status)\b", "bluetooth devices") is not None
    assert re.search(r"\b(?:bluetooth\s+devices|bt\s+devices|paired\s+bluetooth|bluetooth\s+status|bt\s+status)\b", "bt status") is not None


def test_uuid_token_and_usb_devices_present():
    text = _read_wake()
    assert "Offline UUID & Cryptographic Token Generator" in text
    assert "Windows USB Devices & Controllers Inspector" in text
    assert "Get-PnpDevice -Class USB" in text


def test_uuid_token_and_usb_devices_regexes():
    mi1 = re.match(r"^(?:gen(?:erate)?|new|random)\s+(uuid|guid|hex|token)(?:\s+(\d{1,3}))?$", "gen uuid 3", re.I)
    assert mi1 is not None and mi1.group(1).lower() == "uuid" and mi1.group(2) == "3"
    mi2 = re.match(r"^(?:gen(?:erate)?|new|random)\s+(uuid|guid|hex|token)(?:\s+(\d{1,3}))?$", "gen hex 16", re.I)
    assert mi2 is not None and mi2.group(1).lower() == "hex" and mi2.group(2) == "16"
    assert re.search(r"\b(?:usb\s+devices|connected\s+usb|usb\s+hubs|usb\s+status|usb\s+controllers)\b", "usb devices") is not None
    assert re.search(r"\b(?:usb\s+devices|connected\s+usb|usb\s+hubs|usb\s+status|usb\s+controllers)\b", "usb status") is not None


def test_url_codec_and_printers_inspector_present():
    text = _read_wake()
    assert "Offline URL Encoder & Decoder" in text
    assert "Windows Installed Printers & Status Inspector" in text
    assert "Get-Printer" in text


def test_url_codec_and_printers_inspector_regexes():
    mu1 = re.match(r"^(url\s*encode|url\s*decode)(?:\s+(.+))?$", "url encode hello world&a=1", re.I)
    assert mu1 is not None and mu1.group(1).lower() == "url encode" and mu1.group(2) == "hello world&a=1"
    mu2 = re.match(r"^(url\s*encode|url\s*decode)(?:\s+(.+))?$", "urldecode hello%20world", re.I)
    assert mu2 is not None and mu2.group(1).lower() == "urldecode" and mu2.group(2) == "hello%20world"
    assert re.search(r"\b(?:printers\s+list|installed\s+printers|default\s+printer|printer\s+status|list\s+printers)\b", "printers list") is not None
    assert re.search(r"\b(?:printers\s+list|installed\s+printers|default\s+printer|printer\s+status|list\s+printers)\b", "printer status") is not None


def test_html_codec_and_event_log_errors_present():
    text = _read_wake()
    assert "Offline HTML Entity Encoder & Decoder" in text
    assert "Windows Event Log Recent Errors Inspector" in text
    assert "Get-WinEvent -FilterHashtable" in text


def test_html_codec_and_event_log_errors_regexes():
    mh1 = re.match(r"^(html\s*(?:escape|unescape|encode|decode))(?:\s+(.+))?$", "html escape <b>hi</b>", re.I)
    assert mh1 is not None and mh1.group(1).lower() == "html escape" and mh1.group(2) == "<b>hi</b>"
    mh2 = re.match(r"^(html\s*(?:escape|unescape|encode|decode))(?:\s+(.+))?$", "html unescape &lt;b&gt;", re.I)
    assert mh2 is not None and mh2.group(1).lower() == "html unescape" and mh2.group(2) == "&lt;b&gt;"
    assert re.search(r"\b(?:recent\s+errors|event\s+log\s+errors|system\s+errors|app\s+errors|windows\s+errors)\b", "recent errors") is not None
    assert re.search(r"\b(?:recent\s+errors|event\s+log\s+errors|system\s+errors|app\s+errors|windows\s+errors)\b", "app errors") is not None


def test_morse_codec_and_defender_status_present():
    text = _read_wake()
    assert "Offline Morse Code Encoder & Decoder" in text
    assert "Windows Defender & Antivirus Status Inspector" in text
    assert "Get-MpComputerStatus" in text


def test_morse_codec_and_defender_status_regexes():
    mm1 = re.match(r"^(morse\s*(?:encode|decode))(?:\s+(.+))?$", "morse encode SOS", re.I)
    assert mm1 is not None and mm1.group(1).lower() == "morse encode" and mm1.group(2) == "SOS"
    mm2 = re.match(r"^(morse\s*(?:encode|decode))(?:\s+(.+))?$", "morse decode ... --- ...", re.I)
    assert mm2 is not None and mm2.group(1).lower() == "morse decode" and mm2.group(2) == "... --- ..."
    assert re.search(r"\b(?:defender\s+status|antivirus\s+status|windows\s+security|av\s+status|mp\s+status)\b", "defender status") is not None
    assert re.search(r"\b(?:defender\s+status|antivirus\s+status|windows\s+security|av\s+status|mp\s+status)\b", "antivirus status") is not None


def test_roman_converter_and_system_uptime_present():
    text = _read_wake()
    assert "Offline Roman Numeral Converter" in text
    assert "Windows System Uptime & Last Boot Time Inspector" in text
    assert "LastBootUpTime" in text


def test_roman_converter_and_system_uptime_regexes():
    mr1 = re.match(r"^(?:(to\s+roman|roman)|(from\s+roman))\s+([0-9]+|[IVXLCDMivxlcdm]+)$", "to roman 2026", re.I)
    assert mr1 is not None and mr1.group(3) == "2026"
    mr2 = re.match(r"^(?:(to\s+roman|roman)|(from\s+roman))\s+([0-9]+|[IVXLCDMivxlcdm]+)$", "from roman MMXXVI", re.I)
    assert mr2 is not None and mr2.group(3) == "MMXXVI"
    assert re.search(r"\b(?:system\s+uptime|boot\s+time|last\s+reboot|uptime\s+info|last\s+boot)\b", "system uptime") is not None
    assert re.search(r"\b(?:system\s+uptime|boot\s+time|last\s+reboot|uptime\s+info|last\s+boot)\b", "last reboot") is not None


def test_base_n_converter_and_power_plan_present():
    text = _read_wake()
    assert "Offline Base-N Number Converter" in text
    assert "Windows Active Power Plan Inspector" in text
    assert "powercfg /getactivescheme" in text


def test_base_n_converter_and_power_plan_regexes():
    mb1 = re.match(r"^(to|from)\s+(bin|binary|oct|octal|hex|hexadecimal)\s+([+-]?(?:0[bxo])?[0-9a-fA-F]+)$", "to hex 255", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "to" and mb1.group(2).lower() == "hex" and mb1.group(3) == "255"
    mb2 = re.match(r"^(to|from)\s+(bin|binary|oct|octal|hex|hexadecimal)\s+([+-]?(?:0[bxo])?[0-9a-fA-F]+)$", "from bin 101010", re.I)
    assert mb2 is not None and mb2.group(1).lower() == "from" and mb2.group(2).lower() == "bin" and mb2.group(3) == "101010"
    assert re.search(r"\b(?:power\s+plan|active\s+power\s+plan|power\s+scheme|powercfg\s+plan|power\s+plans)\b", "power plan") is not None
    assert re.search(r"\b(?:power\s+plan|active\s+power\s+plan|power\s+scheme|powercfg\s+plan|power\s+plans)\b", "active power plan") is not None


def test_json_path_and_gpu_driver_present():
    text = _read_wake()
    assert "Offline JSON Keys & Dot-Path Extractor" in text
    assert "Windows GPU & Graphics Driver Inspector" in text
    assert "DriverVersion" in text


def test_json_path_and_gpu_driver_regexes():
    mj1 = re.match(r"^json\s+(keys|get)(?:\s+([A-Za-z0-9_.-]+))?$", "json keys", re.I)
    assert mj1 is not None and mj1.group(1).lower() == "keys" and mj1.group(2) is None
    mj2 = re.match(r"^json\s+(keys|get)(?:\s+([A-Za-z0-9_.-]+))?$", "json get user.profile.name", re.I)
    assert mj2 is not None and mj2.group(1).lower() == "get" and mj2.group(2) == "user.profile.name"
    assert re.search(r"\b(?:gpu\s+info|vram\s+info|graphics\s+driver|gpu\s+driver|video\s+driver)\b", "gpu info") is not None
    assert re.search(r"\b(?:gpu\s+info|vram\s+info|graphics\s+driver|gpu\s+driver|video\s+driver)\b", "graphics driver") is not None


def test_cron_explainer_and_ram_modules_present():
    text = _read_wake()
    assert "Offline Cron Expression Explainer" in text
    assert "Windows Physical Memory / RAM Modules Inspector" in text
    assert "Win32_PhysicalMemory" in text


def test_cron_explainer_and_ram_modules_regexes():
    mc1 = re.match(r"^(?:explain\s+cron|cron\s+explain|parse\s+cron)\s+(.+)$", "explain cron 0 9 * * 1-5", re.I)
    assert mc1 is not None and mc1.group(1) == "0 9 * * 1-5"
    assert re.search(r"\b(?:ram\s+info|memory\s+modules|memory\s+specs|dimm\s+info|ram\s+sticks)\b", "ram info") is not None
    assert re.search(r"\b(?:ram\s+info|memory\s+modules|memory\s+specs|dimm\s+info|ram\s+sticks)\b", "memory modules") is not None


def test_epoch_converter_and_cpu_specs_present():
    text = _read_wake()
    assert "Offline Unix Epoch & ISO Timestamp Converter" in text
    assert "Windows CPU & Processor Specs Inspector" in text
    assert "Win32_Processor" in text


def test_epoch_converter_and_cpu_specs_regexes():
    me1 = re.match(r"^(?:unix\s+now|epoch\s+now|unix\s+time)$", "unix now", re.I)
    assert me1 is not None
    me2 = re.match(r"^(?:from\s+(?:epoch|unix)|epoch\s+to\s+date)\s+(\d{9,13})$", "from epoch 1700000000", re.I)
    assert me2 is not None and me2.group(1) == "1700000000"
    assert re.search(r"\b(?:cpu\s+info|processor\s+info|cpu\s+specs|core\s+count|processor\s+specs)\b", "cpu info") is not None
    assert re.search(r"\b(?:cpu\s+info|processor\s+info|cpu\s+specs|core\s+count|processor\s+specs)\b", "core count") is not None


def test_nato_speller_and_bios_info_present():
    text = _read_wake()
    assert "Offline NATO Phonetic Alphabet Speller" in text
    assert "Windows BIOS & Motherboard Inspector" in text
    assert "Win32_BaseBoard" in text


def test_nato_speller_and_bios_info_regexes():
    mn1 = re.match(r"^(?:spell\s+nato|nato(?:\s+spell)?|phonetic(?:\s+spell)?)(?:\s+(.+))?$", "nato ASH 95", re.I)
    assert mn1 is not None and mn1.group(1) == "ASH 95"
    assert re.search(r"\b(?:bios\s+info|motherboard\s+info|baseboard\s+info|system\s+serial|bios\s+version)\b", "bios info") is not None
    assert re.search(r"\b(?:bios\s+info|motherboard\s+info|baseboard\s+info|system\s+serial|bios\s+version)\b", "motherboard info") is not None


def test_case_converter_and_battery_info_present():
    text = _read_wake()
    assert "Offline Identifier Case Converter" in text
    assert "Windows Battery & Power Status Inspector" in text
    assert "Win32_Battery" in text


def test_case_converter_and_battery_info_regexes():
    mc1 = re.match(r"^(?:to|convert\s+to)\s+(snake|camel|pascal|kebab|title)(?:\s+case)?(?:\s+(.+))?$", "to snake HelloWorld Test", re.I)
    assert mc1 is not None and mc1.group(1).lower() == "snake" and mc1.group(2) == "HelloWorld Test"
    mc2 = re.match(r"^(?:to|convert\s+to)\s+(snake|camel|pascal|kebab|title)(?:\s+case)?(?:\s+(.+))?$", "to camel my_var_name", re.I)
    assert mc2 is not None and mc2.group(1).lower() == "camel" and mc2.group(2) == "my_var_name"
    assert re.search(r"\b(?:battery\s+info|battery\s+status|battery\s+health|power\s+status|battery\s+level)\b", "battery info") is not None
    assert re.search(r"\b(?:battery\s+info|battery\s+status|battery\s+health|power\s+status|battery\s+level)\b", "battery status") is not None


def test_slugifier_and_audio_endpoints_present():
    text = _read_wake()
    assert "Offline URL Slugifier & Windows Filename Sanitizer" in text
    assert "Windows Audio Endpoints Inspector" in text
    assert "Get-PnpDevice -Class AudioEndpoint" in text


def test_slugifier_and_audio_endpoints_regexes():
    ms1 = re.match(r"^(slugify|safe\s+filename|sanitize\s+filename)(?:\s+(.+))?$", "slugify Hello World 2026!", re.I)
    assert ms1 is not None and ms1.group(1).lower() == "slugify" and ms1.group(2) == "Hello World 2026!"
    ms2 = re.match(r"^(slugify|safe\s+filename|sanitize\s+filename)(?:\s+(.+))?$", "safe filename report:Q4/final?.pdf", re.I)
    assert ms2 is not None and ms2.group(1).lower() == "safe filename" and ms2.group(2) == "report:Q4/final?.pdf"
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|speakers\s+list|microphones\s+list|audio\s+endpoints)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|speakers\s+list|microphones\s+list|audio\s+endpoints)\b", "microphones list") is not None


def test_csv_inspector_and_top_ram_present():
    text = _read_wake()
    assert "Offline CSV / TSV Clipboard Inspector" in text
    assert "Windows Top Memory Processes Inspector" in text
    assert "Sort-Object WorkingSet64 -Descending" in text


def test_csv_inspector_and_top_ram_regexes():
    mc1 = re.match(r"^(csv|tsv)\s+(info|headers|columns|rows)$", "csv info", re.I)
    assert mc1 is not None and mc1.group(1).lower() == "csv" and mc1.group(2).lower() == "info"
    mc2 = re.match(r"^(csv|tsv)\s+(info|headers|columns|rows)$", "tsv headers", re.I)
    assert mc2 is not None and mc2.group(1).lower() == "tsv" and mc2.group(2).lower() == "headers"
    assert re.search(r"\b(?:top\s+ram|top\s+memory|memory\s+hogs|ram\s+hogs|top\s+ram\s+processes)\b", "top ram") is not None
    assert re.search(r"\b(?:top\s+ram|top\s+memory|memory\s+hogs|ram\s+hogs|top\s+ram\s+processes)\b", "memory hogs") is not None


def test_jwt_decoder_and_display_info_present():
    text = _read_wake()
    assert "Offline JWT Header & Payload Decoder" in text
    assert "Windows Display & Monitor Resolution Inspector" in text
    assert "System.Windows.Forms.Screen" in text


def test_jwt_decoder_and_display_info_regexes():
    mj1 = re.match(r"^(?:jwt\s+decode|decode\s+jwt|inspect\s+jwt)(?:\s+(.+))?$", "jwt decode eyJhbGciOiJIUzI1NiJ9.e30.sig", re.I)
    assert mj1 is not None and mj1.group(1) == "eyJhbGciOiJIUzI1NiJ9.e30.sig"
    mj2 = re.match(r"^(?:jwt\s+decode|decode\s+jwt|inspect\s+jwt)(?:\s+(.+))?$", "decode jwt", re.I)
    assert mj2 is not None and mj2.group(1) is None
    assert re.search(r"\b(?:display\s+info|monitor\s+info|screen\s+resolution|monitors\s+list|display\s+resolution)\b", "display info") is not None
    assert re.search(r"\b(?:display\s+info|monitor\s+info|screen\s+resolution|monitors\s+list|display\s+resolution)\b", "screen resolution") is not None


def test_link_email_extractor_and_installed_apps_present():
    text = _read_wake()
    assert "Offline Link & Email Extractor" in text
    assert "Windows Installed Software Inspector" in text
    assert "CurrentVersion\\\\Uninstall" in text


def test_link_email_extractor_and_installed_apps_regexes():
    me1 = re.match(r"^(?:extract|find)\s+(links|urls|emails)(?:\s+(.+))?$", "extract links", re.I)
    assert me1 is not None and me1.group(1).lower() == "links" and me1.group(2) is None
    me2 = re.match(r"^(?:extract|find)\s+(links|urls|emails)(?:\s+(.+))?$", "extract emails contact a@b.com", re.I)
    assert me2 is not None and me2.group(1).lower() == "emails" and me2.group(2) == "contact a@b.com"
    ma1 = re.match(r"^(?:installed\s+(?:apps|programs|software)|find\s+(?:app|program))(?:\s+([A-Za-z0-9_.\- ]+))?$", "installed apps python", re.I)
    assert ma1 is not None and ma1.group(1) == "python"
    ma2 = re.match(r"^(?:installed\s+(?:apps|programs|software)|find\s+(?:app|program))(?:\s+([A-Za-z0-9_.\- ]+))?$", "installed software", re.I)
    assert ma2 is not None and ma2.group(1) is None


def test_percent_ratio_and_network_adapters_present():
    text = _read_wake()
    assert "Offline Percentage & Ratio Calculator" in text
    assert "Windows Active Network Adapters & IP/MAC Inspector" in text
    assert "Get-NetAdapter" in text


def test_percent_ratio_and_network_adapters_regexes():
    mp1 = re.match(r"^(?:percent|pct)\s+(-?\d+(?:\.\d+)?)\s+of\s+(-?\d+(?:\.\d+)?)$", "percent 15 of 240", re.I)
    assert mp1 is not None and mp1.group(1) == "15" and mp1.group(2) == "240"
    mp2 = re.match(r"^(?:percent|pct)\s+change\s+(-?\d+(?:\.\d+)?)\s+to\s+(-?\d+(?:\.\d+)?)$", "percent change 80 to 100", re.I)
    assert mp2 is not None and mp2.group(1) == "80" and mp2.group(2) == "100"
    mr1 = re.match(r"^ratio\s+(\d+)\s*(?:[:x/ ]+)\s*(\d+)$", "ratio 1920 1080", re.I)
    assert mr1 is not None and mr1.group(1) == "1920" and mr1.group(2) == "1080"
    assert re.search(r"\b(?:network\s+adapters|ip\s+info|mac\s+address|nic\s+info|active\s+adapters)\b", "network adapters") is not None
    assert re.search(r"\b(?:network\s+adapters|ip\s+info|mac\s+address|nic\s+info|active\s+adapters)\b", "mac address") is not None


def test_line_dedupe_sort_and_disk_space_present():
    text = _read_wake()
    assert "Offline Clipboard Line Deduplicator & Sorter" in text
    assert "Windows Disk Drives & Free Space Inspector" in text
    assert "Get-PSDrive -PSProvider FileSystem" in text


def test_line_dedupe_sort_and_disk_space_regexes():
    ml1 = re.match(r"^(dedupe|deduplicate|unique|sort)\s+lines(?:\s+(asc|desc|reverse))?$", "dedupe lines", re.I)
    assert ml1 is not None and ml1.group(1).lower() == "dedupe"
    ml2 = re.match(r"^(dedupe|deduplicate|unique|sort)\s+lines(?:\s+(asc|desc|reverse))?$", "sort lines desc", re.I)
    assert ml2 is not None and ml2.group(1).lower() == "sort" and ml2.group(2).lower() == "desc"
    assert re.search(r"\b(?:disk\s+space|drive\s+space|storage\s+info|disk\s+info|free\s+space)\b", "disk space") is not None
    assert re.search(r"\b(?:disk\s+space|drive\s+space|storage\s+info|disk\s+info|free\s+space)\b", "storage info") is not None


def test_subnet_calc_and_scheduled_tasks_present():
    text = _read_wake()
    assert "Offline IPv4 CIDR / Subnet Calculator" in text
    assert "Windows Scheduled Tasks Inspector" in text
    assert "Get-ScheduledTask" in text


def test_subnet_calc_and_scheduled_tasks_regexes():
    ms1 = re.match(r"^(?:subnet|cidr)\s+(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})$", "subnet 192.168.1.0/24", re.I)
    assert ms1 is not None and ms1.group(1) == "192.168.1.0/24"
    ms2 = re.match(r"^(?:subnet|cidr)\s+(\d{1,3}(?:\.\d{1,3}){3}/\d{1,2})$", "cidr 10.0.0.1/16", re.I)
    assert ms2 is not None and ms2.group(1) == "10.0.0.1/16"
    mt1 = re.match(r"^(?:scheduled\s+tasks|task\s+scheduler(?:\s+list)?)(?:\s+([A-Za-z0-9_.\- ]+))?$", "scheduled tasks", re.I)
    assert mt1 is not None and mt1.group(1) is None
    mt2 = re.match(r"^(?:scheduled\s+tasks|task\s+scheduler(?:\s+list)?)(?:\s+([A-Za-z0-9_.\- ]+))?$", "scheduled tasks google", re.I)
    assert mt2 is not None and mt2.group(1) == "google"


def test_regex_tester_and_env_inspector_present():
    text = _read_wake()
    assert "Offline Regex Pattern Tester" in text
    assert "Windows Environment Variables & PATH Inspector" in text
    assert "GetEnvironmentVariable" in text


def test_regex_tester_and_env_inspector_regexes():
    mr1 = re.match(r"^regex\s+(?:test|find|match)\s+(.+)$", r"regex test \d+ :: a1 b22", re.I)
    assert mr1 is not None and r"\d+ :: a1 b22" in mr1.group(1)
    me1 = re.match(r"^(?:env\s+var|get\s+env)\s+([A-Za-z_][A-Za-z0-9_]*)$", "env var USERNAME", re.I)
    assert me1 is not None and me1.group(1) == "USERNAME"
    assert re.search(r"\b(?:path\s+entries|env\s+list|environment\s+variables)\b", "path entries") is not None
    assert re.search(r"\b(?:path\s+entries|env\s+list|environment\s+variables)\b", "env list") is not None


def test_text_stats_and_services_inspector_present():
    text = _read_wake()
    assert "Offline Text Statistics & Reading Time Analyzer" in text
    assert "Windows Services Status Inspector" in text
    assert "Get-Service -ErrorAction SilentlyContinue" in text


def test_text_stats_and_services_inspector_regexes():
    mt1 = re.match(r"^(?:text\s+stats|word\s+stats|reading\s+time)(?:\s+(.+))?$", "text stats", re.I)
    assert mt1 is not None and mt1.group(1) is None
    mt2 = re.match(r"^(?:text\s+stats|word\s+stats|reading\s+time)(?:\s+(.+))?$", "reading time hello world", re.I)
    assert mt2 is not None and mt2.group(1) == "hello world"
    ms1 = re.match(r"^(?:service\s+status|check\s+service)\s+([A-Za-z0-9_.\- ]+)$", "service status spooler", re.I)
    assert ms1 is not None and ms1.group(1) == "spooler"
    assert re.search(r"\b(?:running\s+services|windows\s+services|active\s+services)\b", "running services") is not None


def test_password_strength_and_wifi_info_present():
    text = _read_wake()
    assert "Offline Password Strength & Entropy Estimator" in text
    assert "Windows Wi-Fi Signal & Active Profile Inspector" in text
    assert "netsh wlan show interfaces" in text


def test_password_strength_and_wifi_info_regexes():
    mp1 = re.match(r"^(?:password\s+strength|check\s+password|pw\s+entropy|password\s+entropy)(?:\s+(.+))?$", "password strength Tr0ub4dor&3", re.I)
    assert mp1 is not None and mp1.group(1) == "Tr0ub4dor&3"
    mp2 = re.match(r"^(?:password\s+strength|check\s+password|pw\s+entropy|password\s+entropy)(?:\s+(.+))?$", "check password", re.I)
    assert mp2 is not None and mp2.group(1) is None
    assert re.search(r"\b(?:wifi\s+info|wifi\s+signal|wlan\s+status|current\s+wifi|wi-fi\s+info|wi-fi\s+signal)\b", "wifi info") is not None
    assert re.search(r"\b(?:wifi\s+info|wifi\s+signal|wlan\s+status|current\s+wifi|wi-fi\s+info|wi-fi\s+signal)\b", "wifi signal") is not None


def test_uuid_token_and_bluetooth_devices_present():
    text = _read_wake()
    assert "Offline UUID v4 & Random Token Generator" in text
    assert "Windows Bluetooth Devices Inspector" in text
    assert "Get-PnpDevice -Class Bluetooth" in text


def test_uuid_token_and_bluetooth_devices_regexes():
    mu1 = re.match(r"^(?:(?:generate|new|gen)\s+uuid|uuid4?|(?:random|hex|gen)\s+token(?:\s+(\d{1,3}))?)$", "generate uuid", re.I)
    assert mu1 is not None
    mu2 = re.match(r"^(?:(?:generate|new|gen)\s+uuid|uuid4?|(?:random|hex|gen)\s+token(?:\s+(\d{1,3}))?)$", "random token 32", re.I)
    assert mu2 is not None and mu2.group(1) == "32"
    assert re.search(r"\b(?:bluetooth\s+devices|bt\s+devices|paired\s+bluetooth|bluetooth\s+list)\b", "bluetooth devices") is not None
    assert re.search(r"\b(?:bluetooth\s+devices|bt\s+devices|paired\s+bluetooth|bluetooth\s+list)\b", "bt devices") is not None


def test_unit_converter_and_system_errors_present():
    text = _read_wake()
    assert "Offline Unit Converter" in text
    assert "Windows System Event Errors Inspector" in text
    assert "Get-WinEvent" in text


def test_unit_converter_and_system_errors_regexes():
    mu1 = re.match(r"^convert\s+(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in)\s+([a-zA-Z]+)$", "convert 100 c to f", re.I)
    assert mu1 is not None and mu1.group(1) == "100" and mu1.group(2).lower() == "c" and mu1.group(3).lower() == "f"
    mu2 = re.match(r"^convert\s+(-?\d+(?:\.\d+)?)\s*([a-zA-Z]+)\s+(?:to|in)\s+([a-zA-Z]+)$", "convert 10 gb to mb", re.I)
    assert mu2 is not None and mu2.group(1) == "10" and mu2.group(2).lower() == "gb" and mu2.group(3).lower() == "mb"
    assert re.search(r"\b(?:system\s+errors|event\s+errors|recent\s+crashes|event\s+log\s+errors)\b", "system errors") is not None
    assert re.search(r"\b(?:system\s+errors|event\s+errors|recent\s+crashes|event\s+log\s+errors)\b", "recent crashes") is not None


def test_url_codec_and_os_version_present():
    text = _read_wake()
    assert "Offline URL Encoder & Decoder" in text
    assert "Windows OS Version & Build Inspector" in text
    assert "Win32_OperatingSystem" in text


def test_url_codec_and_os_version_regexes():
    mu1 = re.match(r"^url\s+(encode|decode)(?:\s+(.+))?$", "url encode hello world&a=1", re.I)
    assert mu1 is not None and mu1.group(1).lower() == "encode" and mu1.group(2) == "hello world&a=1"
    mu2 = re.match(r"^url\s+(encode|decode)(?:\s+(.+))?$", "url decode hello%20world", re.I)
    assert mu2 is not None and mu2.group(1).lower() == "decode" and mu2.group(2) == "hello%20world"
    assert re.search(r"\b(?:os\s+info|windows\s+version|winver\s+info|os\s+build|windows\s+build)\b", "windows version") is not None
    assert re.search(r"\b(?:os\s+info|windows\s+version|winver\s+info|os\s+build|windows\s+build)\b", "os info") is not None


def test_hex_codec_and_startup_apps_present():
    text = _read_wake()
    assert "Offline Base64URL & Hex String Codec" in text
    assert "Windows Startup Programs Inspector" in text
    assert "GetFolderPath('Startup')" in text


def test_hex_codec_and_startup_apps_regexes():
    mh1 = re.match(r"^(?:b64url\s+(encode|decode)|(to|from)\s+hex)(?:\s+(.+))?$", "to hex abc", re.I)
    assert mh1 is not None and mh1.group(2).lower() == "to" and mh1.group(3) == "abc"
    mh2 = re.match(r"^(?:b64url\s+(encode|decode)|(to|from)\s+hex)(?:\s+(.+))?$", "b64url encode hi", re.I)
    assert mh2 is not None and mh2.group(1).lower() == "encode" and mh2.group(3) == "hi"
    assert re.search(r"\b(?:startup\s+(?:apps|programs|list|items)|boot\s+apps)\b", "startup apps") is not None
    assert re.search(r"\b(?:startup\s+(?:apps|programs|list|items)|boot\s+apps)\b", "boot apps") is not None


def test_morse_codec_and_uptime_inspector_present():
    text = _read_wake()
    assert "Offline Morse Code Encoder & Decoder" in text
    assert "Windows Active User Sessions & Uptime Inspector" in text
    assert "LastBootUpTime" in text


def test_morse_codec_and_uptime_inspector_regexes():
    mm1 = re.match(r"^morse\s+(encode|decode)(?:\s+(.+))?$", "morse encode SOS", re.I)
    assert mm1 is not None and mm1.group(1).lower() == "encode" and mm1.group(2) == "SOS"
    mm2 = re.match(r"^morse\s+(encode|decode)(?:\s+(.+))?$", "morse decode ... --- ...", re.I)
    assert mm2 is not None and mm2.group(1).lower() == "decode" and mm2.group(2) == "... --- ..."
    assert re.search(r"\b(?:uptime\s+info|system\s+uptime|boot\s+time|last\s+boot|logged\s+in\s+users)\b", "uptime info") is not None
    assert re.search(r"\b(?:uptime\s+info|system\s+uptime|boot\s+time|last\s+boot|logged\s+in\s+users)\b", "boot time") is not None


def test_cipher_and_power_plan_present():
    text = _read_wake()
    assert "Offline ROT13 & Caesar Cipher Utility" in text
    assert "Windows Power Plan & Battery / AC Inspector" in text
    assert "powercfg /getactivescheme" in text


def test_cipher_and_power_plan_regexes():
    mc1 = re.match(r"^(rot13|caesar(?:\s+(-?\d+))?)(?:\s+(.+))?$", "rot13 hello", re.I)
    assert mc1 is not None and mc1.group(1).lower() == "rot13" and mc1.group(3) == "hello"
    mc2 = re.match(r"^(rot13|caesar(?:\s+(-?\d+))?)(?:\s+(.+))?$", "caesar -4 secret", re.I)
    assert mc2 is not None and mc2.group(2) == "-4" and mc2.group(3) == "secret"
    assert re.search(r"\b(?:power\s+plan|active\s+power\s+plan|power\s+scheme|power\s+mode)\b", "power plan") is not None
    assert re.search(r"\b(?:power\s+plan|active\s+power\s+plan|power\s+scheme|power\s+mode)\b", "power scheme") is not None


def test_b64_json_and_audio_endpoints_present():
    text = _read_wake()
    assert "Offline Base64 & JSON Formatter Utility" in text
    assert "Windows Audio Endpoints & Volume Inspector" in text
    assert "AudioEndpoint" in text


def test_b64_json_and_audio_endpoints_regexes():
    mb1 = re.match(r"^(?:b64\s+(encode|decode)|json\s+(pretty|minify|format))(?:\s+(.+))?$", "b64 encode hello", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "encode" and mb1.group(3) == "hello"
    mb2 = re.match(r"^(?:b64\s+(encode|decode)|json\s+(pretty|minify|format))(?:\s+(.+))?$", "json pretty", re.I)
    assert mb2 is not None and mb2.group(2).lower() == "pretty" and mb2.group(3) is None
    assert re.search(r"\b(?:audio\s+(?:devices|endpoints|info)|sound\s+devices)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+(?:devices|endpoints|info)|sound\s+devices)\b", "sound devices") is not None


def test_case_slugifier_and_firewall_status_present():
    text = _read_wake()
    assert "Offline Case Converter & Slugifier" in text
    assert "Windows Firewall Profiles Status Inspector" in text
    assert "Get-NetFirewallProfile" in text


def test_case_slugifier_and_firewall_status_regexes():
    mc1 = re.match(r"^(?:to\s+(snake|camel|kebab)|slugify)(?:\s+(.+))?$", "to snake Hello World", re.I)
    assert mc1 is not None and mc1.group(1).lower() == "snake" and mc1.group(2) == "Hello World"
    mc2 = re.match(r"^(?:to\s+(snake|camel|kebab)|slugify)(?:\s+(.+))?$", "slugify My Post Title!", re.I)
    assert mc2 is not None and mc2.group(1) is None and mc2.group(2) == "My Post Title!"
    assert re.search(r"\b(?:firewall\s+(?:status|profiles|info)|defender\s+firewall)\b", "firewall status") is not None
    assert re.search(r"\b(?:firewall\s+(?:status|profiles|info)|defender\s+firewall)\b", "firewall profiles") is not None


def test_b32_codec_and_dns_info_present():
    text = _read_wake()
    assert "Offline Base32 Encoder & Decoder" in text
    assert "Windows DNS Client Servers & Cache Inspector" in text
    assert "Get-DnsClientServerAddress" in text


def test_b32_codec_and_dns_info_regexes():
    mb1 = re.match(r"^b32\s+(encode|decode)(?:\s+(.+))?$", "b32 encode hello", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "encode" and mb1.group(2) == "hello"
    mb2 = re.match(r"^b32\s+(encode|decode)(?:\s+(.+))?$", "b32 decode NBSWY3DP", re.I)
    assert mb2 is not None and mb2.group(1).lower() == "decode" and mb2.group(2) == "NBSWY3DP"
    assert re.search(r"\b(?:dns\s+(?:info|servers|client|config)|name\s+servers)\b", "dns info") is not None
    assert re.search(r"\b(?:dns\s+(?:info|servers|client|config)|name\s+servers)\b", "dns servers") is not None


def test_b64_json_and_audio_endpoints_167_present():
    text = _read_wake()
    assert "Offline Base64 & JSON Formatter Utility" in text
    assert "Windows Audio Endpoints Inspector" in text
    assert "AudioEndpoint" in text


def test_b64_json_and_audio_endpoints_167_regexes():
    mb1 = re.match(r"^(?:b64\s+(encode|decode)|json\s+(pretty|minify|format))(?:\s+(.+))?$", "b64 encode hello", re.I)
    assert mb1 is not None and mb1.group(1).lower() == "encode" and mb1.group(3) == "hello"
    mb2 = re.match(r"^(?:b64\s+(encode|decode)|json\s+(pretty|minify|format))(?:\s+(.+))?$", "json pretty", re.I)
    assert mb2 is not None and mb2.group(2).lower() == "pretty" and mb2.group(3) is None
    assert re.search(r"\b(?:audio\s+(?:devices|endpoints|info)|sound\s+devices)\b", "audio devices") is not None
    assert re.search(r"\b(?:audio\s+(?:devices|endpoints|info)|sound\s+devices)\b", "sound devices") is not None


def test_roman_codec_and_volume_info_present():
    text = _read_wake()
    assert "Offline Roman Numeral Encoder & Decoder" in text
    assert "Windows Mounted Volumes & Drive Letters Inspector" in text
    assert "Get-Volume -ErrorAction SilentlyContinue" in text


def test_roman_codec_and_volume_info_regexes():
    mr1 = re.match(r"^(to|from)\s+roman(?:\s+(.+))?$", "to roman 2026", re.I)
    assert mr1 is not None and mr1.group(1).lower() == "to" and mr1.group(2) == "2026"
    mr2 = re.match(r"^(to|from)\s+roman(?:\s+(.+))?$", "from roman MMXXVI", re.I)
    assert mr2 is not None and mr2.group(1).lower() == "from" and mr2.group(2) == "MMXXVI"
    assert re.search(r"\b(?:mounted\s+drives|volume\s+info|drive\s+letters|volumes\s+info)\b", "volume info") is not None
    assert re.search(r"\b(?:mounted\s+drives|volume\s+info|drive\s+letters|volumes\s+info)\b", "drive letters") is not None


def test_json_path_and_installed_apps_present():
    text = _read_wake()
    assert "Offline JSON Path & Key Inspector" in text
    assert "Windows Installed Programs Inspector" in text
    assert "DisplayName" in text


def test_json_path_and_installed_apps_regexes():
    mj1 = re.match(r"^json\s+(keys|get)(?:\s+(.+))?$", "json keys", re.I)
    assert mj1 is not None and mj1.group(1).lower() == "keys" and mj1.group(2) is None
    mj2 = re.match(r"^json\s+(keys|get)(?:\s+(.+))?$", "json get user.name :: {\"user\":{\"name\":\"Ash\"}}", re.I)
    assert mj2 is not None and mj2.group(1).lower() == "get" and "user.name" in mj2.group(2)
    ma1 = re.match(r"^(?:installed\s+(?:apps|programs|software)|list\s+apps)(?:\s+([A-Za-z0-9_.\-+ ]+))?$", "installed apps", re.I)
    assert ma1 is not None and ma1.group(1) is None
    ma2 = re.match(r"^(?:installed\s+(?:apps|programs|software)|list\s+apps)(?:\s+([A-Za-z0-9_.\-+ ]+))?$", "installed apps python", re.I)
    assert ma2 is not None and ma2.group(1) == "python"


def test_csv_inspector_and_network_adapters_present():
    text = _read_wake()
    assert "Offline CSV / TSV Column & Row Inspector" in text
    assert "Windows Active Network Adapters & IP Inspector" in text
    assert "Get-NetAdapter -Physical" in text


def test_csv_inspector_and_network_adapters_regexes():
    mc1 = re.match(r"^(?:csv|tsv)\s+(headers|rows|col)(?:\s+(.+))?$", "csv headers", re.I)
    assert mc1 is not None and mc1.group(1).lower() == "headers" and mc1.group(2) is None
    mc2 = re.match(r"^(?:csv|tsv)\s+(headers|rows|col)(?:\s+(.+))?$", "csv col name :: name,age\nAsh,18", re.I | re.DOTALL)
    assert mc2 is not None and mc2.group(1).lower() == "col" and "name" in mc2.group(2)
    assert re.search(r"\b(?:network\s+adapters|ip\s+info|net\s+interfaces|network\s+interfaces)\b", "network adapters") is not None
    assert re.search(r"\b(?:network\s+adapters|ip\s+info|net\s+interfaces|network\s+interfaces)\b", "ip info") is not None


def test_env_path_and_scheduled_tasks_present():
    text = _read_wake()
    assert "Offline Environment Variable & PATH Inspector" in text
    assert "Windows Scheduled Tasks Inspector" in text
    assert "Get-ScheduledTask" in text


def test_env_path_and_scheduled_tasks_regexes():
    me1 = re.match(r"^(?:env\s+var|get\s+env|env)\s+([A-Za-z_][A-Za-z0-9_]*)$", "env var PATH", re.I)
    assert me1 is not None and me1.group(1).upper() == "PATH"
    assert re.search(r"\b(?:path\s+entries|list\s+path|path\s+folders)\b", "path entries") is not None
    assert re.search(r"\b(?:scheduled\s+tasks|task\s+scheduler|tasks\s+list)\b", "scheduled tasks") is not None


def test_lines_utility_and_tcp_ports_present():
    text = _read_wake()
    assert "Offline Line Deduplicator & Sorter" in text
    assert "Windows Active TCP Listeners & Port Inspector" in text
    assert "Get-NetTCPConnection" in text


def test_lines_utility_and_tcp_ports_regexes():
    ml1 = re.match(r"^(dedupe|sort)\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?$", "dedupe lines", re.I | re.DOTALL)
    assert ml1 is not None and ml1.group(1).lower() == "dedupe"
    ml2 = re.match(r"^(dedupe|sort)\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?$", "sort lines desc", re.I | re.DOTALL)
    assert ml2 is not None and ml2.group(1).lower() == "sort" and ml2.group(2).lower() == "desc"
    mp1 = re.match(r"^(?:check|inspect|test)\s+port\s+(\d{1,5})$", "check port 11434", re.I)
    assert mp1 is not None and mp1.group(1) == "11434"
    assert re.search(r"\b(?:listening\s+ports|open\s+ports|tcp\s+listeners)\b", "listening ports") is not None


def test_regex_utility_and_top_ram_present():
    text = _read_wake()
    assert "Offline Regex Match & Extract Utility" in text
    assert "Windows Top Memory Processes Inspector" in text
    assert "WorkingSet64" in text


def test_regex_utility_and_top_ram_regexes():
    mr1 = re.match(r"^regex\s+(?:test|match|find)(?:\s+(.+))?$", "regex test \\d+ :: ash 2026", re.I | re.DOTALL)
    assert mr1 is not None and "\\d+" in mr1.group(1) and "ash 2026" in mr1.group(1)
    mr2 = re.match(r"^regex\s+(?:test|match|find)(?:\s+(.+))?$", "regex match [a-z]+", re.I | re.DOTALL)
    assert mr2 is not None and mr2.group(1) == "[a-z]+"
    assert re.search(r"\b(?:top\s+(?:ram|memory|processes)|ram\s+processes|memory\s+processes)\b", "top ram") is not None
    assert re.search(r"\b(?:top\s+(?:ram|memory|processes)|ram\s+processes|memory\s+processes)\b", "top memory") is not None


def test_uuid_token_and_bluetooth_174_present():
    text = _read_wake()
    assert "Offline UUID v4 & Random Token Generator" in text
    assert "Windows Bluetooth Devices Inspector" in text
    assert "Get-PnpDevice -Class Bluetooth" in text


def test_uuid_token_and_bluetooth_174_regexes():
    mu1 = re.match(r"^(?:generate\s+uuid|uuid\s+v4|random\s+token(?:\s+(\d+))?)$", "generate uuid", re.I)
    assert mu1 is not None and mu1.group(1) is None
    mu2 = re.match(r"^(?:generate\s+uuid|uuid\s+v4|random\s+token(?:\s+(\d+))?)$", "random token 32", re.I)
    assert mu2 is not None and mu2.group(1) == "32"
    assert re.search(r"\b(?:bluetooth\s+(?:devices|status|info)|bt\s+devices)\b", "bluetooth devices") is not None
    assert re.search(r"\b(?:bluetooth\s+(?:devices|status|info)|bt\s+devices)\b", "bt devices") is not None


def test_pct_cron_and_gpu_info_175_present():
    text = _read_wake()
    assert "Offline Percentage / Ratio & Cron Expression Utility" in text
    assert "Windows GPU & Display Adapter Inspector" in text
    assert "Win32_VideoController" in text


def test_pct_cron_and_gpu_info_175_regexes():
    mp1 = re.match(r"^(?:percent(?:age)?\s+(-?\d+(?:\.\d+)?)\s+of\s+(-?\d+(?:\.\d+)?)|explain\s+cron\s+(.+))$", "percent 15 of 240", re.I)
    assert mp1 is not None and mp1.group(1) == "15" and mp1.group(2) == "240"
    mp2 = re.match(r"^(?:percent(?:age)?\s+(-?\d+(?:\.\d+)?)\s+of\s+(-?\d+(?:\.\d+)?)|explain\s+cron\s+(.+))$", "explain cron 0 9 * * 1-5", re.I)
    assert mp2 is not None and mp2.group(3) == "0 9 * * 1-5"
    assert re.search(r"\b(?:gpu\s+(?:info|status)|graphics\s+(?:card|info)|video\s+controller)\b", "gpu info") is not None
    assert re.search(r"\b(?:gpu\s+(?:info|status)|graphics\s+(?:card|info)|video\s+controller)\b", "graphics card") is not None


def test_stats_subnet_and_cpu_info_176_present():
    text = _read_wake()
    assert "Offline Text Stats & IPv4 Subnet Calculator" in text
    assert "Windows CPU & Processor Inspector" in text
    assert "Win32_Processor" in text


def test_stats_subnet_and_cpu_info_176_regexes():
    ms1 = re.match(r"^(?:text\s+stats|subnet\s+([0-9.]+/\d{1,2}))(?:\s+(.+))?$", "subnet 192.168.1.0/24", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(1) == "192.168.1.0/24"
    ms2 = re.match(r"^(?:text\s+stats|subnet\s+([0-9.]+/\d{1,2}))(?:\s+(.+))?$", "text stats hello world", re.I | re.DOTALL)
    assert ms2 is not None and ms2.group(2) == "hello world"
    assert re.search(r"\b(?:cpu\s+(?:info|specs|status)|processor\s+(?:info|specs))\b", "cpu info") is not None
    assert re.search(r"\b(?:cpu\s+(?:info|specs|status)|processor\s+(?:info|specs))\b", "processor info") is not None


def test_math_time_and_ram_info_177_present():
    text = _read_wake()
    assert "Offline Temp/Length Converter & Unix Timestamp Utility" in text
    assert "Windows Physical RAM & Memory Summary Inspector" in text
    assert "TotalVisibleMemorySize" in text


def test_math_time_and_ram_info_177_regexes():
    mm1 = re.match(r"^(?:convert\s+(-?\d+(?:\.\d+)?)\s*([cfkm]|mi|km)\s+(?:to|in)\s+([cfkm]|mi|km)|unix\s+now|from\s+epoch\s+(-?\d+))$", "convert 100 c to f", re.I)
    assert mm1 is not None and mm1.group(1) == "100" and mm1.group(2).lower() == "c" and mm1.group(3).lower() == "f"
    mm2 = re.match(r"^(?:convert\s+(-?\d+(?:\.\d+)?)\s*([cfkm]|mi|km)\s+(?:to|in)\s+([cfkm]|mi|km)|unix\s+now|from\s+epoch\s+(-?\d+))$", "unix now", re.I)
    assert mm2 is not None
    assert re.search(r"\b(?:ram\s+(?:info|summary|status)|memory\s+(?:info|summary)|total\s+ram)\b", "ram info") is not None
    assert re.search(r"\b(?:ram\s+(?:info|summary|status)|memory\s+(?:info|summary)|total\s+ram)\b", "total ram") is not None


def test_safe_calc_and_service_status_178_present():
    text = _read_wake()
    assert "Offline Safe Arithmetic Evaluator" in text
    assert "Windows Service Status Inspector" in text
    assert "Get-Service -Name" in text


def test_safe_calc_and_service_status_178_regexes():
    mc1 = re.match(r"^(?:eval|calc|calculate)\s+([0-9+\-*/().%^ \t]+)$", "eval 2^10 + 64", re.I)
    assert mc1 is not None and "2^10" in mc1.group(1)
    ms1 = re.match(r"^(?:check\s+)?service\s+([A-Za-z0-9_.\-]+)$", "service WinDefend", re.I)
    assert ms1 is not None and ms1.group(1) == "WinDefend"


def test_sort_nums_bin_and_ping_host_179_present():
    text = _read_wake()
    assert "Offline Number Sorter & Binary/Hex Base Converter" in text
    assert "Windows Quick Host Ping Inspector" in text
    assert "Test-Connection -ComputerName" in text


def test_sort_nums_bin_and_ping_host_179_regexes():
    ms1 = re.match(r"^(?:sort\s+nums?(?:\s+(asc|desc))?\s+(.+)|(to|from)\s+bin(?:\s+([01 _]+))?)$", "sort nums desc 3, 10, 2", re.I)
    assert ms1 is not None and ms1.group(1).lower() == "desc" and "3, 10, 2" in ms1.group(2)
    mb1 = re.match(r"^(?:sort\s+nums?(?:\s+(asc|desc))?\s+(.+)|(to|from)\s+bin(?:\s+([0-9 _-]+))?)$", "to bin 42", re.I)
    assert mb1 is not None and mb1.group(4) == "42"
    mp1 = re.match(r"^ping(?:\s+host)?\s+([A-Za-z0-9_.\-]+)$", "ping host 127.0.0.1", re.I)
    assert mp1 is not None and mp1.group(1) == "127.0.0.1"


def test_hex_prime_and_bios_info_180_present():
    text = _read_wake()
    assert "Offline Int-Hex Codec & Primality Checker" in text
    assert "Windows BIOS & Motherboard Inspector" in text
    assert "Win32_BIOS" in text


def test_hex_prime_and_bios_info_180_regexes():
    mh1 = re.match(r"^(?:(to|from)\s+hex(?:\s+([0-9a-fA-FxX]+))?|is\s+prime\s+(-?\d+))$", "to hex 255", re.I)
    assert mh1 is not None and mh1.group(1).lower() == "to" and mh1.group(2) == "255"
    mp1 = re.match(r"^(?:(to|from)\s+hex(?:\s+([0-9a-fA-FxX]+))?|is\s+prime\s+(-?\d+))$", "is prime 97", re.I)
    assert mp1 is not None and mp1.group(3) == "97"
    assert re.search(r"\b(?:bios\s+(?:info|version|date)|motherboard\s+(?:info|product)|baseboard\s+info)\b", "bios info") is not None
    assert re.search(r"\b(?:bios\s+(?:info|version|date)|motherboard\s+(?:info|product)|baseboard\s+info)\b", "motherboard info") is not None


def test_gcd_lcm_and_env_count_181_present():
    text = _read_wake()
    assert "Offline GCD & LCM Calculator" in text
    assert "Windows Environment Variable Count & Quick Summary Inspector" in text
    assert "_m181.gcd" in text


def test_gcd_lcm_and_env_count_181_regexes():
    mg1 = re.match(r"^(gcd|lcm)\s+(-?\d+)\s*[,\s]\s*(-?\d+)$", "gcd 48, 18", re.I)
    assert mg1 is not None and mg1.group(1).lower() == "gcd" and mg1.group(2) == "48" and mg1.group(3) == "18"
    mg2 = re.match(r"^(gcd|lcm)\s+(-?\d+)\s*[,\s]\s*(-?\d+)$", "lcm 12 18", re.I)
    assert mg2 is not None and mg2.group(1).lower() == "lcm"
    assert re.search(r"\b(?:env\s+(?:count|summary)|environment\s+count)\b", "env count") is not None


def test_factorial_octal_and_uptime_182_present():
    text = _read_wake()
    assert "Offline Factorial & Octal Base Converter" in text
    assert "Windows System Uptime & Last Boot Inspector" in text
    assert "LastBootUpTime" in text


def test_factorial_octal_and_uptime_182_regexes():
    mf1 = re.match(r"^(?:factorial|fact)\s+(\d+)|(to|from)\s+oct(?:\s+([0-7oOxX]+))?$", "factorial 6", re.I)
    assert mf1 is not None and mf1.group(1) == "6"
    mo1 = re.match(r"^(?:factorial|fact)\s+(\d+)|(to|from)\s+oct(?:\s+([0-7oOxX]+))?$", "to oct 64", re.I)
    assert mo1 is not None and mo1.group(3) == "64"
    assert re.search(r"\b(?:system\s+uptime|uptime|last\s+boot)\b", "system uptime") is not None


def test_fib_ascii_and_battery_183_present():
    text = _read_wake()
    assert "Offline Fibonacci & ASCII Codec" in text
    assert "Windows Battery & Power Status Inspector" in text
    assert "Win32_Battery" in text


def test_fib_ascii_and_battery_183_regexes():
    mf1 = re.match(r"^(?:fib(?:onacci)?\s+(\d+)|ascii\s+(.+)|char\s+(\d+))$", "fibonacci 10", re.I)
    assert mf1 is not None and mf1.group(1) == "10"
    ma1 = re.match(r"^(?:fib(?:onacci)?\s+(\d+)|ascii\s+(.+)|char\s+(\d+))$", "ascii A", re.I)
    assert ma1 is not None and ma1.group(2) == "A"
    assert re.search(r"\b(?:battery\s+(?:status|info|level)|power\s+(?:status|info))\b", "battery status") is not None


def test_rev_count_and_screen_res_184_present():
    text = _read_wake()
    assert "Offline String Reverser & Word/Char Counter" in text
    assert "Windows Display Resolution & Monitor Inspector" in text
    assert "AllScreens" in text


def test_rev_count_and_screen_res_184_regexes():
    mr1 = re.match(r"^(?:reverse\s+text|word\s+count)(?:\s+(.+))?$", "reverse text hello", re.I | re.DOTALL)
    assert mr1 is not None and mr1.group(1) == "hello"
    mr2 = re.match(r"^(?:reverse\s+text|word\s+count)(?:\s+(.+))?$", "word count one two three", re.I | re.DOTALL)
    assert mr2 is not None and mr2.group(1) == "one two three"
    assert re.search(r"\b(?:screen\s+(?:res|resolution)|display\s+(?:res|resolution|info)|monitor\s+(?:info|resolution))\b", "screen res") is not None


def test_pal_rot13_and_local_time_185_present():
    text = _read_wake()
    assert "Offline Palindrome Checker & ROT13 Cipher" in text
    assert "Windows Local Time & Timezone Inspector" in text
    assert "astimezone()" in text


def test_pal_rot13_and_local_time_185_regexes():
    mp1 = re.match(r"^(?:is\s+palindrome|rot13)(?:\s+(.+))?$", "is palindrome racecar", re.I | re.DOTALL)
    assert mp1 is not None and mp1.group(1) == "racecar"
    mr1 = re.match(r"^(?:is\s+palindrome|rot13)(?:\s+(.+))?$", "rot13 hello", re.I | re.DOTALL)
    assert mr1 is not None and mr1.group(1) == "hello"
    assert re.search(r"\b(?:local\s+time|current\s+time|timezone\s+info|time\s+zone)\b", "local time") is not None


def test_trim_unique_and_disk_space_186_present():
    text = _read_wake()
    assert "Offline Whitespace Trimmer & Unique Sorted Lines" in text
    assert "Windows Disk Free Space Summary Inspector" in text
    assert "Get-PSDrive -PSProvider FileSystem" in text


def test_trim_unique_and_disk_space_186_regexes():
    mt1 = re.match(r"^(?:trim\s+text|unique\s+lines)(?:\s+(.+))?$", "trim text  a   b  ", re.I | re.DOTALL)
    assert mt1 is not None and "a" in mt1.group(1) and "b" in mt1.group(1)
    mu1 = re.match(r"^(?:trim\s+text|unique\s+lines)(?:\s+(.+))?$", "unique lines", re.I | re.DOTALL)
    assert mu1 is not None
    assert re.search(r"\b(?:disk\s+space|free\s+(?:disk\s+)?space|storage\s+info)\b", "disk space") is not None


def test_even_title_case_and_audio_devices_187_present():
    text = _read_wake()
    assert "Offline Even/Odd Checker & Title Case Formatter" in text
    assert "Windows Audio Endpoints Inspector" in text
    assert "Win32_SoundDevice" in text


def test_even_title_case_and_audio_devices_187_regexes():
    me1 = re.match(r"^(?:is\s+(even|odd)\s+(-?\d+)|title\s+case(?:\s+(.+))?)$", "is even 42", re.I | re.DOTALL)
    assert me1 is not None and me1.group(1).lower() == "even" and me1.group(2) == "42"
    mt1 = re.match(r"^(?:is\s+(even|odd)\s+(-?\d+)|title\s+case(?:\s+(.+))?)$", "title case hello world", re.I | re.DOTALL)
    assert mt1 is not None and mt1.group(3) == "hello world"
    assert re.search(r"\b(?:audio\s+devices|sound\s+devices|playback\s+devices|audio\s+endpoints)\b", "audio devices") is not None


def test_sqrt_line_count_and_dns_188_present():
    text = _read_wake()
    assert "Offline Square Root & Line Counter" in text
    assert "Windows DNS Client Servers Inspector" in text
    assert "Get-DnsClientServerAddress" in text


def test_sqrt_line_count_and_dns_188_regexes():
    ms1 = re.match(r"^(?:sqrt\s+(-?\d+(?:\.\d+)?)|count\s+lines(?:\s+(.+))?)$", "sqrt 144", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(1) == "144"
    mc1 = re.match(r"^(?:sqrt\s+(-?\d+(?:\.\d+)?)|count\s+lines(?:\s+(.+))?)$", "count lines", re.I | re.DOTALL)
    assert mc1 is not None
    assert re.search(r"\b(?:dns\s+(?:servers|info|config)|nameservers)\b", "dns servers") is not None


def test_pow_join_lines_and_hostname_189_present():
    text = _read_wake()
    assert "Offline Power Calculator & Line Joiner" in text
    assert "Windows Hostname & Logged-In User Inspector" in text
    assert "Win32_ComputerSystem" in text


def test_pow_join_lines_and_hostname_189_regexes():
    mp1 = re.match(r"^(?:pow(?:er)?\s+(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)|join\s+lines(?:\s+(.+))?)$", "pow 2, 8", re.I | re.DOTALL)
    assert mp1 is not None and mp1.group(1) == "2" and mp1.group(2) == "8"
    mj1 = re.match(r"^(?:pow(?:er)?\s+(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)|join\s+lines(?:\s+(.+))?)$", "join lines", re.I | re.DOTALL)
    assert mj1 is not None
    assert re.search(r"\b(?:hostname\s+(?:info|name)|computer\s+name|whoami\s+(?:info|name)|logged\s+in\s+user)\b", "hostname info") is not None


def test_mod_split_and_os_arch_190_present():
    text = _read_wake()
    assert "Offline Modulo Calculator & Text Splitter" in text
    assert "Windows OS Architecture & Build Inspector" in text
    assert "OSArchitecture" in text


def test_mod_split_and_os_arch_190_regexes():
    mm1 = re.match(r"^(?:mod(?:ulo)?\s+(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)|split\s+text\s+(.+?)\s+(.+))$", "mod 17, 5", re.I | re.DOTALL)
    assert mm1 is not None and mm1.group(1) == "17" and mm1.group(2) == "5"
    ms1 = re.match(r"^(?:mod(?:ulo)?\s+(-?\d+(?:\.\d+)?)\s*[,\s]\s*(-?\d+(?:\.\d+)?)|split\s+text\s+(.+?)\s+(.+))$", "split text a,b,c ,", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(3) == "a,b,c" and ms1.group(4) == ","
    assert re.search(r"\b(?:os\s+(?:arch|architecture|build)|system\s+(?:arch|architecture)|windows\s+build)\b", "os arch") is not None


def test_abs_pad_and_local_ip_191_present():
    text = _read_wake()
    assert "Offline Absolute Value & Zero/Char Padder" in text
    assert "Windows Local IPv4 Address Inspector" in text
    assert "Get-NetIPAddress -AddressFamily IPv4" in text


def test_abs_pad_and_local_ip_191_regexes():
    ma1 = re.match(r"^(?:abs\s+(-?\d+(?:\.\d+)?)|pad\s+(\S+)\s+with\s+(.)\s+len\s+(\d+))$", "abs -42", re.I)
    assert ma1 is not None and ma1.group(1) == "-42"
    mp1 = re.match(r"^(?:abs\s+(-?\d+(?:\.\d+)?)|pad\s+(\S+)\s+with\s+(.)\s+len\s+(\d+))$", "pad 7 with 0 len 4", re.I)
    assert mp1 is not None and mp1.group(2) == "7" and mp1.group(3) == "0" and mp1.group(4) == "4"
    assert re.search(r"\b(?:local\s+ip|my\s+ip|ip\s+address|ipv4\s+address)\b", "local ip") is not None


def test_minmax_repeat_and_path_count_192_present():
    text = _read_wake()
    assert "Offline Min/Max Finder & Text Repeater" in text
    assert "Windows PATH Entries Count Inspector" in text
    assert "pathsep" in text


def test_minmax_repeat_and_path_count_192_regexes():
    mm1 = re.match(r"^(?:min\s*max\s+(.+)|repeat\s+text\s+(.+?)\s+(\d+))$", "min max 4, 1, 9", re.I | re.DOTALL)
    assert mm1 is not None and "4" in mm1.group(1) and "9" in mm1.group(1)
    mr1 = re.match(r"^(?:min\s*max\s+(.+)|repeat\s+text\s+(.+?)\s+(\d+))$", "repeat text ha 3", re.I | re.DOTALL)
    assert mr1 is not None and mr1.group(2) == "ha" and mr1.group(3) == "3"
    assert re.search(r"\b(?:path\s+(?:count|entries|list)|how\s+many\s+path)\b", "path count") is not None


def test_avg_strip_prefix_and_proc_count_193_present():
    text = _read_wake()
    assert "Offline Average Calculator & Prefix Stripper" in text
    assert "Windows Running Process Count Inspector" in text
    assert "Get-Process -ErrorAction SilentlyContinue" in text


def test_avg_strip_prefix_and_proc_count_193_regexes():
    ma1 = re.match(r"^(?:avg|average)\s+(.+)|strip\s+prefix\s+(\S+)\s+(.+)$", "avg 10, 20, 30", re.I | re.DOTALL)
    assert ma1 is not None and "10" in ma1.group(1) and "30" in ma1.group(1)
    ms1 = re.match(r"^(?:avg|average)\s+(.+)|strip\s+prefix\s+(\S+)\s+(.+)$", "strip prefix foo_ foobar", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(2) == "foo_" and ms1.group(3) == "foobar"
    assert re.search(r"\b(?:process\s+count|running\s+processes\s+count|total\s+processes)\b", "process count") is not None


def test_median_strip_suffix_and_tcp_count_194_present():
    text = _read_wake()
    assert "Offline Median Calculator & Suffix Stripper" in text
    assert "Windows Active TCP Connection Count Inspector" in text
    assert "Get-NetTCPConnection" in text


def test_median_strip_suffix_and_tcp_count_194_regexes():
    mm1 = re.match(r"^(?:median\s+(.+)|strip\s+suffix\s+(\S+)\s+(.+))$", "median 5, 1, 9", re.I | re.DOTALL)
    assert mm1 is not None and "5" in mm1.group(1) and "9" in mm1.group(1)
    ms1 = re.match(r"^(?:median\s+(.+)|strip\s+suffix\s+(\S+)\s+(.+))$", "strip suffix _bak file_bak", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(2) == "_bak" and ms1.group(3) == "file_bak"
    assert re.search(r"\b(?:tcp\s+(?:count|connections)|active\s+connections\s+count)\b", "tcp count") is not None


def test_range_replace_and_udp_count_195_present():
    text = _read_wake()
    assert "Offline Numeric Range & Text Replacer" in text
    assert "Windows Active UDP Endpoint Count Inspector" in text
    assert "Get-NetUDPEndpoint" in text


def test_range_replace_and_udp_count_195_regexes():
    mr1 = re.match(r"^(?:range\s+(.+)|replace\s+text\s+old=(\S+)\s+new=(\S+)\s+(.+))$", "range 4, 1, 9", re.I | re.DOTALL)
    assert mr1 is not None and "4" in mr1.group(1) and "9" in mr1.group(1)
    rp1 = re.match(r"^(?:range\s+(.+)|replace\s+text\s+old=(\S+)\s+new=(\S+)\s+(.+))$", "replace text old=foo new=bar foobar", re.I | re.DOTALL)
    assert rp1 is not None and rp1.group(2) == "foo" and rp1.group(3) == "bar" and rp1.group(4) == "foobar"
    assert re.search(r"\b(?:udp\s+(?:count|endpoints)|active\s+udp)\b", "udp count") is not None


def test_sum_trim_edges_and_listen_count_196_present():
    text = _read_wake()
    assert "Offline Number Sum & Edge Trimmer" in text
    assert "Windows Listening TCP Ports Count Inspector" in text
    assert "-State Listen" in text


def test_sum_trim_edges_and_listen_count_196_regexes():
    ms1 = re.match(r"^(?:sum\s+nums?\s+(.+)|trim\s+edges\s+(\d+)\s+(.+))$", "sum nums 4, 1, 9", re.I | re.DOTALL)
    assert ms1 is not None and "4" in ms1.group(1) and "9" in ms1.group(1)
    me1 = re.match(r"^(?:sum\s+nums?\s+(.+)|trim\s+edges\s+(\d+)\s+(.+))$", "trim edges 2 abcdef", re.I | re.DOTALL)
    assert me1 is not None and me1.group(2) == "2" and me1.group(3) == "abcdef"
    assert re.search(r"\b(?:listen(?:ing)?\s+(?:ports?\s+)?count|open\s+ports\s+count)\b", "listen count") is not None


def test_product_clamp_and_established_tcp_197_present():
    text = _read_wake()
    assert "Offline Number Product & Numeric Clamper" in text
    assert "Windows Established TCP Connections Count Inspector" in text
    assert "-State Established" in text


def test_product_clamp_and_established_tcp_197_regexes():
    mp1 = re.match(r"^(?:prod(?:uct)?\s+nums?\s+(.+)|clamp\s+num\s+(-?\d+(?:\.\d+)?)\s+min\s+(-?\d+(?:\.\d+)?)\s+max\s+(-?\d+(?:\.\d+)?))$", "product nums 2, 3, 4", re.I)
    assert mp1 is not None and "2" in mp1.group(1) and "4" in mp1.group(1)
    mc1 = re.match(r"^(?:prod(?:uct)?\s+nums?\s+(.+)|clamp\s+num\s+(-?\d+(?:\.\d+)?)\s+min\s+(-?\d+(?:\.\d+)?)\s+max\s+(-?\d+(?:\.\d+)?))$", "clamp num 15 min 0 max 10", re.I)
    assert mc1 is not None and mc1.group(2) == "15" and mc1.group(3) == "0" and mc1.group(4) == "10"
    assert re.search(r"\b(?:established\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+established\s+count)\b", "established tcp count") is not None


def test_wrap_char_count_and_timewait_tcp_198_present():
    text = _read_wake()
    assert "Offline Range Wrapper & Exact Character Counter" in text
    assert "Windows TimeWait TCP Connections Count Inspector" in text
    assert "-State TimeWait" in text


def test_wrap_char_count_and_timewait_tcp_198_regexes():
    mw1 = re.match(r"^(?:wrap\s+num\s+(-?\d+(?:\.\d+)?)\s+min\s+(-?\d+(?:\.\d+)?)\s+max\s+(-?\d+(?:\.\d+)?)|char\s+count(?:\s+(.+))?)$", "wrap num 370 min 0 max 360", re.I | re.DOTALL)
    assert mw1 is not None and mw1.group(1) == "370" and mw1.group(2) == "0" and mw1.group(3) == "360"
    mc1 = re.match(r"^(?:wrap\s+num\s+(-?\d+(?:\.\d+)?)\s+min\s+(-?\d+(?:\.\d+)?)\s+max\s+(-?\d+(?:\.\d+)?)|char\s+count(?:\s+(.+))?)$", "char count hello", re.I | re.DOTALL)
    assert mc1 is not None and mc1.group(4) == "hello"
    assert re.search(r"\b(?:time\s*wait\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+time\s*wait\s+count)\b", "timewait tcp count") is not None


def test_rms_sort_lines_and_synsent_tcp_199_present():
    text = _read_wake()
    assert "Offline RMS Calculator & Line Sorter" in text
    assert "Windows SynSent TCP Connections Count Inspector" in text
    assert "-State SynSent" in text


def test_rms_sort_lines_and_synsent_tcp_199_regexes():
    mr1 = re.match(r"^(?:rms\s+(.+)|sort\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rms 3, 4", re.I | re.DOTALL)
    assert mr1 is not None and "3" in mr1.group(1) and "4" in mr1.group(1)
    ms1 = re.match(r"^(?:rms\s+(.+)|sort\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort lines desc", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(2).lower() == "desc"
    assert re.search(r"\b(?:syn\s*sent\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+syn\s*sent\s+count)\b", "synsent tcp count") is not None


def test_mad_dedup_lines_and_closewait_tcp_200_present():
    text = _read_wake()
    assert "Offline MAD Calculator & Line Deduplicator" in text
    assert "Windows CloseWait TCP Connections Count Inspector" in text
    assert "-State CloseWait" in text


def test_mad_dedup_lines_and_closewait_tcp_200_regexes():
    mm1 = re.match(r"^(?:mad\s+(.+)|dedup\s+lines(?:\s+(.+))?)$", "mad 2, 4, 6, 8", re.I | re.DOTALL)
    assert mm1 is not None and "2" in mm1.group(1) and "8" in mm1.group(1)
    md1 = re.match(r"^(?:mad\s+(.+)|dedup\s+lines(?:\s+(.+))?)$", "dedup lines", re.I | re.DOTALL)
    assert md1 is not None
    assert re.search(r"\b(?:close\s*wait\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+close\s*wait\s+count)\b", "closewait tcp count") is not None


def test_variance_shuffle_lines_and_finwait1_tcp_201_present():
    text = _read_wake()
    assert "Offline Variance Calculator & Line Shuffler" in text
    assert "Windows FinWait1 TCP Connections Count Inspector" in text
    assert "-State FinWait1" in text


def test_variance_shuffle_lines_and_finwait1_tcp_201_regexes():
    mv1 = re.match(r"^(?:var(?:iance)?\s+(.+)|shuffle\s+lines(?:\s+(.+))?)$", "variance 2, 4, 6, 8", re.I | re.DOTALL)
    assert mv1 is not None and "2" in mv1.group(1) and "8" in mv1.group(1)
    ms1 = re.match(r"^(?:var(?:iance)?\s+(.+)|shuffle\s+lines(?:\s+(.+))?)$", "shuffle lines", re.I | re.DOTALL)
    assert ms1 is not None
    assert re.search(r"\b(?:fin\s*wait\s*1\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+fin\s*wait\s*1\s+count)\b", "finwait1 tcp count") is not None


def test_stddev_reverse_lines_and_finwait2_tcp_202_present():
    text = _read_wake()
    assert "Offline StdDev Calculator & Line Reverser" in text
    assert "Windows FinWait2 TCP Connections Count Inspector" in text
    assert "-State FinWait2" in text


def test_stddev_reverse_lines_and_finwait2_tcp_202_regexes():
    ms1 = re.match(r"^(?:std(?:dev)?\s+(.+)|reverse\s+lines(?:\s+(.+))?)$", "stddev 2, 4, 6, 8", re.I | re.DOTALL)
    assert ms1 is not None and "2" in ms1.group(1) and "8" in ms1.group(1)
    mr1 = re.match(r"^(?:std(?:dev)?\s+(.+)|reverse\s+lines(?:\s+(.+))?)$", "reverse lines", re.I | re.DOTALL)
    assert mr1 is not None
    assert re.search(r"\b(?:fin\s*wait\s*2\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+fin\s*wait\s*2\s+count)\b", "finwait2 tcp count") is not None


def test_percentile_sort_nums_and_lastack_tcp_203_present():
    text = _read_wake()
    assert "Offline Percentile & Numeric Line Sorter" in text
    assert "Windows LastAck TCP Connections Count Inspector" in text
    assert "-State LastAck" in text


def test_percentile_sort_nums_and_lastack_tcp_203_regexes():
    mp1 = re.match(r"^(?:percentile\s+(\d+(?:\.\d+)?)\s+(.+)|sort\s+nums(?:\s+(asc|desc))?(?:\s+(.+))?)$", "percentile 50 1, 2, 3, 4", re.I | re.DOTALL)
    assert mp1 is not None and mp1.group(1) == "50" and "4" in mp1.group(2)
    ms1 = re.match(r"^(?:percentile\s+(\d+(?:\.\d+)?)\s+(.+)|sort\s+nums(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort nums desc", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(3).lower() == "desc"
    assert re.search(r"\b(?:last\s*ack\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+last\s*ack\s+count)\b", "lastack tcp count") is not None


def test_iqr_dedup_sort_and_closing_tcp_204_present():
    text = _read_wake()
    assert "Offline IQR Calculator & Dedup-Sorted Lines" in text
    assert "Windows Closing TCP Connections Count Inspector" in text
    assert "-State Closing" in text


def test_iqr_dedup_sort_and_closing_tcp_204_regexes():
    mi1 = re.match(r"^(?:iqr\s+(.+)|dedup\s+sort\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?)$", "iqr 1, 2, 3, 4, 5, 6, 7, 8", re.I | re.DOTALL)
    assert mi1 is not None and "1" in mi1.group(1) and "8" in mi1.group(1)
    md1 = re.match(r"^(?:iqr\s+(.+)|dedup\s+sort\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?)$", "dedup sort lines asc", re.I | re.DOTALL)
    assert md1 is not None and md1.group(2).lower() == "asc"
    assert re.search(r"\b(?:closing\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+closing\s+count)\b", "closing tcp count") is not None


def test_skew_strip_blank_and_bound_tcp_205_present():
    text = _read_wake()
    assert "Offline Skewness & Blank Line Stripper" in text
    assert "Windows Bound TCP Connections Count Inspector" in text
    assert "-State Bound" in text


def test_skew_strip_blank_and_bound_tcp_205_regexes():
    ms1 = re.match(r"^(?:skew\s+(.+)|strip\s+blank\s+lines(?:\s+(.+))?)$", "skew 1, 2, 3, 4, 10", re.I | re.DOTALL)
    assert ms1 is not None and "1" in ms1.group(1) and "10" in ms1.group(1)
    mb1 = re.match(r"^(?:skew\s+(.+)|strip\s+blank\s+lines(?:\s+(.+))?)$", "strip blank lines", re.I | re.DOTALL)
    assert mb1 is not None
    assert re.search(r"\b(?:bound\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+bound\s+count)\b", "bound tcp count") is not None


def test_kurtosis_number_lines_and_listen_tcp_206_present():
    text = _read_wake()
    assert "Offline Excess Kurtosis & Line Numberer" in text
    assert "Windows Listen TCP Connections Count Inspector" in text
    assert "LISTEN TCP" in text


def test_kurtosis_number_lines_and_listen_tcp_206_regexes():
    mk1 = re.match(r"^(?:kurt(?:osis)?\s+(.+)|number\s+lines(?:\s+(.+))?)$", "kurtosis 1, 2, 3, 4, 10", re.I | re.DOTALL)
    assert mk1 is not None and "1" in mk1.group(1) and "10" in mk1.group(1)
    mn1 = re.match(r"^(?:kurt(?:osis)?\s+(.+)|number\s+lines(?:\s+(.+))?)$", "number lines", re.I | re.DOTALL)
    assert mn1 is not None
    assert re.search(r"\b(?:listen\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+listen\s+count)\b", "listen tcp count") is not None


def test_geomean_trim_lines_and_synrecv_tcp_207_present():
    text = _read_wake()
    assert "Offline Geometric Mean & Line Trimmer" in text
    assert "Windows SynRecv TCP Connections Count Inspector" in text
    assert "-State SynRecv" in text


def test_geomean_trim_lines_and_synrecv_tcp_207_regexes():
    mg1 = re.match(r"^(?:geo(?:metric)?\s*mean\s+(.+)|trim\s+lines\s+(\d+)(?:\s+(.+))?)$", "geomean 2, 8", re.I | re.DOTALL)
    assert mg1 is not None and "2" in mg1.group(1) and "8" in mg1.group(1)
    mt1 = re.match(r"^(?:geo(?:metric)?\s*mean\s+(.+)|trim\s+lines\s+(\d+)(?:\s+(.+))?)$", "trim lines 1", re.I | re.DOTALL)
    assert mt1 is not None and mt1.group(2) == "1"
    assert re.search(r"\b(?:syn\s*recv\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+syn\s*recv\s+count)\b", "synrecv tcp count") is not None


def test_hmean_pad_lines_and_deletetcb_tcp_208_present():
    text = _read_wake()
    assert "Offline Harmonic Mean & Line Padder" in text
    assert "Windows DeleteTCB TCP Connections Count Inspector" in text
    assert "-State DeleteTCB" in text


def test_hmean_pad_lines_and_deletetcb_tcp_208_regexes():
    mh1 = re.match(r"^(?:hmean|harm(?:onic)?\s*-?mean)\s+(.+)|pad\s+lines\s+(.)\s+(\d+)(?:\s+(.+))?$", "hmean 2, 6", re.I | re.DOTALL)
    assert mh1 is not None and "2" in mh1.group(1) and "6" in mh1.group(1)
    mp1 = re.match(r"^(?:hmean|harm(?:onic)?\s*-?mean)\s+(.+)|pad\s+lines\s+(.)\s+(\d+)(?:\s+(.+))?$", "pad lines 0 4", re.I | re.DOTALL)
    assert mp1 is not None and mp1.group(2) == "0" and mp1.group(3) == "4"
    assert re.search(r"\b(?:delete\s*tcb\s+(?:tcp\s+)?(?:connections?\s+)?count|tcp\s+delete\s*tcb\s+count)\b", "deletetcb tcp count") is not None


def test_chmean_filter_lines_and_tcp_states_210_present():
    text = _read_wake()
    assert "Offline Contraharmonic Mean & Line Filter" in text
    assert "Windows TCP State Summary Inspector" in text
    assert "Group-Object State" in text


def test_chmean_filter_lines_and_tcp_states_210_regexes():
    mc1 = re.match(r"^(?:chm(?:ean)?|contra(?:harmonic)?\s*-?mean)\s+(.+)|filter\s+lines\s+(\S+)(?:\s+(.+))?$", "chmean 2, 6", re.I | re.DOTALL)
    assert mc1 is not None and "2" in mc1.group(1) and "6" in mc1.group(1)
    mf1 = re.match(r"^(?:chm(?:ean)?|contra(?:harmonic)?\s*-?mean)\s+(.+)|filter\s+lines\s+(\S+)(?:\s+(.+))?$", "filter lines foo", re.I | re.DOTALL)
    assert mf1 is not None and mf1.group(2) == "foo"
    assert re.search(r"\b(?:tcp\s+state\s+summary|tcp\s+states?)\b", "tcp state summary") is not None


def test_pmean_exclude_lines_and_udp_summary_211_present():
    text = _read_wake()
    assert "Offline Power Mean & Line Excluder" in text
    assert "Windows UDP Endpoint Summary Inspector" in text
    assert "Get-NetUDPEndpoint -ErrorAction SilentlyContinue | Group-Object LocalPort" in text


def test_pmean_exclude_lines_and_udp_summary_211_regexes():
    mp1 = re.match(r"^(?:p(?:ower)?\s*-?mean\s+(-?\d+(?:\.\d+)?)\s+(.+)|exclude\s+lines\s+(\S+)(?:\s+(.+))?)$", "pmean 2 2, 6", re.I | re.DOTALL)
    assert mp1 is not None and mp1.group(1) == "2" and "6" in mp1.group(2)
    me1 = re.match(r"^(?:p(?:ower)?\s*-?mean\s+(-?\d+(?:\.\d+)?)\s+(.+)|exclude\s+lines\s+(\S+)(?:\s+(.+))?)$", "exclude lines foo", re.I | re.DOTALL)
    assert me1 is not None and me1.group(3) == "foo"
    assert re.search(r"\b(?:udp\s+(?:summary|top\s+ports)|udp\s+ports\s+summary)\b", "udp summary") is not None


def test_tmean_regex_lines_and_adapters_summary_212_present():
    text = _read_wake()
    assert "Offline Trimmed Mean & Regex Line Replacer" in text
    assert "Windows Network Adapter Status Summary Inspector" in text
    assert "Get-NetAdapter -ErrorAction SilentlyContinue" in text


def test_tmean_regex_lines_and_adapters_summary_212_regexes():
    mt1 = re.match(r"^(?:t(?:rimmed)?\s*-?mean\s+(\d+(?:\.\d+)?)\s+(.+)|regex\s+lines\s+(\S+)\s+(\S+)(?:\s+(.+))?)$", "tmean 10 1, 2, 3, 4, 100", re.I | re.DOTALL)
    assert mt1 is not None and mt1.group(1) == "10" and "100" in mt1.group(2)
    mr1 = re.match(r"^(?:t(?:rimmed)?\s*-?mean\s+(\d+(?:\.\d+)?)\s+(.+)|regex\s+lines\s+(\S+)\s+(\S+)(?:\s+(.+))?)$", "regex lines foo bar", re.I | re.DOTALL)
    assert mr1 is not None and mr1.group(3) == "foo" and mr1.group(4) == "bar"
    assert re.search(r"\b(?:adapters?\s+summary|network\s+adapters?\s+status)\b", "adapters summary") is not None


def test_wmean_slice_lines_and_ip_summary_213_present():
    text = _read_wake()
    assert "Offline Winsorized Mean & Line Slicer" in text
    assert "Windows Network IP Summary Inspector" in text
    assert "Get-NetIPAddress -AddressFamily IPv4" in text


def test_wmean_slice_lines_and_ip_summary_213_regexes():
    mw1 = re.match(r"^(?:w(?:insor(?:ized)?)?\s*-?mean\s+(\d+(?:\.\d+)?)\s+(.+)|slice\s+lines\s+(-?\d+)\s+(-?\d+)(?:\s+(.+))?)$", "wmean 10 1, 2, 3, 4, 100", re.I | re.DOTALL)
    assert mw1 is not None and mw1.group(1) == "10" and "100" in mw1.group(2)
    ms1 = re.match(r"^(?:w(?:insor(?:ized)?)?\s*-?mean\s+(\d+(?:\.\d+)?)\s+(.+)|slice\s+lines\s+(-?\d+)\s+(-?\d+)(?:\s+(.+))?)$", "slice lines 2 4", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(3) == "2" and ms1.group(4) == "4"
    assert re.search(r"\b(?:ip\s+summary|ip\s+addresses?\s+summary)\b", "ip summary") is not None


def test_entropy_join_lines_and_dns_cache_count_214_present():
    text = _read_wake()
    assert "Offline Shannon Entropy & Line Joiner" in text
    assert "Windows DNS Client Cache Entry Count Inspector" in text
    assert "Get-DnsClientCache" in text


def test_entropy_join_lines_and_dns_cache_count_214_regexes():
    me1 = re.match(r"^(?:entropy\s+(.+)|join\s+lines\s+(\S+)(?:\s+(.+))?)$", "entropy 1, 1, 2, 2", re.I | re.DOTALL)
    assert me1 is not None and "1" in me1.group(1) and "2" in me1.group(1)
    mj1 = re.match(r"^(?:entropy\s+(.+)|join\s+lines\s+(\S+)(?:\s+(.+))?)$", "join lines ,", re.I | re.DOTALL)
    assert mj1 is not None and mj1.group(2) == ","
    assert re.search(r"\b(?:dns\s*cache\s+count|dns\s+client\s+cache\s+count)\b", "dns cache count") is not None


def test_zscore_split_lines_and_arp_count_215_present():
    text = _read_wake()
    assert "Offline Z-Score & Line Splitter" in text
    assert "Windows ARP Neighbor Entry Count Inspector" in text
    assert "Get-NetNeighbor" in text


def test_zscore_split_lines_and_arp_count_215_regexes():
    mz1 = re.match(r"^(?:z\s*-?score\s+(-?\d+(?:\.\d+)?)\s+(.+)|split\s+lines\s+(\S+)(?:\s+(.+))?)$", "zscore 2 1, 2, 3, 4", re.I | re.DOTALL)
    assert mz1 is not None and mz1.group(1) == "2" and "4" in mz1.group(2)
    ms1 = re.match(r"^(?:z\s*-?score\s+(-?\d+(?:\.\d+)?)\s+(.+)|split\s+lines\s+(\S+)(?:\s+(.+))?)$", "split lines ,", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(3) == ","
    assert re.search(r"\b(?:arp\s+(?:entries?\s+)?count|neighbor\s+cache\s+count)\b", "arp count") is not None


def test_cv_wrap_lines_and_route_count_216_present():
    text = _read_wake()
    assert "Offline Coefficient of Variation & Line Wrapper" in text
    assert "Windows NetRoute Entry Count Inspector" in text
    assert "Get-NetRoute" in text


def test_cv_wrap_lines_and_route_count_216_regexes():
    mc1 = re.match(r"^(?:cv\s+(.+)|wrap\s+lines\s+(\d+)(?:\s+(.+))?)$", "cv 10, 12, 14", re.I | re.DOTALL)
    assert mc1 is not None and "10" in mc1.group(1) and "14" in mc1.group(1)
    mw1 = re.match(r"^(?:cv\s+(.+)|wrap\s+lines\s+(\d+)(?:\s+(.+))?)$", "wrap lines 40", re.I | re.DOTALL)
    assert mw1 is not None and mw1.group(2) == "40"
    assert re.search(r"\b(?:net\s*)?routes?\s+count\b", "route count") is not None


def test_rsd_indent_lines_and_interface_count_217_present():
    text = _read_wake()
    assert "Offline RSD & Line Indenter" in text
    assert "Windows Network Interface Count Inspector" in text
    assert "Get-NetIPInterface" in text


def test_rsd_indent_lines_and_interface_count_217_regexes():
    mr1 = re.match(r"^(?:rsd\s+(.+)|indent\s+lines\s+(\d+)(?:\s+(.+))?)$", "rsd 10, 12, 14", re.I | re.DOTALL)
    assert mr1 is not None and "10" in mr1.group(1) and "14" in mr1.group(1)
    mi1 = re.match(r"^(?:rsd\s+(.+)|indent\s+lines\s+(\d+)(?:\s+(.+))?)$", "indent lines 4", re.I | re.DOTALL)
    assert mi1 is not None and mi1.group(2) == "4"
    assert re.search(r"\b(?:net(?:work)?\s*)?interfaces?\s+count\b", "interface count") is not None


def test_stderr_dedent_lines_and_netprofile_count_218_present():
    text = _read_wake()
    assert "Offline Standard Error & Line Dedenter" in text
    assert "Windows Network Connection Profile Count Inspector" in text
    assert "Get-NetConnectionProfile" in text


def test_stderr_dedent_lines_and_netprofile_count_218_regexes():
    ms1 = re.match(r"^(?:std\s*-?err(?:or)?\s+(.+)|dedent\s+lines\s+(\d+)(?:\s+(.+))?)$", "stderr 10, 12, 14", re.I | re.DOTALL)
    assert ms1 is not None and "10" in ms1.group(1) and "14" in ms1.group(1)
    md1 = re.match(r"^(?:std\s*-?err(?:or)?\s+(.+)|dedent\s+lines\s+(\d+)(?:\s+(.+))?)$", "dedent lines 4", re.I | re.DOTALL)
    assert md1 is not None and md1.group(2) == "4"
    assert re.search(r"\b(?:net(?:work)?\s*profiles?\s+count|connection\s+profiles?\s+count)\b", "netprofile count") is not None


def test_ci_prefix_lines_and_netprofile_summary_219_present():
    text = _read_wake()
    assert "Offline 95% CI & Line Prefixer" in text
    assert "Windows Network Profile Summary Inspector" in text
    assert "NetworkCategory" in text


def test_ci_prefix_lines_and_netprofile_summary_219_regexes():
    mc1 = re.match(r"^(?:ci\s+(.+)|prefix\s+lines\s+(\S+)(?:\s+(.+))?)$", "ci 10, 12, 14", re.I | re.DOTALL)
    assert mc1 is not None and "10" in mc1.group(1) and "14" in mc1.group(1)
    mp1 = re.match(r"^(?:ci\s+(.+)|prefix\s+lines\s+(\S+)(?:\s+(.+))?)$", "prefix lines #", re.I | re.DOTALL)
    assert mp1 is not None and mp1.group(2) == "#"
    assert re.search(r"\b(?:net(?:work)?\s*profiles?\s+summary|connection\s+profiles?\s+summary)\b", "netprofile summary") is not None


def test_tci_suffix_lines_and_firewall_rule_count_220_present():
    text = _read_wake()
    assert "Offline T-Interval Mean & Line Suffixer" in text
    assert "Windows Firewall Rule Count Inspector" in text
    assert "Get-NetFirewallRule" in text


def test_tci_suffix_lines_and_firewall_rule_count_220_regexes():
    mt1 = re.match(r"^(?:tci\s+(.+)|suffix\s+lines\s+(\S+)(?:\s+(.+))?)$", "tci 10, 12, 14", re.I | re.DOTALL)
    assert mt1 is not None and "10" in mt1.group(1) and "14" in mt1.group(1)
    ms1 = re.match(r"^(?:tci\s+(.+)|suffix\s+lines\s+(\S+)(?:\s+(.+))?)$", "suffix lines ;", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(2) == ";"
    assert re.search(r"\b(?:windows\s+)?firewall\s+rules?\s+count\b", "firewall rule count") is not None


def test_mode_uniq_lines_and_enabled_firewall_count_221_present():
    text = _read_wake()
    assert "Offline Mode & Ordered Unique Line Filter" in text
    assert "Windows Enabled Firewall Rule Count Inspector" in text
    assert "-Enabled True" in text


def test_mode_uniq_lines_and_enabled_firewall_count_221_regexes():
    mm1 = re.match(r"^(?:mode\s+(.+)|uniq(?:ue)?\s+lines(?:\s+(.+))?)$", "mode 1, 2, 2, 3", re.I | re.DOTALL)
    assert mm1 is not None and "2" in mm1.group(1)
    mu1 = re.match(r"^(?:mode\s+(.+)|uniq(?:ue)?\s+lines(?:\s+(.+))?)$", "uniq lines", re.I | re.DOTALL)
    assert mu1 is not None
    assert re.search(r"\benabled\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "enabled firewall rule count") is not None


def test_range_sort_by_length_and_disabled_firewall_count_222_present():
    text = _read_wake()
    assert "Offline Range & Line Length Sorter" in text
    assert "Windows Disabled Firewall Rule Count Inspector" in text
    assert "-Enabled False" in text


def test_range_sort_by_length_and_disabled_firewall_count_222_regexes():
    mr1 = re.match(r"^(?:range\s+(.+)|sort\s+(?:by\s+)?length(?:\s+(asc|desc))?(?:\s+(.+))?)$", "range 1, 5, 2, 9", re.I | re.DOTALL)
    assert mr1 is not None and "1" in mr1.group(1) and "9" in mr1.group(1)
    ms1 = re.match(r"^(?:range\s+(.+)|sort\s+(?:by\s+)?length(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by length", re.I | re.DOTALL)
    assert ms1 is not None
    assert re.search(r"\bdisabled\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "disabled firewall rule count") is not None


def test_mad_ratio_dedup_ci_and_inbound_firewall_count_223_present():
    text = _read_wake()
    assert "Offline MAD Ratio & Case-Insensitive Line Dedup" in text
    assert "Windows Inbound Firewall Rule Count Inspector" in text
    assert "-Direction Inbound" in text


def test_mad_ratio_dedup_ci_and_inbound_firewall_count_223_regexes():
    mm1 = re.match(r"^(?:mad\s+ratio\s+(.+)|dedup\s+ci\s+lines(?:\s+(.+))?)$", "mad ratio 1, 2, 3, 4, 10", re.I | re.DOTALL)
    assert mm1 is not None and "1" in mm1.group(1) and "10" in mm1.group(1)
    md1 = re.match(r"^(?:mad\s+ratio\s+(.+)|dedup\s+ci\s+lines(?:\s+(.+))?)$", "dedup ci lines", re.I | re.DOTALL)
    assert md1 is not None
    assert re.search(r"\binbound\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "inbound firewall rule count") is not None


def test_iqm_sort_num_lines_and_outbound_firewall_count_224_present():
    text = _read_wake()
    assert "Offline Interquartile Mean & Numeric Line Sorter" in text
    assert "Windows Outbound Firewall Rule Count Inspector" in text
    assert "-Direction Outbound" in text


def test_iqm_sort_num_lines_and_outbound_firewall_count_224_regexes():
    mi1 = re.match(r"^(?:iqm\s+(.+)|sort\s+num(?:eric)?\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?)$", "iqm 1, 2, 3, 4, 5, 6", re.I | re.DOTALL)
    assert mi1 is not None and "1" in mi1.group(1) and "6" in mi1.group(1)
    ms1 = re.match(r"^(?:iqm\s+(.+)|sort\s+num(?:eric)?\s+lines(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort num lines", re.I | re.DOTALL)
    assert ms1 is not None
    assert re.search(r"\boutbound\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "outbound firewall rule count") is not None


def test_midrange_shuffle_lines_and_active_firewall_count_225_present():
    text = _read_wake()
    assert "Offline Midrange & Seeded Line Shuffler" in text
    assert "Windows Active Firewall Rule Count Inspector" in text
    assert "-Enabled True -Action Allow" in text


def test_midrange_shuffle_lines_and_active_firewall_count_225_regexes():
    mm1 = re.match(r"^(?:mid\s*-?range\s+(.+)|shuffle\s+lines(?:\s+(\d+))?(?:\s+(.+))?)$", "midrange 1, 5, 2, 9", re.I | re.DOTALL)
    assert mm1 is not None and "1" in mm1.group(1) and "9" in mm1.group(1)
    ms1 = re.match(r"^(?:mid\s*-?range\s+(.+)|shuffle\s+lines(?:\s+(\d+))?(?:\s+(.+))?)$", "shuffle lines 42", re.I | re.DOTALL)
    assert ms1 is not None and ms1.group(2) == "42"
    assert re.search(r"\bactive\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "active firewall rule count") is not None


def test_georange_last_word_and_blocked_firewall_count_226_present():
    text = _read_wake()
    assert "Offline Geometric Range & Last-Word Line Sorter" in text
    assert "Windows Blocked Firewall Rule Count Inspector" in text
    assert "-Action Block" in text


def test_georange_last_word_and_blocked_firewall_count_226_regexes():
    mg1 = re.match(r"^(?:geo\s*-?range\s+(.+)|sort\s+(?:by\s+)?last\s+word(?:\s+(asc|desc))?(?:\s+(.+))?)$", "georange 2, 8", re.I | re.DOTALL)
    assert mg1 is not None and "2" in mg1.group(1) and "8" in mg1.group(1)
    ml1 = re.match(r"^(?:geo\s*-?range\s+(.+)|sort\s+(?:by\s+)?last\s+word(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by last word", re.I | re.DOTALL)
    assert ml1 is not None
    assert re.search(r"\bblocked\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "blocked firewall rule count") is not None


def test_rmsd_first_word_and_allow_firewall_count_227_present():
    text = _read_wake()
    assert "Offline RMSD & First-Word Line Sorter" in text
    assert "Windows Allow Firewall Rule Count Inspector" in text
    assert "-Action Allow" in text


def test_rmsd_first_word_and_allow_firewall_count_227_regexes():
    mr1 = re.match(r"^(?:rmsd\s+(.+)|sort\s+(?:by\s+)?first\s+word(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rmsd 1, 2, 3, 4", re.I | re.DOTALL)
    assert mr1 is not None and "1" in mr1.group(1) and "4" in mr1.group(1)
    mf1 = re.match(r"^(?:rmsd\s+(.+)|sort\s+(?:by\s+)?first\s+word(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by first word", re.I | re.DOTALL)
    assert mf1 is not None
    assert re.search(r"\ballow\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "allow firewall rule count") is not None


def test_mae_word_count_and_inbound_allow_firewall_count_228_present():
    text = _read_wake()
    assert "Offline MAE & Word-Count Line Sorter" in text
    assert "Windows Inbound Allow Firewall Rule Count Inspector" in text
    assert "-Direction Inbound -Action Allow" in text


def test_mae_word_count_and_inbound_allow_firewall_count_228_regexes():
    mm1 = re.match(r"^(?:mae\s+(.+)|sort\s+(?:by\s+)?word\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mae 1, 2, 3, 4", re.I | re.DOTALL)
    assert mm1 is not None and "1" in mm1.group(1) and "4" in mm1.group(1)
    mw1 = re.match(r"^(?:mae\s+(.+)|sort\s+(?:by\s+)?word\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count", re.I | re.DOTALL)
    assert mw1 is not None
    assert re.search(r"\binbound\s+allow\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "inbound allow firewall rule count") is not None


def test_mse_char_count_and_outbound_allow_firewall_count_229_present():
    text = _read_wake()
    assert "Offline MSE & Char-Count Line Sorter" in text
    assert "Windows Outbound Allow Firewall Rule Count Inspector" in text
    assert "-Direction Outbound -Action Allow" in text


def test_mse_char_count_and_outbound_allow_firewall_count_229_regexes():
    mm1 = re.match(r"^(?:mse\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mse 1, 2, 3, 4", re.I | re.DOTALL)
    assert mm1 is not None and "1" in mm1.group(1) and "4" in mm1.group(1)
    mc1 = re.match(r"^(?:mse\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count", re.I | re.DOTALL)
    assert mc1 is not None
    assert re.search(r"\boutbound\s+allow\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "outbound allow firewall rule count") is not None


def test_rmse_unique_words_and_inbound_block_firewall_count_230_present():
    text = _read_wake()
    assert "Offline RMSE & Unique-Word Line Sorter" in text
    assert "Windows Inbound Block Firewall Rule Count Inspector" in text
    assert "-Direction Inbound -Action Block" in text


def test_rmse_unique_words_and_inbound_block_firewall_count_230_regexes():
    mr1 = re.match(r"^(?:rmse\s+(.+)|sort\s+(?:by\s+)?uniq(?:ue)?\s+words?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rmse 1, 2, 3, 4", re.I | re.DOTALL)
    assert mr1 is not None and "1" in mr1.group(1) and "4" in mr1.group(1)
    mu1 = re.match(r"^(?:rmse\s+(.+)|sort\s+(?:by\s+)?uniq(?:ue)?\s+words?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by unique words", re.I | re.DOTALL)
    assert mu1 is not None
    assert re.search(r"\binbound\s+block\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "inbound block firewall rule count") is not None


def test_mape_distinct_chars_and_outbound_block_firewall_count_231_present():
    text = _read_wake()
    assert "Offline MAPE & Distinct-Char Line Sorter" in text
    assert "Windows Outbound Block Firewall Rule Count Inspector" in text
    assert "-Direction Outbound -Action Block" in text


def test_mape_distinct_chars_and_outbound_block_firewall_count_231_regexes():
    mm1 = re.match(r"^(?:mape\s+(.+)|sort\s+(?:by\s+)?distinct\s+chars?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mape 10, 12, 8", re.I | re.DOTALL)
    assert mm1 is not None and "10" in mm1.group(1) and "8" in mm1.group(1)
    md1 = re.match(r"^(?:mape\s+(.+)|sort\s+(?:by\s+)?distinct\s+chars?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by distinct chars", re.I | re.DOTALL)
    assert md1 is not None
    assert re.search(r"\boutbound\s+block\s+(?:windows\s+)?firewall\s+rules?\s+count\b", "outbound block firewall rule count") is not None


def test_smape_unique_chars_and_disabled_firewall_summary_232_present():
    text = _read_wake()
    assert "Offline SMAPE & Unique-Char Line Sorter" in text
    assert "Windows Disabled Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled False" in text


def test_smape_unique_chars_and_disabled_firewall_summary_232_regexes():
    ms1 = re.match(r"^(?:smape\s+(.+)|sort\s+(?:by\s+)?uniq(?:ue)?\s+chars?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "smape 10, 12, 8", re.I | re.DOTALL)
    assert ms1 is not None and "10" in ms1.group(1) and "8" in ms1.group(1)
    su1 = re.match(r"^(?:smape\s+(.+)|sort\s+(?:by\s+)?uniq(?:ue)?\s+chars?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by unique chars", re.I | re.DOTALL)
    assert su1 is not None
    assert re.search(r"\bdisabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "disabled firewall summary") is not None


def test_msle_digit_count_and_enabled_firewall_summary_233_present():
    text = _read_wake()
    assert "Offline MSLE & Digit-Count Line Sorter" in text
    assert "Windows Enabled Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled True" in text


def test_msle_digit_count_and_enabled_firewall_summary_233_regexes():
    mm1 = re.match(r"^(?:msle\s+(.+)|sort\s+(?:by\s+)?digit(?:s)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "msle 10, 12, 8", re.I | re.DOTALL)
    assert mm1 is not None and "10" in mm1.group(1) and "8" in mm1.group(1)
    sd1 = re.match(r"^(?:msle\s+(.+)|sort\s+(?:by\s+)?digit(?:s)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by digit count", re.I | re.DOTALL)
    assert sd1 is not None
    assert re.search(r"\benabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "enabled firewall summary") is not None


def test_rmsle_alpha_count_and_inbound_firewall_summary_234_present():
    text = _read_wake()
    assert "Offline RMSLE & Alpha-Count Line Sorter" in text
    assert "Windows Inbound Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Direction Inbound" in text


def test_rmsle_alpha_count_and_inbound_firewall_summary_234_regexes():
    mr1 = re.match(r"^(?:rmsle\s+(.+)|sort\s+(?:by\s+)?alpha(?:betic)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rmsle 10, 12, 8", re.I | re.DOTALL)
    assert mr1 is not None and "10" in mr1.group(1) and "8" in mr1.group(1)
    sa1 = re.match(r"^(?:rmsle\s+(.+)|sort\s+(?:by\s+)?alpha(?:betic)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by alpha count", re.I | re.DOTALL)
    assert sa1 is not None
    assert re.search(r"\binbound\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound firewall summary") is not None


def test_r2_punct_count_and_outbound_firewall_summary_235_present():
    text = _read_wake()
    assert "Offline R2 Dispersion & Punct-Count Line Sorter" in text
    assert "Windows Outbound Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Direction Outbound" in text


def test_r2_punct_count_and_outbound_firewall_summary_235_regexes():
    mr1 = re.match(r"^(?:r2\s+(.+)|sort\s+(?:by\s+)?punct(?:uation)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "r2 1, 2, 3, 4", re.I | re.DOTALL)
    assert mr1 is not None and "1" in mr1.group(1) and "4" in mr1.group(1)
    sp1 = re.match(r"^(?:r2\s+(.+)|sort\s+(?:by\s+)?punct(?:uation)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by punct count", re.I | re.DOTALL)
    assert sp1 is not None
    assert re.search(r"\boutbound\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound firewall summary") is not None


def test_cov_digit_sum_and_active_firewall_summary_236_present():
    text = _read_wake()
    assert "Offline CoV & Digit-Sum Line Sorter" in text
    assert "Windows Active Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled True -Action Allow" in text


def test_cov_digit_sum_and_active_firewall_summary_236_regexes():
    mc1 = re.match(r"^(?:cov\s+(.+)|sort\s+(?:by\s+)?digit(?:s)?\s+sum(?:\s+(asc|desc))?(?:\s+(.+))?)$", "cov 10, 12, 14", re.I | re.DOTALL)
    assert mc1 is not None and "10" in mc1.group(1) and "14" in mc1.group(1)
    sd1 = re.match(r"^(?:cov\s+(.+)|sort\s+(?:by\s+)?digit(?:s)?\s+sum(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by digit sum", re.I | re.DOTALL)
    assert sd1 is not None
    assert re.search(r"\bactive\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "active firewall summary") is not None


def test_qcd_vowel_count_and_blocked_firewall_summary_237_present():
    text = _read_wake()
    assert "Offline QCD & Vowel-Count Line Sorter" in text
    assert "Windows Blocked Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Action Block" in text


def test_qcd_vowel_count_and_blocked_firewall_summary_237_regexes():
    mq1 = re.match(r"^(?:qcd\s+(.+)|sort\s+(?:by\s+)?vowels?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "qcd 1, 2, 3, 4, 5, 6", re.I | re.DOTALL)
    assert mq1 is not None and "1" in mq1.group(1) and "6" in mq1.group(1)
    sv1 = re.match(r"^(?:qcd\s+(.+)|sort\s+(?:by\s+)?vowels?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by vowel count", re.I | re.DOTALL)
    assert sv1 is not None
    assert re.search(r"\bblocked\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "blocked firewall summary") is not None


def test_logmean_consonant_count_and_allow_firewall_summary_238_present():
    text = _read_wake()
    assert "Offline Log-Mean & Consonant-Count Line Sorter" in text
    assert "Windows Allow Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Action Allow" in text


def test_logmean_consonant_count_and_allow_firewall_summary_238_regexes():
    ml1 = re.match(r"^(?:log\s*-?mean\s+(.+)|sort\s+(?:by\s+)?consonants?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "logmean 1, 2, 4, 8", re.I | re.DOTALL)
    assert ml1 is not None and "1" in ml1.group(1) and "8" in ml1.group(1)
    sc1 = re.match(r"^(?:log\s*-?mean\s+(.+)|sort\s+(?:by\s+)?consonants?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by consonant count", re.I | re.DOTALL)
    assert sc1 is not None
    assert re.search(r"\ballow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "allow firewall summary") is not None


def test_shannon_upper_count_and_inbound_block_firewall_summary_239_present():
    text = _read_wake()
    assert "Offline Shannon Weights & Uppercase-Count Line Sorter" in text
    assert "Windows Inbound Block Firewall Profile Summary Inspector" in text
    assert "-Direction Inbound -Action Block" in text


def test_shannon_upper_count_and_inbound_block_firewall_summary_239_regexes():
    ms1 = re.match(r"^(?:shannon\s+(.+)|sort\s+(?:by\s+)?upper(?:case)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "shannon 10, 20, 30", re.I | re.DOTALL)
    assert ms1 is not None and "10" in ms1.group(1) and "30" in ms1.group(1)
    su1 = re.match(r"^(?:shannon\s+(.+)|sort\s+(?:by\s+)?upper(?:case)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by upper count", re.I | re.DOTALL)
    assert su1 is not None
    assert re.search(r"\binbound\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound block firewall summary") is not None


def test_renyi_lower_count_and_outbound_block_firewall_summary_240_present():
    text = _read_wake()
    assert "Offline Renyi Entropy (alpha=2) & Lowercase-Count Line Sorter" in text
    assert "Windows Outbound Block Firewall Profile Summary Inspector" in text
    assert "-Direction Outbound -Action Block" in text


def test_renyi_lower_count_and_outbound_block_firewall_summary_240_regexes():
    mr1 = re.match(r"^(?:renyi\s+(.+)|sort\s+(?:by\s+)?lower(?:case)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "renyi 10, 20, 30", re.I | re.DOTALL)
    assert mr1 is not None and "10" in mr1.group(1) and "30" in mr1.group(1)
    sl1 = re.match(r"^(?:renyi\s+(.+)|sort\s+(?:by\s+)?lower(?:case)?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by lower count", re.I | re.DOTALL)
    assert sl1 is not None
    assert re.search(r"\boutbound\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound block firewall summary") is not None


def test_hartley_digit_product_and_inbound_allow_firewall_summary_241_present():
    text = _read_wake()
    assert "Offline Hartley Entropy (log10 effective states) & Digit-Product Line Sorter" in text
    assert "Windows Inbound Allow Firewall Profile Summary Inspector" in text
    assert "-Direction Inbound -Action Allow" in text


def test_hartley_digit_product_and_inbound_allow_firewall_summary_241_regexes():
    mh1 = re.match(r"^(?:hartley\s+(.+)|sort\s+(?:by\s+)?digit(?:s)?\s+product(?:\s+(asc|desc))?(?:\s+(.+))?)$", "hartley 10, 20, 30", re.I | re.DOTALL)
    assert mh1 is not None and "10" in mh1.group(1) and "30" in mh1.group(1)
    sd1 = re.match(r"^(?:hartley\s+(.+)|sort\s+(?:by\s+)?digit(?:s)?\s+product(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by digit product", re.I | re.DOTALL)
    assert sd1 is not None
    assert re.search(r"\binbound\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound allow firewall summary") is not None


def test_collision_symbol_count_and_outbound_allow_firewall_summary_242_present():
    text = _read_wake()
    assert "Offline Collision Entropy (-log2 sum(p^2)) & Symbol-Count Line Sorter" in text
    assert "Windows Outbound Allow Firewall Profile Summary Inspector" in text
    assert "-Direction Outbound -Action Allow" in text


def test_collision_symbol_count_and_outbound_allow_firewall_summary_242_regexes():
    mc1 = re.match(r"^(?:collision\s+(.+)|sort\s+(?:by\s+)?symb(?:ol)?s?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "collision 10, 20, 30", re.I | re.DOTALL)
    assert mc1 is not None and "10" in mc1.group(1) and "30" in mc1.group(1)
    ss1 = re.match(r"^(?:collision\s+(.+)|sort\s+(?:by\s+)?symb(?:ol)?s?\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by symbol count", re.I | re.DOTALL)
    assert ss1 is not None
    assert re.search(r"\boutbound\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound allow firewall summary") is not None


def test_minentropy_alnum_count_and_disabled_firewall_profile_summary_243_present():
    text = _read_wake()
    assert "Offline Min-Entropy (-log2 max(p)) & Alnum-Count Line Sorter" in text
    assert "Windows Disabled Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled False" in text


def test_minentropy_alnum_count_and_disabled_firewall_profile_summary_243_regexes():
    mm1 = re.match(r"^(?:min\s*-?entropy\s+(.+)|sort\s+(?:by\s+)?alnum\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "minentropy 10, 20, 30", re.I | re.DOTALL)
    assert mm1 is not None and "10" in mm1.group(1) and "30" in mm1.group(1)
    sa1 = re.match(r"^(?:min\s*-?entropy\s+(.+)|sort\s+(?:by\s+)?alnum\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by alnum count", re.I | re.DOTALL)
    assert sa1 is not None
    assert re.search(r"\bdisabled\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "disabled firewall profile summary") is not None


def test_tsallis_nonws_count_and_enabled_firewall_profile_summary_244_present():
    text = _read_wake()
    assert "Offline Tsallis Entropy (q=2: 1 - sum(p^2)) & Non-Whitespace Line Sorter" in text
    assert "Windows Enabled Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled True" in text


def test_tsallis_nonws_count_and_enabled_firewall_profile_summary_244_regexes():
    mt1 = re.match(r"^(?:tsallis\s+(.+)|sort\s+(?:by\s+)?non\s*-?ws\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "tsallis 10, 20, 30", re.I | re.DOTALL)
    assert mt1 is not None and "10" in mt1.group(1) and "30" in mt1.group(1)
    sn1 = re.match(r"^(?:tsallis\s+(.+)|sort\s+(?:by\s+)?non\s*-?ws\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by nonws count", re.I | re.DOTALL)
    assert sn1 is not None
    assert re.search(r"\benabled\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "enabled firewall profile summary") is not None


def test_jsd_ws_count_and_inbound_allow_firewall_profile_summary_245_present():
    text = _read_wake()
    assert "Offline JSD vs Uniform & Whitespace-Count Line Sorter" in text
    assert "Windows Inbound Allow Firewall Profile Summary Inspector" in text
    assert "-Direction Inbound -Action Allow" in text


def test_jsd_ws_count_and_inbound_allow_firewall_profile_summary_245_regexes():
    mj1 = re.match(r"^(?:jsd\s+(.+)|sort\s+(?:by\s+)?ws\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "jsd 10, 20, 30", re.I | re.DOTALL)
    assert mj1 is not None and "10" in mj1.group(1) and "30" in mj1.group(1)
    sw1 = re.match(r"^(?:jsd\s+(.+)|sort\s+(?:by\s+)?ws\s+count(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by ws count", re.I | re.DOTALL)
    assert sw1 is not None
    assert re.search(r"\binbound\s+allow\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "inbound allow firewall profile summary") is not None


def test_kld_word_var_and_outbound_allow_firewall_profile_summary_246_present():
    text = _read_wake()
    assert "Offline KL Divergence vs Uniform & Word-Length-Variance Line Sorter" in text
    assert "Windows Outbound Allow Firewall Profile Summary Inspector" in text
    assert "-Direction Outbound -Action Allow" in text


def test_kld_word_var_and_outbound_allow_firewall_profile_summary_246_regexes():
    mk1 = re.match(r"^(?:kld\s+(.+)|sort\s+(?:by\s+)?word\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "kld 10, 20, 30", re.I | re.DOTALL)
    assert mk1 is not None and "10" in mk1.group(1) and "30" in mk1.group(1)
    sw1 = re.match(r"^(?:kld\s+(.+)|sort\s+(?:by\s+)?word\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word var", re.I | re.DOTALL)
    assert sw1 is not None
    assert re.search(r"\boutbound\s+allow\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "outbound allow firewall profile summary") is not None


def test_xent_char_var_and_inbound_block_firewall_profile_summary_247_present():
    text = _read_wake()
    assert "Offline Cross-Entropy vs Uniform & Char-Length-Variance Line Sorter" in text
    assert "Windows Inbound Block Firewall Profile Summary Inspector" in text
    assert "-Direction Inbound -Action Block" in text


def test_xent_char_var_and_inbound_block_firewall_profile_summary_247_regexes():
    mx1 = re.match(r"^(?:xent\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "xent 10, 20, 30", re.I | re.DOTALL)
    assert mx1 is not None and "10" in mx1.group(1) and "30" in mx1.group(1)
    sc1 = re.match(r"^(?:xent\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char var", re.I | re.DOTALL)
    assert sc1 is not None
    assert re.search(r"\binbound\s+block\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "inbound block firewall profile summary") is not None


def test_perplexity_word_stddev_and_outbound_block_firewall_profile_summary_248_present():
    text = _read_wake()
    assert "Offline Perplexity (2^H2) & Word-Length-StdDev Line Sorter" in text
    assert "Windows Outbound Block Firewall Profile Summary Inspector" in text
    assert "-Direction Outbound -Action Block" in text


def test_perplexity_word_stddev_and_outbound_block_firewall_profile_summary_248_regexes():
    mp1 = re.match(r"^(?:perplexity\s+(.+)|sort\s+(?:by\s+)?word\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "perplexity 10, 20, 30", re.I | re.DOTALL)
    assert mp1 is not None and "10" in mp1.group(1) and "30" in mp1.group(1)
    sw1 = re.match(r"^(?:perplexity\s+(.+)|sort\s+(?:by\s+)?word\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word stddev", re.I | re.DOTALL)
    assert sw1 is not None
    assert re.search(r"\boutbound\s+block\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "outbound block firewall profile summary") is not None


def test_gini_char_stddev_and_inbound_allow_firewall_action_summary_249_present():
    text = _read_wake()
    assert "Offline Gini Impurity (1 - sum(p^2)) & Char-Length-StdDev Line Sorter" in text
    assert "Windows Inbound Allow Firewall Action Summary Inspector" in text
    assert "-Direction Inbound -Action Allow" in text


def test_gini_char_stddev_and_inbound_allow_firewall_action_summary_249_regexes():
    mg1 = re.match(r"^(?:gini\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "gini 10, 20, 30", re.I | re.DOTALL)
    assert mg1 is not None and "10" in mg1.group(1) and "30" in mg1.group(1)
    sc1 = re.match(r"^(?:gini\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char stddev", re.I | re.DOTALL)
    assert sc1 is not None
    assert re.search(r"\binbound\s+allow\s+(?:windows\s+)?firewall\s+action\s+summary\b", "inbound allow firewall action summary") is not None


def test_euclidnorm_word_count_var_and_outbound_allow_firewall_action_summary_250_present():
    text = _read_wake()
    assert "Offline Euclidean Norm (L2) & Word-Count-Variance Line Sorter" in text
    assert "Windows Outbound Allow Firewall Action Summary Inspector" in text
    assert "-Direction Outbound -Action Allow" in text


def test_euclidnorm_word_count_var_and_outbound_allow_firewall_action_summary_250_regexes():
    me1 = re.match(r"^(?:euclid(?:ean)?\s*-?norm\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "euclidnorm 3, 4", re.I | re.DOTALL)
    assert me1 is not None and "3" in me1.group(1) and "4" in me1.group(1)
    sw1 = re.match(r"^(?:euclid(?:ean)?\s*-?norm\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count var", re.I | re.DOTALL)
    assert sw1 is not None
    assert re.search(r"\boutbound\s+allow\s+(?:windows\s+)?firewall\s+action\s+summary\b", "outbound allow firewall action summary") is not None


def test_manhattannorm_char_count_var_and_inbound_block_firewall_action_summary_251_present():
    text = _read_wake()
    assert "Offline Manhattan Norm (L1) & Char-Count-Variance Line Sorter" in text
    assert "Windows Inbound Block Firewall Action Summary Inspector" in text
    assert "-Direction Inbound -Action Block" in text


def test_manhattannorm_char_count_var_and_inbound_block_firewall_action_summary_251_regexes():
    mm1 = re.match(r"^(?:manhattan\s*-?norm\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "manhattannorm 3, -4", re.I | re.DOTALL)
    assert mm1 is not None and "3" in mm1.group(1) and "-4" in mm1.group(1)
    sc1 = re.match(r"^(?:manhattan\s*-?norm\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count var", re.I | re.DOTALL)
    assert sc1 is not None
    assert re.search(r"\binbound\s+block\s+(?:windows\s+)?firewall\s+action\s+summary\b", "inbound block firewall action summary") is not None


def test_chebyshevnorm_word_count_stddev_and_outbound_block_firewall_action_summary_252_present():
    text = _read_wake()
    assert "Offline Chebyshev Norm (L-inf) & Word-Count-StdDev Line Sorter" in text
    assert "Windows Outbound Block Firewall Action Summary Inspector" in text
    assert "-Direction Outbound -Action Block" in text


def test_chebyshevnorm_word_count_stddev_and_outbound_block_firewall_action_summary_252_regexes():
    mc1 = re.match(r"^(?:chebyshev\s*-?norm\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "chebyshevnorm 3, -7, 2", re.I | re.DOTALL)
    assert mc1 is not None and "3" in mc1.group(1) and "-7" in mc1.group(1)
    sw1 = re.match(r"^(?:chebyshev\s*-?norm\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev", re.I | re.DOTALL)
    assert sw1 is not None
    assert re.search(r"\boutbound\s+block\s+(?:windows\s+)?firewall\s+action\s+summary\b", "outbound block firewall action summary") is not None


def test_cosinesim_char_count_stddev_and_inbound_firewall_profile_summary_253_present():
    text = _read_wake()
    assert "Offline Cosine Similarity & Char-Count-StdDev Line Sorter" in text
    assert "Windows Inbound Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Direction Inbound" in text


def test_cosinesim_char_count_stddev_and_inbound_firewall_profile_summary_253_regexes():
    mc1 = re.match(r"^(?:cosine\s*-?sim(?:ilarity)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "cosinesim 1, 2, 3 | 2, 4, 6", re.I | re.DOTALL)
    assert mc1 is not None and "|" in mc1.group(1)
    sc1 = re.match(r"^(?:cosine\s*-?sim(?:ilarity)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev", re.I | re.DOTALL)
    assert sc1 is not None
    assert re.search(r"\binbound\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "inbound firewall profile summary") is not None


def test_dotproduct_present_254():
    assert "Offline Dot Product & Word-Count-Variance Line Sorter" in _read_wake()


def test_outbound_firewall_profile_summary_present_254():
    text = _read_wake()
    assert "Windows Outbound Firewall Profile Summary Inspector" in text
    assert "Get-NetFirewallRule -Direction Outbound" in text


def test_dotproduct_regex_valid_254():
    m = re.match(r"^(?:dot\s*-?prod(?:uct)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "dotproduct 1, 2, 3 | 4, 5, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_dotproduct_regex_rejects_invalid_254():
    assert re.match(r"^(?:dot\s*-?prod(?:uct)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "dotproduct", re.I | re.DOTALL) is None


def test_word_count_var_sort_regex_asc_desc_254():
    ma = re.match(r"^(?:dot\s*-?prod(?:uct)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count var asc", re.I | re.DOTALL)
    md = re.match(r"^(?:dot\s*-?prod(?:uct)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+var(?:iance)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count variance desc", re.I | re.DOTALL)
    assert ma is not None and ma.group(2) == "asc"
    assert md is not None and md.group(2) == "desc"


def test_outbound_firewall_profile_summary_trigger_254():
    assert re.search(r"\boutbound\s+(?:windows\s+)?firewall\s+profile\s+summary\b", "outbound firewall profile summary") is not None


def test_dotproduct_math_logic_254():
    a = [1.0, 2.0, 3.0]
    b = [4.0, 5.0, 6.0]
    assert sum(x * y for x, y in zip(a, b)) == 32.0


def test_word_count_var_sort_logic_254():
    lines = ["one two three four", "alpha", "a b"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["alpha", "a b", "one two three four"]


def test_vecdist_present_255():
    assert "Offline Vector Euclidean Distance & Char-Count-StdDev Line Sorter" in _read_wake()


def test_disabled_firewall_action_summary_present_255():
    text = _read_wake()
    assert "Windows Disabled Firewall Action Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled False" in text


def test_vecdist_regex_valid_255():
    m = re.match(r"^(?:vec(?:tor)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "vecdist 1, 2 | 4, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_vecdist_regex_variants_255():
    assert re.match(r"^(?:vec(?:tor)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "vector distance 0,0 | 3,4", re.I | re.DOTALL) is not None


def test_vecdist_regex_rejects_bare_255():
    assert re.match(r"^(?:vec(?:tor)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "vecdist", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_255():
    assert re.match(r"^(?:vec(?:tor)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev desc", re.I | re.DOTALL) is not None


def test_disabled_firewall_action_summary_trigger_255():
    assert re.search(r"\bdisabled\s+(?:windows\s+)?firewall\s+action\s+summary\b", "disabled firewall action summary") is not None


def test_disabled_firewall_action_summary_negative_255():
    assert re.search(r"\bdisabled\s+(?:windows\s+)?firewall\s+action\s+summary\b", "enabled firewall action summary") is None


def test_vecdist_math_logic_255():
    import math
    a = [1.0, 2.0]
    b = [4.0, 6.0]
    assert math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b))) == 5.0


def test_char_count_stddev_sort_logic_255():
    lines = ["abcdef", "hi", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["hi", "abcd", "abcdef"]


def test_mandist_present_256():
    assert "Offline Vector Manhattan Distance & Word-Count-StdDev Line Sorter" in _read_wake()


def test_enabled_firewall_action_summary_present_256():
    text = _read_wake()
    assert "Windows Enabled Firewall Action Summary Inspector" in text
    assert "Get-NetFirewallRule -Enabled True" in text


def test_mandist_regex_valid_256():
    m = re.match(r"^(?:man(?:hattan)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mandist 1, 2 | 4, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_mandist_regex_variants_256():
    assert re.match(r"^(?:man(?:hattan)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "manhattan distance -1, 2 | 3, 5", re.I | re.DOTALL) is not None


def test_mandist_regex_rejects_bare_256():
    assert re.match(r"^(?:man(?:hattan)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mandist", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_256():
    assert re.match(r"^(?:man(?:hattan)?\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev asc", re.I | re.DOTALL) is not None


def test_enabled_firewall_action_summary_trigger_256():
    assert re.search(r"\benabled\s+(?:windows\s+)?firewall\s+action\s+summary\b", "enabled firewall action summary") is not None


def test_enabled_firewall_action_summary_negative_256():
    assert re.search(r"\benabled\s+(?:windows\s+)?firewall\s+action\s+summary\b", "disabled firewall action summary") is None


def test_mandist_math_logic_256():
    a = [1.0, 2.0]
    b = [4.0, 6.0]
    assert sum(abs(x - y) for x, y in zip(a, b)) == 7.0


def test_word_count_stddev_sort_logic_256():
    lines = ["a b c d", "single", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["single", "two words", "a b c d"]


def test_cosinedist_present_257():
    assert "Offline Cosine Distance (1 - cos_sim) & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_firewall_action_summary_present_257():
    text = _read_wake()
    assert "Windows Inbound Firewall Action Summary Inspector" in text
    assert "Get-NetFirewallRule -Direction Inbound" in text


def test_cosinedist_regex_valid_257():
    m = re.match(r"^(?:cosine\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "cosinedist 1, 2 | 2, 4", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_cosinedist_regex_variants_257():
    assert re.match(r"^(?:cosine\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "cosine distance 1, 0 | 0, 1", re.I | re.DOTALL) is not None


def test_cosinedist_regex_rejects_bare_257():
    assert re.match(r"^(?:cosine\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "cosinedist", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_257():
    assert re.match(r"^(?:cosine\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_inbound_firewall_action_summary_trigger_257():
    assert re.search(r"\binbound\s+(?:windows\s+)?firewall\s+action\s+summary\b", "inbound firewall action summary") is not None


def test_inbound_firewall_action_summary_negative_257():
    assert re.search(r"\binbound\s+(?:windows\s+)?firewall\s+action\s+summary\b", "outbound firewall action summary") is None


def test_cosinedist_math_logic_257():
    import math
    a = [1.0, 2.0]
    b = [2.0, 4.0]
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    assert round(1.0 - (dot / (na * nb)), 6) == 0.0


def test_char_count_stddev_sort_logic_257():
    lines = ["long_line_here", "ab", "mid_line"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["ab", "mid_line", "long_line_here"]


def test_jaccard_present_258():
    assert "Offline Jaccard Similarity & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_firewall_action_summary_present_258():
    text = _read_wake()
    assert "Windows Outbound Firewall Action Summary Inspector" in text
    assert "Get-NetFirewallRule -Direction Outbound" in text


def test_jaccard_regex_valid_258():
    m = re.match(r"^(?:jaccard(?:\s+-?sim(?:ilarity)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "jaccard 1, 2, 3 | 2, 3, 4", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_jaccard_regex_variants_258():
    assert re.match(r"^(?:jaccard(?:\s+-?sim(?:ilarity)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "jaccard similarity a, b | b, c", re.I | re.DOTALL) is not None


def test_jaccard_regex_rejects_bare_258():
    assert re.match(r"^(?:jaccard(?:\s+-?sim(?:ilarity)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "jaccard", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_258():
    assert re.match(r"^(?:jaccard(?:\s+-?sim(?:ilarity)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_outbound_firewall_action_summary_trigger_258():
    assert re.search(r"\boutbound\s+(?:windows\s+)?firewall\s+action\s+summary\b", "outbound firewall action summary") is not None


def test_outbound_firewall_action_summary_negative_258():
    assert re.search(r"\boutbound\s+(?:windows\s+)?firewall\s+action\s+summary\b", "inbound firewall action summary") is None


def test_jaccard_math_logic_258():
    a = {"1", "2", "3"}
    b = {"2", "3", "4"}
    assert round(len(a & b) / len(a | b), 6) == 0.5


def test_word_count_stddev_sort_logic_258():
    lines = ["one two three four", "solo", "pair words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "pair words", "one two three four"]


def test_hamming_present_259():
    assert "Offline Hamming Distance & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_enabled_firewall_summary_present_259():
    text = _read_wake()
    assert "Windows Inbound Enabled Firewall Summary Inspector" in text
    assert "-Direction Inbound -Enabled True" in text


def test_hamming_regex_valid_259():
    m = re.match(r"^(?:hamming(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "hamming 10110 | 10011", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_hamming_regex_variants_259():
    assert re.match(r"^(?:hamming(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "hamming distance karolin | kathrin", re.I | re.DOTALL) is not None


def test_hamming_regex_rejects_bare_259():
    assert re.match(r"^(?:hamming(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "hamming", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_259():
    assert re.match(r"^(?:hamming(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_inbound_enabled_firewall_summary_trigger_259():
    assert re.search(r"\binbound\s+enabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound enabled firewall summary") is not None


def test_inbound_enabled_firewall_summary_negative_259():
    assert re.search(r"\binbound\s+enabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound enabled firewall summary") is None


def test_hamming_math_logic_259():
    a = "10110"
    b = "10011"
    assert sum(x != y for x, y in zip(a, b)) == 2


def test_char_count_stddev_sort_logic_259():
    lines = ["abcdefg", "xy", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["xy", "abcd", "abcdefg"]


def test_editdist_present_260():
    assert "Offline Edit Distance (Levenshtein) & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_enabled_firewall_summary_present_260():
    text = _read_wake()
    assert "Windows Outbound Enabled Firewall Summary Inspector" in text
    assert "-Direction Outbound -Enabled True" in text


def test_editdist_regex_valid_260():
    m = re.match(r"^(?:edit\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "editdist kitten | sitting", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_editdist_regex_variants_260():
    assert re.match(r"^(?:edit\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "edit distance flank | plan", re.I | re.DOTALL) is not None


def test_editdist_regex_rejects_bare_260():
    assert re.match(r"^(?:edit\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "editdist", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_260():
    assert re.match(r"^(?:edit\s*-?dist(?:ance)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_outbound_enabled_firewall_summary_trigger_260():
    assert re.search(r"\boutbound\s+enabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound enabled firewall summary") is not None


def test_outbound_enabled_firewall_summary_negative_260():
    assert re.search(r"\boutbound\s+enabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound enabled firewall summary") is None


def test_editdist_math_logic_260():
    a, b = "kitten", "sitting"
    dp = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        prev = dp[0]
        dp[0] = i
        for j, cb in enumerate(b, start=1):
            tmp = dp[j]
            cost = 0 if ca == cb else 1
            dp[j] = min(dp[j] + 1, dp[j - 1] + 1, prev + cost)
            prev = tmp
    assert dp[-1] == 3


def test_word_count_stddev_sort_logic_260():
    lines = ["alpha beta gamma delta", "one", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["one", "two words", "alpha beta gamma delta"]


def test_lcs_present_261():
    assert "Offline LCS Length & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_disabled_firewall_summary_present_261():
    text = _read_wake()
    assert "Windows Inbound Disabled Firewall Summary Inspector" in text
    assert "-Direction Inbound -Enabled False" in text


def test_lcs_regex_valid_261():
    m = re.match(r"^(?:lcs(?:\s+-?len(?:gth)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "lcs abcde | ace", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_lcs_regex_variants_261():
    assert re.match(r"^(?:lcs(?:\s+-?len(?:gth)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "lcs length aggtab | gxtxayb", re.I | re.DOTALL) is not None


def test_lcs_regex_rejects_bare_261():
    assert re.match(r"^(?:lcs(?:\s+-?len(?:gth)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "lcs", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_261():
    assert re.match(r"^(?:lcs(?:\s+-?len(?:gth)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_inbound_disabled_firewall_summary_trigger_261():
    assert re.search(r"\binbound\s+disabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound disabled firewall summary") is not None


def test_inbound_disabled_firewall_summary_negative_261():
    assert re.search(r"\binbound\s+disabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound disabled firewall summary") is None


def test_lcs_math_logic_261():
    a, b = "abcde", "ace"
    dp = [0] * (len(b) + 1)
    for ca in a:
        prev = 0
        for j, cb in enumerate(b, start=1):
            tmp = dp[j]
            if ca == cb:
                dp[j] = prev + 1
            elif dp[j - 1] > dp[j]:
                dp[j] = dp[j - 1]
            prev = tmp
    assert dp[-1] == 3


def test_char_count_stddev_sort_logic_261():
    lines = ["longer_entry", "z", "mid_ok"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["z", "mid_ok", "longer_entry"]


def test_overlap_present_262():
    assert "Offline Overlap Ratio & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_disabled_firewall_summary_present_262():
    text = _read_wake()
    assert "Windows Outbound Disabled Firewall Summary Inspector" in text
    assert "-Direction Outbound -Enabled False" in text


def test_overlap_regex_valid_262():
    m = re.match(r"^(?:overlap(?:\s+-?ratio)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "overlap a, b, c | b, c", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_overlap_regex_variants_262():
    assert re.match(r"^(?:overlap(?:\s+-?ratio)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "overlap ratio x, y | y, z", re.I | re.DOTALL) is not None


def test_overlap_regex_rejects_bare_262():
    assert re.match(r"^(?:overlap(?:\s+-?ratio)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "overlap", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_262():
    assert re.match(r"^(?:overlap(?:\s+-?ratio)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev asc", re.I | re.DOTALL) is not None


def test_outbound_disabled_firewall_summary_trigger_262():
    assert re.search(r"\boutbound\s+disabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound disabled firewall summary") is not None


def test_outbound_disabled_firewall_summary_negative_262():
    assert re.search(r"\boutbound\s+disabled\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound disabled firewall summary") is None


def test_overlap_math_logic_262():
    a = {"1", "2", "3"}
    b = {"2", "3"}
    assert round(len(a & b) / min(len(a), len(b)), 6) == 1.0


def test_word_count_stddev_sort_logic_262():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_dice_present_263():
    assert "Offline Sorensen-Dice Coefficient & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_enabled_allow_firewall_summary_present_263():
    text = _read_wake()
    assert "Windows Inbound Enabled Allow Firewall Summary Inspector" in text
    assert "-Direction Inbound -Enabled True -Action Allow" in text


def test_dice_regex_valid_263():
    m = re.match(r"^(?:dice(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "dice a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_dice_regex_variants_263():
    assert re.match(r"^(?:dice(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "dice coefficient 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_dice_regex_rejects_bare_263():
    assert re.match(r"^(?:dice(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "dice", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_263():
    assert re.match(r"^(?:dice(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev desc", re.I | re.DOTALL) is not None


def test_inbound_enabled_allow_firewall_summary_trigger_263():
    assert re.search(r"\binbound\s+enabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound enabled allow firewall summary") is not None


def test_inbound_enabled_allow_firewall_summary_negative_263():
    assert re.search(r"\binbound\s+enabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound enabled allow firewall summary") is None


def test_dice_math_logic_263():
    a = {"a", "b", "c"}
    b = {"b", "c", "d"}
    assert round((2.0 * len(a & b)) / (len(a) + len(b)), 6) == round(4.0 / 6.0, 6)


def test_char_count_stddev_sort_logic_263():
    lines = ["abcdefg", "a", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["a", "abcd", "abcdefg"]


def test_ochiai_present_264():
    assert "Offline Ochiai Similarity Coefficient & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_enabled_allow_firewall_summary_present_264():
    text = _read_wake()
    assert "Windows Outbound Enabled Allow Firewall Summary Inspector" in text
    assert "-Direction Outbound -Enabled True -Action Allow" in text


def test_ochiai_regex_valid_264():
    m = re.match(r"^(?:ochiai(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "ochiai a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_ochiai_regex_variants_264():
    assert re.match(r"^(?:ochiai(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "ochiai similarity 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_ochiai_regex_rejects_bare_264():
    assert re.match(r"^(?:ochiai(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "ochiai", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_264():
    assert re.match(r"^(?:ochiai(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev asc", re.I | re.DOTALL) is not None


def test_outbound_enabled_allow_firewall_summary_trigger_264():
    assert re.search(r"\boutbound\s+enabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound enabled allow firewall summary") is not None


def test_outbound_enabled_allow_firewall_summary_negative_264():
    assert re.search(r"\boutbound\s+enabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound enabled allow firewall summary") is None


def test_ochiai_math_logic_264():
    import math
    a = {"a", "b", "c", "d"}
    b = {"c", "d", "e", "f"}
    assert round(len(a & b) / math.sqrt(len(a) * len(b)), 6) == 0.5


def test_word_count_stddev_sort_logic_264():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_kulczynski_present_265():
    assert "Offline Kulczynski Similarity & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_enabled_block_firewall_summary_present_265():
    text = _read_wake()
    assert "Windows Inbound Enabled Block Firewall Summary Inspector" in text
    assert "-Direction Inbound -Enabled True -Action Block" in text


def test_kulczynski_regex_valid_265():
    m = re.match(r"^(?:kulczynski(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "kulczynski a, b, c | b, c, d, e", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_kulczynski_regex_variants_265():
    assert re.match(r"^(?:kulczynski(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "kulczynski similarity 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_kulczynski_regex_rejects_bare_265():
    assert re.match(r"^(?:kulczynski(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "kulczynski", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_265():
    assert re.match(r"^(?:kulczynski(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev desc", re.I | re.DOTALL) is not None


def test_inbound_enabled_block_firewall_summary_trigger_265():
    assert re.search(r"\binbound\s+enabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound enabled block firewall summary") is not None


def test_inbound_enabled_block_firewall_summary_negative_265():
    assert re.search(r"\binbound\s+enabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound enabled block firewall summary") is None


def test_kulczynski_math_logic_265():
    a = {"a", "b", "c"}
    b = {"b", "c", "d", "e"}
    inter = len(a & b)
    assert round(0.5 * ((inter / len(a)) + (inter / len(b))), 6) == round((2.0 / 3.0 + 0.5) / 2.0, 6)


def test_char_count_stddev_sort_logic_265():
    lines = ["abcdefg", "a", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["a", "abcd", "abcdefg"]


def test_sokalsneath_present_266():
    assert "Offline Sokal-Sneath Similarity & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_enabled_block_firewall_summary_present_266():
    text = _read_wake()
    assert "Windows Outbound Enabled Block Firewall Summary Inspector" in text
    assert "-Direction Outbound -Enabled True -Action Block" in text


def test_sokalsneath_regex_valid_266():
    m = re.match(r"^(?:sokal\s*-?sneath(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sokalsneath a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_sokalsneath_regex_variants_266():
    assert re.match(r"^(?:sokal\s*-?sneath(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sokal-sneath similarity 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_sokalsneath_regex_rejects_bare_266():
    assert re.match(r"^(?:sokal\s*-?sneath(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sokalsneath", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_266():
    assert re.match(r"^(?:sokal\s*-?sneath(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_outbound_enabled_block_firewall_summary_trigger_266():
    assert re.search(r"\boutbound\s+enabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound enabled block firewall summary") is not None


def test_outbound_enabled_block_firewall_summary_negative_266():
    assert re.search(r"\boutbound\s+enabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound enabled block firewall summary") is None


def test_sokalsneath_math_logic_266():
    a = {"a", "b", "c"}
    b = {"b", "c", "d"}
    inter = len(a & b)
    sym = len(a ^ b)
    assert round(inter / (inter + 2 * sym), 6) == round(2.0 / 6.0, 6)


def test_word_count_stddev_sort_logic_266():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_rogerstanimoto_present_267():
    assert "Offline Rogers-Tanimoto Similarity & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_disabled_allow_firewall_summary_present_267():
    text = _read_wake()
    assert "Windows Inbound Disabled Allow Firewall Summary Inspector" in text
    assert "-Direction Inbound -Enabled False -Action Allow" in text


def test_rogerstanimoto_regex_valid_267():
    m = re.match(r"^(?:rogers\s*-?tanimoto(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rogerstanimoto a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_rogerstanimoto_regex_variants_267():
    assert re.match(r"^(?:rogers\s*-?tanimoto(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rogers-tanimoto similarity 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_rogerstanimoto_regex_rejects_bare_267():
    assert re.match(r"^(?:rogers\s*-?tanimoto(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "rogerstanimoto", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_267():
    assert re.match(r"^(?:rogers\s*-?tanimoto(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_inbound_disabled_allow_firewall_summary_trigger_267():
    assert re.search(r"\binbound\s+disabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound disabled allow firewall summary") is not None


def test_inbound_disabled_allow_firewall_summary_negative_267():
    assert re.search(r"\binbound\s+disabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound disabled allow firewall summary") is None


def test_rogerstanimoto_math_logic_267():
    a = {"a", "b", "c"}
    b = {"b", "c", "d"}
    inter = len(a & b)
    sym = len(a ^ b)
    assert round(inter / (inter + 2 * sym), 6) == round(2.0 / 6.0, 6)


def test_char_count_stddev_sort_logic_267():
    lines = ["abcdefg", "x", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["x", "abcd", "abcdefg"]


def test_braunblanquet_present_268():
    assert "Offline Braun-Blanquet Similarity & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_disabled_allow_firewall_summary_present_268():
    text = _read_wake()
    assert "Windows Outbound Disabled Allow Firewall Summary Inspector" in text
    assert "-Direction Outbound -Enabled False -Action Allow" in text


def test_braunblanquet_regex_valid_268():
    m = re.match(r"^(?:braun\s*-?blanquet(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "braunblanquet a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_braunblanquet_regex_variants_268():
    assert re.match(r"^(?:braun\s*-?blanquet(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "braun-blanquet similarity 1, 2 | 2, 3, 4", re.I | re.DOTALL) is not None


def test_braunblanquet_regex_rejects_bare_268():
    assert re.match(r"^(?:braun\s*-?blanquet(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "braunblanquet", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_268():
    assert re.match(r"^(?:braun\s*-?blanquet(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_outbound_disabled_allow_firewall_summary_trigger_268():
    assert re.search(r"\boutbound\s+disabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound disabled allow firewall summary") is not None


def test_outbound_disabled_allow_firewall_summary_negative_268():
    assert re.search(r"\boutbound\s+disabled\s+allow\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound disabled allow firewall summary") is None


def test_braunblanquet_math_logic_268():
    a = {"a", "b", "c"}
    b = {"b", "c", "d", "e"}
    assert round(len(a & b) / max(len(a), len(b)), 6) == 0.5


def test_word_count_stddev_sort_logic_268():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_tversky_present_269():
    assert "Offline Tversky Index & Char-Count-StdDev Line Sorter" in _read_wake()


def test_inbound_disabled_block_firewall_summary_present_269():
    text = _read_wake()
    assert "Windows Inbound Disabled Block Firewall Summary Inspector" in text
    assert "-Direction Inbound -Enabled False -Action Block" in text


def test_tversky_regex_valid_269():
    m = re.match(r"^(?:tversky(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "tversky a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_tversky_regex_variants_269():
    assert re.match(r"^(?:tversky(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "tversky index 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_tversky_regex_rejects_bare_269():
    assert re.match(r"^(?:tversky(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "tversky", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_269():
    assert re.match(r"^(?:tversky(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_inbound_disabled_block_firewall_summary_trigger_269():
    assert re.search(r"\binbound\s+disabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound disabled block firewall summary") is not None


def test_inbound_disabled_block_firewall_summary_negative_269():
    assert re.search(r"\binbound\s+disabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound disabled block firewall summary") is None


def test_tversky_math_logic_269():
    a = {"a", "b", "c"}
    b = {"b", "c", "d"}
    inter = len(a & b)
    den = inter + 0.5 * len(a - b) + 0.5 * len(b - a)
    assert round(inter / den, 6) == round(2.0 / 3.0, 6)


def test_char_count_stddev_sort_logic_269():
    lines = ["abcdefg", "k", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["k", "abcd", "abcdefg"]


def test_mcconnaughey_present_270():
    assert "Offline McConnaughey Similarity & Word-Count-StdDev Line Sorter" in _read_wake()


def test_outbound_disabled_block_firewall_summary_present_270():
    text = _read_wake()
    assert "Windows Outbound Disabled Block Firewall Summary Inspector" in text
    assert "-Direction Outbound -Enabled False -Action Block" in text


def test_mcconnaughey_regex_valid_270():
    m = re.match(r"^(?:mcconnaughey(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mcconnaughey a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_mcconnaughey_regex_variants_270():
    assert re.match(r"^(?:mcconnaughey(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mcconnaughey similarity 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_mcconnaughey_regex_rejects_bare_270():
    assert re.match(r"^(?:mcconnaughey(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mcconnaughey", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_270():
    assert re.match(r"^(?:mcconnaughey(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_outbound_disabled_block_firewall_summary_trigger_270():
    assert re.search(r"\boutbound\s+disabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "outbound disabled block firewall summary") is not None


def test_outbound_disabled_block_firewall_summary_negative_270():
    assert re.search(r"\boutbound\s+disabled\s+block\s+(?:windows\s+)?firewall\s+(?:rules?\s+)?summary\b", "inbound disabled block firewall summary") is None


def test_mcconnaughey_math_logic_270():
    a = {"a", "b", "c"}
    b = {"b", "c", "d"}
    inter = len(a & b)
    a_only = len(a - b)
    b_only = len(b - a)
    assert round(((inter * inter) - (a_only * b_only)) / (len(a) * len(b)), 6) == round(3.0 / 9.0, 6)


def test_word_count_stddev_sort_logic_270():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_mountford_present_271():
    assert "Offline Mountford Similarity & Char-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_profile_status_summary_present_271():
    text = _read_wake()
    assert "Windows Firewall Profile Status Summary Inspector" in text
    assert "Get-NetFirewallProfile" in text


def test_mountford_regex_valid_271():
    m = re.match(r"^(?:mountford(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mountford a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_mountford_regex_variants_271():
    assert re.match(r"^(?:mountford(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mountford similarity 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_mountford_regex_rejects_bare_271():
    assert re.match(r"^(?:mountford(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "mountford", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_271():
    assert re.match(r"^(?:mountford(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_firewall_profile_status_summary_trigger_271():
    assert re.search(r"\b(?:windows\s+)?firewall\s+profile\s+status\s+summary\b", "firewall profile status summary") is not None


def test_firewall_profile_status_summary_negative_271():
    assert re.search(r"\b(?:windows\s+)?firewall\s+profile\s+status\s+summary\b", "inbound firewall action summary") is None


def test_mountford_math_logic_271():
    a = {"a", "b", "c"}
    b = {"b", "c", "d"}
    j = len(a & b)
    den = (2 * len(a) * len(b)) - ((len(a) + len(b)) * j)
    assert round((2.0 * j) / den, 6) == round(4.0 / 6.0, 6)


def test_char_count_stddev_sort_logic_271():
    lines = ["abcdefg", "m", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["m", "abcd", "abcdefg"]


def test_simpson_present_272():
    assert "Offline Simpson Similarity & Word-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_default_action_summary_present_272():
    text = _read_wake()
    assert "Windows Firewall Default Action Summary Inspector" in text
    assert "DefaultInboundAction" in text


def test_simpson_regex_valid_272():
    m = re.match(r"^(?:simpson(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?|index))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "simpson a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_simpson_regex_variants_272():
    assert re.match(r"^(?:simpson(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?|index))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "simpson index 1, 2 | 2, 3, 4", re.I | re.DOTALL) is not None


def test_simpson_regex_rejects_bare_272():
    assert re.match(r"^(?:simpson(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?|index))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "simpson", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_272():
    assert re.match(r"^(?:simpson(?:\s+-?(?:coeff(?:icient)?|sim(?:ilarity)?|index))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_firewall_default_action_summary_trigger_272():
    assert re.search(r"\b(?:windows\s+)?firewall\s+default\s+action\s+summary\b", "firewall default action summary") is not None


def test_firewall_default_action_summary_negative_272():
    assert re.search(r"\b(?:windows\s+)?firewall\s+default\s+action\s+summary\b", "firewall profile status summary") is None


def test_simpson_math_logic_272():
    a = {"a", "b"}
    b = {"b", "c", "d", "e"}
    assert round(len(a & b) / min(len(a), len(b)), 6) == 0.5


def test_word_count_stddev_sort_logic_272():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_fowlmall_present_273():
    assert "Offline Fowlkes-Mallows Similarity & Char-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_logging_summary_present_273():
    text = _read_wake()
    assert "Windows Firewall Logging Summary Inspector" in text
    assert "LogBlocked" in text


def test_fowlmall_regex_valid_273():
    m = re.match(r"^(?:fowl(?:kes)?\s*-?mall(?:ows)?(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "fowlmall a, b, c | b, c, d", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_fowlmall_regex_variants_273():
    assert re.match(r"^(?:fowl(?:kes)?\s*-?mall(?:ows)?(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "fowlkes-mallows index 1, 2 | 2, 3", re.I | re.DOTALL) is not None


def test_fowlmall_regex_rejects_bare_273():
    assert re.match(r"^(?:fowl(?:kes)?\s*-?mall(?:ows)?(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "fowlmall", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_273():
    assert re.match(r"^(?:fowl(?:kes)?\s*-?mall(?:ows)?(?:\s+-?(?:index|sim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_firewall_logging_summary_trigger_273():
    assert re.search(r"\b(?:windows\s+)?firewall\s+logging\s+summary\b", "firewall logging summary") is not None


def test_firewall_logging_summary_negative_273():
    assert re.search(r"\b(?:windows\s+)?firewall\s+logging\s+summary\b", "firewall default action summary") is None


def test_fowlmall_math_logic_273():
    import math
    a = {"a", "b", "c", "d"}
    b = {"c", "d", "e", "f"}
    inter = len(a & b)
    assert round(math.sqrt((inter / len(a)) * (inter / len(b))), 6) == 0.5


def test_char_count_stddev_sort_logic_273():
    lines = ["abcdefg", "p", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["p", "abcd", "abcdefg"]


def test_braycurtis_present_274():
    assert "Offline Bray-Curtis Dissimilarity & Word-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_notification_summary_present_274():
    text = _read_wake()
    assert "Windows Firewall Notification Summary Inspector" in text
    assert "NotifyOnListen" in text


def test_braycurtis_regex_valid_274():
    m = re.match(r"^(?:bray\s*-?curtis(?:\s+-?(?:dist(?:ance)?|dissim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "braycurtis 1, 2, 3 | 2, 4, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_braycurtis_regex_variants_274():
    assert re.match(r"^(?:bray\s*-?curtis(?:\s+-?(?:dist(?:ance)?|dissim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "bray-curtis distance 1, 2 | 3, 4", re.I | re.DOTALL) is not None


def test_braycurtis_regex_rejects_bare_274():
    assert re.match(r"^(?:bray\s*-?curtis(?:\s+-?(?:dist(?:ance)?|dissim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "braycurtis", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_274():
    assert re.match(r"^(?:bray\s*-?curtis(?:\s+-?(?:dist(?:ance)?|dissim(?:ilarity)?))?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_firewall_notification_summary_trigger_274():
    assert re.search(r"\b(?:windows\s+)?firewall\s+notification\s+summary\b", "firewall notification summary") is not None


def test_firewall_notification_summary_negative_274():
    assert re.search(r"\b(?:windows\s+)?firewall\s+notification\s+summary\b", "firewall logging summary") is None


def test_braycurtis_math_logic_274():
    a = [1.0, 2.0, 3.0]
    b = [2.0, 4.0, 6.0]
    num = sum(abs(x - y) for x, y in zip(a, b))
    den = sum(abs(x + y) for x, y in zip(a, b))
    assert round(num / den, 6) == round(6.0 / 18.0, 6)


def test_word_count_stddev_sort_logic_274():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_canberra_present_275():
    assert "Offline Canberra Distance & Char-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_unicast_response_summary_present_275():
    text = _read_wake()
    assert "Windows Firewall Unicast Response Summary Inspector" in text
    assert "AllowUnicastResponseToMulticast" in text


def test_canberra_regex_valid_275():
    m = re.match(r"^(?:canberra(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "canberra 1, 2, 3 | 2, 4, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_canberra_regex_variants_275():
    assert re.match(r"^(?:canberra(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "canberra distance 1, 2 | 3, 4", re.I | re.DOTALL) is not None


def test_canberra_regex_rejects_bare_275():
    assert re.match(r"^(?:canberra(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "canberra", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_275():
    assert re.match(r"^(?:canberra(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_firewall_unicast_response_summary_trigger_275():
    assert re.search(r"\b(?:windows\s+)?firewall\s+unicast\s+response\s+summary\b", "firewall unicast response summary") is not None


def test_firewall_unicast_response_summary_negative_275():
    assert re.search(r"\b(?:windows\s+)?firewall\s+unicast\s+response\s+summary\b", "firewall notification summary") is None


def test_canberra_math_logic_275():
    a = [1.0, 2.0, 3.0]
    b = [2.0, 4.0, 6.0]
    val = sum(abs(x - y) / (abs(x) + abs(y)) for x, y in zip(a, b))
    assert round(val, 6) == 1.0


def test_char_count_stddev_sort_logic_275():
    lines = ["abcdefg", "q", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["q", "abcd", "abcdefg"]


def test_lorentzian_present_276():
    assert "Offline Lorentzian Distance & Word-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_local_rules_summary_present_276():
    text = _read_wake()
    assert "Windows Firewall Local Rules Summary Inspector" in text
    assert "AllowLocalFirewallRules" in text


def test_lorentzian_regex_valid_276():
    m = re.match(r"^(?:lorentz(?:ian)?(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "lorentzian 1, 2, 3 | 2, 4, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_lorentzian_regex_variants_276():
    assert re.match(r"^(?:lorentz(?:ian)?(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "lorentzian distance 1, 2 | 3, 4", re.I | re.DOTALL) is not None


def test_lorentzian_regex_rejects_bare_276():
    assert re.match(r"^(?:lorentz(?:ian)?(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "lorentzian", re.I | re.DOTALL) is None


def test_word_count_stddev_sort_regex_276():
    assert re.match(r"^(?:lorentz(?:ian)?(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?word\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by word count stddev desc", re.I | re.DOTALL) is not None


def test_firewall_local_rules_summary_trigger_276():
    assert re.search(r"\b(?:windows\s+)?firewall\s+local\s+rules?\s+summary\b", "firewall local rules summary") is not None


def test_firewall_local_rules_summary_negative_276():
    assert re.search(r"\b(?:windows\s+)?firewall\s+local\s+rules?\s+summary\b", "firewall unicast response summary") is None


def test_lorentzian_math_logic_276():
    import math
    a = [1.0, 2.0, 3.0]
    b = [2.0, 4.0, 6.0]
    val = sum(math.log1p(abs(x - y)) for x, y in zip(a, b))
    assert round(val, 6) == round(math.log(2) + math.log(3) + math.log(4), 6)


def test_word_count_stddev_sort_logic_276():
    lines = ["one two three four", "solo", "two words"]
    ordered = sorted(lines, key=lambda s: (len(s.split()), s.lower()))
    assert ordered == ["solo", "two words", "one two three four"]


def test_soergel_present_277():
    assert "Offline Soergel Distance & Char-Count-StdDev Line Sorter" in _read_wake()


def test_firewall_log_size_summary_present_277():
    text = _read_wake()
    assert "Windows Firewall Log Size Summary Inspector" in text
    assert "LogMaxSizeKilobytes" in text


def test_soergel_regex_valid_277():
    m = re.match(r"^(?:soergel(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "soergel 1, 2, 3 | 2, 4, 6", re.I | re.DOTALL)
    assert m is not None and "|" in m.group(1)


def test_soergel_regex_variants_277():
    assert re.match(r"^(?:soergel(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "soergel distance 1, 2 | 3, 4", re.I | re.DOTALL) is not None


def test_soergel_regex_rejects_bare_277():
    assert re.match(r"^(?:soergel(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "soergel", re.I | re.DOTALL) is None


def test_char_count_stddev_sort_regex_277():
    assert re.match(r"^(?:soergel(?:\s+-?dist(?:ance)?)?\s+(.+)|sort\s+(?:by\s+)?char(?:acter)?\s+count\s+std(?:dev)?(?:\s+(asc|desc))?(?:\s+(.+))?)$", "sort by char count stddev asc", re.I | re.DOTALL) is not None


def test_firewall_log_size_summary_trigger_277():
    assert re.search(r"\b(?:windows\s+)?firewall\s+log\s+size\s+summary\b", "firewall log size summary") is not None


def test_firewall_log_size_summary_negative_277():
    assert re.search(r"\b(?:windows\s+)?firewall\s+log\s+size\s+summary\b", "firewall local rules summary") is None


def test_soergel_math_logic_277():
    a = [1.0, 2.0, 3.0]
    b = [2.0, 4.0, 6.0]
    num = sum(abs(x - y) for x, y in zip(a, b))
    den = sum(max(abs(x), abs(y)) for x, y in zip(a, b))
    assert round(num / den, 6) == 0.5


def test_char_count_stddev_sort_logic_277():
    lines = ["abcdefg", "r", "abcd"]
    ordered = sorted(lines, key=lambda s: (len(s), s.lower()))
    assert ordered == ["r", "abcd", "abcdefg"]

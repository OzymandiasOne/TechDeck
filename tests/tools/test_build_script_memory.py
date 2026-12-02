"""build.ps1 pauses OneDrive and checks free memory before it builds (2026-12-02).

The dev laptop has ~2 GB free on a normal day and the full pytest run alone
peaks near 1.3 GB; a build that runs out is killed half-way and leaves its
pytest alive. So build.ps1 quits OneDrive for the build, refuses to start
without enough free memory, and restarts OneDrive in a `finally` on EVERY exit
path. PowerShell 5.1 was tested by hand: `exit 1` inside `try`, a thrown error
and Ctrl+C (also mid python child) all run the `finally`, and `exit 1` keeps
its code. These pin the structure that relies on."""

from pathlib import Path

BUILD = Path(__file__).resolve().parents[2] / "build.ps1"


def _script() -> str:
    return BUILD.read_text(encoding="ascii")      # Hard Rule 8: ASCII only


def test_onedrive_is_paused_and_restarted_only_if_we_paused_it():
    src = _script()
    assert "/shutdown" in src
    fin = src.index("} finally {")
    restart = src[fin:]
    assert "if ($stoppedOneDrive)" in restart
    assert "'/background'" in restart


def test_every_exit_after_the_pause_is_inside_the_try():
    """A later `exit 1` outside the try would leave OneDrive off for good."""
    src = _script()
    opened = src.index("\ntry {")
    fin = src.index("} finally {")
    assert src.index("/shutdown") > opened
    tail = src[fin:]
    assert "exit " not in tail.replace("# ", ""), "no exit after the finally"
    assert src.count("} finally {") == 1


def test_memory_is_checked_before_anything_heavy_or_destructive():
    src = _script()
    check = src.index("AvailableMBytes")
    assert check < src.index('Remove-Item -Recurse -Force "build"')
    assert check < src.index("python -m pytest -q")
    assert check < src.index("pyinstaller TechDeck.spec")


def test_the_escape_hatches_exist():
    src = _script()
    for switch in ("[switch]$KeepOneDrive", "[int]$MinFreeMB", "[switch]$PreflightOnly"):
        assert switch in src

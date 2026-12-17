"""Pure formatting tests for shell transcript and script export."""

from __future__ import annotations

from types import SimpleNamespace

from skynet.ui.inspector.shell_export import (
    commands_script,
    commands_text,
    transcript_text,
)


def _entry(subject, *, output="", error="", cwd="", time_text="12:00:00",
           duration=1.2):
    return SimpleNamespace(
        subject=subject,
        output=output,
        error=error,
        metadata={"cwd": cwd} if cwd else {},
        time_text=time_text,
        duration=duration,
    )


def _turns():
    return [
        SimpleNamespace(
            index=1,
            title="Recon",
            entries=[
                _entry("ls", output="a.txt\n", cwd="/repo"),
                _entry("whoami", error="not found", time_text="", duration=None),
            ],
        ),
        SimpleNamespace(
            index=2,
            title="Follow-up",
            entries=[_entry("echo done", cwd="/repo")],
        ),
    ]


def test_transcript_includes_turn_metadata_and_output():
    text = transcript_text(_turns())

    assert text.startswith("# Turn 1 · Recon\n")
    assert "$ ls\n  12:00:00 · 1.2s · /repo\n\na.txt\n" in text
    assert "$ whoami\n\nnot found\n" in text
    assert "# Turn 2 · Follow-up\n" in text
    assert text.endswith("$ echo done\n  12:00:00 · 1.2s · /repo\n")


def test_commands_text_lists_commands_per_turn():
    assert commands_text(_turns()) == (
        "# Turn 1 · Recon\n"
        "ls\n"
        "whoami\n"
        "\n"
        "# Turn 2 · Follow-up\n"
        "echo done\n"
    )


def test_commands_script_groups_cwd_changes_and_quotes_paths():
    turns = [
        SimpleNamespace(
            index=1,
            title="Build",
            entries=[
                _entry("make", cwd="/repo"),
                _entry("pytest", cwd="/repo"),
                _entry("cat log", cwd="/repo with space"),
            ],
        ),
    ]

    script = commands_script(turns)

    assert script.startswith("#!/bin/sh\n")
    assert script.count("cd /repo\n") == 1
    assert "cd '/repo with space'\n" in script
    assert "make\npytest\n" in script

"""A skill's SKILL.md loads whenever its description matches, so its size is a tax
on every task it fires for - and, like CLAUDE.md, the real cost is attention.

techdeck-release-notes grew by one rule per release until it was 34k chars with a
13-row correction log (2026-12-11). By then most of his corrections repeated rules
it already had: the rules were there, just buried. It was folded back into four
ideas with their why (9.5k) and the history moved to its archive/ folder.

This gate keeps it that way. A failure means "merge bullets into the idea they
belong to, or retire an example to archive/", never "raise the number". The
method is in the skill's own 'Getting better over time' section and the
user-level doc-governance skill.

Reads through `private_doc`: publishing strips .claude/ from the public mirror.
"""
import re

# Ratchet DOWN, never up. Add a skill here when it is shrunk.
# 2026-12-11: release, plugin and pixel-icon-style shrunk the same way (30-52k
# each); release split off techdeck-publish, plugin split off techdeck-plugin-debug.
BUDGETS = {
    "techdeck-release-notes": 13_000,
    "techdeck-release": 11_500,
    "techdeck-publish": 7_000,
    "techdeck-plugin": 11_500,
    "techdeck-plugin-debug": 6_000,
    "pixel-icon-style": 11_000,
}


def test_skills_are_within_budget(private_doc):
    over = []
    for name, budget in BUDGETS.items():
        size = len(private_doc(f".claude/skills/{name}/SKILL.md")
                   .read_text(encoding="utf-8"))
        if size > budget:
            over.append(f"{name}: {size:,} chars, budget {budget:,}")
    assert not over, (
        "skills over budget:\n  " + "\n  ".join(over) +
        "\nDo NOT raise the budget. Sharpen an existing bullet instead of adding "
        "one, merge bullets into the idea they belong to, or move an old example "
        "to the skill's archive/ folder.")


def test_named_examples_exist(private_doc):
    """Every side file a skill tells Claude to read (`reference-*.md`,
    `reference/*.md`, `archive/*.md`) must exist - a file moved while still
    named is a dead pointer, and the detail behind it is lost."""
    for name in BUDGETS:
        folder = private_doc(f".claude/skills/{name}")
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        named = set(re.findall(
            r"`((?:reference-[\w.-]+|reference/[\w.-]+|archive/[\w.-]+)\.md)`", text))
        missing = sorted(f for f in named if not (folder / f).is_file())
        assert not missing, f"{name}/SKILL.md names missing files: {missing}"

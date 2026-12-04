#!/usr/bin/env python3
"""Ghost mode, checked against the patch rather than against a memory of it.

    python ghost_check.py [path to enhancements.patch]

A patch is text until it is applied, and the interesting property here is not
"does it apply" (verify_patch.ps1 answers that over the network) but "does the
one thing that makes ghost mode work actually survive in the diff". A rebase,
a hand edit, or a future commit that adds a second speaking call can each quietly
undo it, and none of them break the build.

What is asserted:

  1. the sending call is gated on `!client->ghost_mode`,
  2. no added line sends `TRUE` (which is the ring),
  3. the ungated `TRUE` call is removed by the patch,
  4. the "stop speaking" call is still a plain `FALSE` - muting must not be gated,
  5. the GSettings key exists, is a boolean, and defaults to false,
  6. the field is declared, loaded from settings, and wired to the switch.

Exit code is 0 when every check holds, 1 otherwise.
"""

import re
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
default_patch = here.parent / "librediscord" / "enhancements.patch"
patch_path = Path(sys.argv[1]) if len(sys.argv) > 1 else default_patch

if not patch_path.exists():
    print(f"no patch at {patch_path}")
    sys.exit(2)

text = patch_path.read_text(encoding="utf-8", errors="replace")
lines = text.split("\n")

added = [l[1:] for l in lines if l.startswith("+") and not l.startswith("+++")]
removed = [l[1:] for l in lines if l.startswith("-") and not l.startswith("---")]

checks = 0
failures = 0


def ok(label, condition, detail=""):
    global checks, failures
    checks += 1
    if condition:
        print(f"  ok   {label}")
    else:
        failures += 1
        print(f"  FAIL {label}")
        if detail:
            print(f"       {detail}")


def matches(src, pattern):
    return [l for l in src if re.search(pattern, l)]


print(f"\npatch: {patch_path}")
print(f"  {len(added)} added lines, {len(removed)} removed lines")

print("\nthe send")
gated = matches(added, r"VoiceConnection_speaking\s*\([^)]*!\s*client->ghost_mode")
ok(
    "the speaking call is gated on !client->ghost_mode",
    len(gated) == 1,
    f"{len(gated)} gated calls; exactly one is expected",
)

loud = matches(added, r"VoiceConnection_speaking\s*\([^)]*\bTRUE\b")
ok(
    "no added line sends TRUE",
    not loud,
    "TRUE is the value that lights the ring: " + "; ".join(s.strip() for s in loud),
)

silenced = matches(removed, r"VoiceConnection_speaking\s*\([^)]*\bTRUE\b")
ok(
    "the ungated TRUE call is removed",
    len(silenced) == 1,
    f"{len(silenced)} removals of a TRUE call; the patch must delete exactly one",
)

stop = matches(added + [l for l in lines if not l.startswith(("+", "-"))], r"VoiceConnection_speaking\s*\([^)]*\bFALSE\b")
ok(
    "the stop speaking call is untouched",
    len(stop) == 1,
    f"{len(stop)} FALSE calls; muting and flushing depend on this one",
)

print("\nthe setting")

ok(
    "the schema declares a boolean ghost-mode key",
    bool(matches(added, r'<key\s+name="ghost-mode"\s+type="b"\s*>')),
    'no `<key name="ghost-mode" type="b">`',
)
ok(
    "its default is false",
    bool(matches(added, r'<key\s+name="ghost-mode"\s+type="b"\s*>[\s\S]{0,80}?<default>false</default>'))
    or bool(re.search(r'<key\s+name="ghost-mode"\s+type="b"\s*>\s*\n\+\s*<default>false</default>', text)),
    "the default must be false; true would change behaviour for every existing install",
)
ok(
    "the client struct carries the flag",
    bool(matches(added, r"gboolean\s+ghost_mode\s*;")),
    "no `gboolean ghost_mode;` in the added lines",
)
ok(
    "it is read from settings once",
    len(matches(added, r'g_settings_get_boolean\s*\(\s*client->settings\s*,\s*"ghost-mode"')) == 1,
    'expected exactly one g_settings_get_boolean(client->settings, "ghost-mode")',
)

print("\nthe switch")

ok(
    "the switch widget is looked up",
    bool(matches(added, r'"settings_ghost_enable"')),
    "no gtk_builder_get_object for settings_ghost_enable",
)
ok(
    "its state is pushed into the UI",
    bool(matches(added, r"gtk_switch_set_active\s*\(\s*GTK_SWITCH\s*\(\s*gui->settings_widgets->ghost_enable")),
    "the toggle never reflects the stored value on open",
)
ok(
    "and written back when toggled",
    bool(matches(added, r'g_settings_set_boolean\s*\(\s*gui->settings\s*,\s*"ghost-mode"')),
    'no g_settings_set_boolean(gui->settings, "ghost-mode", ...)',
)

print("\nstructure")
ok(
    "the patch touches client.c and client.h",
    "+++ b/src/client.c" in text and "+++ b/src/client.h" in text,
    "the flag has to exist in both the definition and the declaration",
)
ok(
    "no conflict markers",
    "<<<<<<<" not in text and ">>>>>>>" not in text,
    "a half-resolved patch is not a patch",
)

print(f"\nchecks: {checks}   failures: {failures}")
sys.exit(1 if failures else 0)

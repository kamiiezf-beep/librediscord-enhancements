#!/usr/bin/env python3
"""Checks that every hunk of the enhancement actually landed, in the right place.

Not a compiler. This is the set of things a patch can silently get wrong and
that no brace counter would notice: a widget id that exists in the code but not
in the glade (NULL at runtime, crash on first open), a settings key written by
gui.c and missing from the schema (GLib aborts with a critical), a recorder tap
placed outside the mutex that protects it, a teardown path that was missed.

    python structure_check.py [repo]

`repo` is a LibreDiscord checkout. Defaults to a sibling `../librediscord` of
this script, which is the dev layout; in the published repo there is no checkout
next to the scripts, so pass the path explicitly or let `run-all.ps1 -Source`
find it.
"""

import os
import re
import sys
import xml.etree.ElementTree as ET

REPO = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "librediscord")

if not os.path.isdir(os.path.join(REPO, "src")):
    sys.stderr.write(
        "no LibreDiscord checkout at " + os.path.abspath(REPO) + "\n"
        "pass one: python structure_check.py <path to librediscord>\n")
    sys.exit(2)

PASSED = 0
FAILED = 0


def check(name, condition, detail=""):
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print("  ok    " + name)
    else:
        FAILED += 1
        print("  FAIL  " + name + ("  -> " + str(detail) if detail else ""))


def read(relative):
    path = os.path.join(REPO, relative)
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        return handle.read()


def main():
    glade = read("assets/librediscord.glade")
    schema = read("assets/librediscord.gschema.xml")
    gui_c = read("src/gui.c")
    gui_h = read("src/gui.h")
    client_c = read("src/client.c")
    client_h = read("src/client.h")
    recorder_c = read("src/recorder.c")

    print("repo: " + os.path.abspath(REPO))
    print("")

    # --- the glade is still a document, and still the same document ---------
    try:
        tree = ET.fromstring(glade.encode("utf-8"))
        check("glade parses", True)
    except ET.ParseError as error:
        check("glade parses", False, error)
        tree = None

    if tree is not None:
        ids = [element.get("id") for element in tree.iter() if element.get("id")]
        for widget in ("settings_ghost_enable", "settings_record_enable", "settings_record_dir"):
            check("glade has " + widget + " exactly once",
                  ids.count(widget) == 1, ids.count(widget))

        # glade stores the text in a <property name="label"> child, not an
        # attribute, so this has to walk the properties.
        labels = []
        for element in tree.iter():
            for prop in element.findall("property"):
                if prop.get("name") == "label" and (prop.text or "").strip():
                    labels.append(prop.text.strip())
                if prop.get("name") == "title" and (prop.text or "").strip():
                    labels.append(prop.text.strip())
        check("glade has the Privacy heading", "Privacy" in labels)

        # Positions must be unique among the direct children of whichever box
        # holds them, or GTK reorders the settings dialog silently.
        positions = [int(match.group(1)) for match in
                     re.finditer(r'<property name="position">(\d+)</property>', glade)]
        for wanted in ("22", "23", "24", "25"):
            check("position " + wanted + " present",
                  '<property name="position">' + wanted + "</property>" in glade)

    # --- schema keys, with the types gui.c asks for -------------------------
    try:
        schema_tree = ET.fromstring(schema.encode("utf-8"))
        check("schema parses", True)
    except ET.ParseError as error:
        check("schema parses", False, error)
        schema_tree = None

    if schema_tree is not None:
        keys = {}
        for key in schema_tree.iter("key"):
            default = key.find("default")
            keys[key.get("name")] = (key.get("type"),
                                     default.text if default is not None else None)

        check("schema id is net.librediscord",
              schema_tree.find("schema").get("id") == "net.librediscord")
        check("ghost-mode is a boolean, off by default",
              keys.get("ghost-mode") == ("b", "false"), keys.get("ghost-mode"))
        check("record-enable is a boolean, off by default",
              keys.get("record-enable") == ("b", "false"), keys.get("record-enable"))
        check("record-dir is a string, empty by default",
              keys.get("record-dir") == ("s", '""'), keys.get("record-dir"))

    # --- every key gui.c touches exists in the schema ----------------------
    for group, settings in (("boolean", re.findall(
            r'g_settings_(?:get|set)_boolean\(gui->settings, "([^"]+)"', gui_c)),
            ("string", re.findall(
                r'g_settings_(?:get|set)_string\(gui->settings, "([^"]+)"', gui_c))):
        missing = [name for name in set(settings) if name not in keys]
        check("every %s key gui.c uses is in the schema" % group,
              not missing, missing)

    # --- widgets looked up at build time must exist in the glade -----------
    lookups = re.findall(r'gtk_builder_get_object\(builder, "([^"]+)"\)', gui_c)
    missing = [name for name in lookups if name not in glade]
    check("every builder lookup exists in the glade", not missing, missing)

    for field in ("ghost_enable", "record_enable", "record_dir"):
        check("GUISettings declares " + field,
              re.search(r"\b" + field + r";", gui_h) is not None)

    # --- the recorder is wired where the comment says it is ----------------
    check("client.h includes recorder.h", '#include "recorder.h"' in client_h)

    write_at = client_c.find("Recorder_write(client->recorder")
    lock_at = client_c.find("g_mutex_lock(&client->voice_mutex);", 0)
    check("Recorder_write call exists", write_at != -1)
    if write_at != -1:
        before = client_c[:write_at]
        after = client_c[write_at:]
        locked = before.rfind("g_mutex_lock(&client->voice_mutex);")
        unlocked = after.find("g_mutex_unlock(&client->voice_mutex);")
        check("the write happens between a lock and an unlock",
              locked != -1 and unlocked != -1,
              "lock at %d, unlock delta %d" % (locked, unlocked))

    teardowns = len(re.findall(r"\bstop_recording\(client\);", client_c))
    check("five teardown paths call stop_recording", teardowns == 5, teardowns)
    check("stop_recording is defined once",
          client_c.count("static inline void stop_recording(") == 1)

    check("the recorder is created at voice stage 2",
          re.search(r"if\(stage != 2\) return;", client_c) is not None)
    check("ghost mode reaches the speaking call",
          "VoiceConnection_speaking(client->voice_connection, !client->ghost_mode)" in client_c)

    # --- the WAV writer's constants match the format it claims -------------
    for name, value in (("RECORDING_SAMPLE_RATE", "48000"),
                        ("RECORDING_CHANNELS", "2"),
                        ("RECORDING_BITS", "16"),
                        ("RECORDING_HEADER_SIZE", "44")):
        check("%s is %s" % (name, value),
              re.search(r"#define %s %s\b" % (name, value), recorder_c) is not None)

    check("the 4 GiB guard is computed, not guessed",
          "0xFFFFFFFFu - RECORDING_HEADER_SIZE" in recorder_c)
    check("paths are opened with g_fopen",
          "g_fopen(path" in recorder_c)

    # --- the Makefile globs src, so nothing had to be registered -----------
    makefile = read("Makefile")
    check("Makefile picks up new sources with find",
          "find ./src/*.c" in makefile)

    print("")
    print("%d passed, %d failed" % (PASSED, FAILED))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())

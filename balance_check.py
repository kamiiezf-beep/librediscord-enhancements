#!/usr/bin/env python3
"""Checks C files for balanced braces, parens and brackets after stripping
comments and literals. Not a compiler — just the class of mistake a text edit
introduces."""

import sys


def strip(text):
    out = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        elif c == "/" and i + 1 < n and text[i + 1] == "/":
            while i < n and text[i] != "\n":
                i += 1
        elif c in "\"'":
            quote = c
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == quote:
                    i += 1
                    break
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


PAIRS = {")": "(", "]": "[", "}": "{"}

failed = False

for path in sys.argv[1:]:
    with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
        raw = handle.read()

    text = strip(raw)

    stack = []
    line = 1
    problem = None

    for character in text:
        if character == "\n":
            line += 1
        elif character in "([{":
            stack.append((character, line))
        elif character in ")]}":
            if not stack:
                problem = "line %d: closing %s with nothing open" % (line, character)
                break
            opening, opened_at = stack.pop()
            if opening != PAIRS[character]:
                problem = "line %d: %s closes %s opened on line %d" % (
                    line, character, opening, opened_at)
                break

    if not problem and stack:
        opening, opened_at = stack[-1]
        problem = "%s opened on line %d is never closed" % (opening, opened_at)

    if problem:
        failed = True
        print("FAIL  %s  %s" % (path, problem))
    else:
        print("ok    %s  (%d lines)" % (path, raw.count("\n") + 1))

sys.exit(1 if failed else 0)

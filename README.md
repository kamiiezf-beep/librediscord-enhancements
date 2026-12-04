# librediscord-enhancements

Ghost mode, call recording, and a set of real receive-path fixes for
[LibreDiscord](https://gitlab.com/zipdox/librediscord) — the voice-only Discord
client written in C with GTK3. Shipped as a patch series with the checks that
prove the patch applies and the WAV writer produces a file a standard decoder
can read.

```
.\verify_patch.ps1 -Network     # clone upstream, apply the series, compare trees
.\run-all.ps1                   # offline: structure, brace balance, WAV writer
```

## What is here

| File | What it is |
| --- | --- |
| `ENHANCEMENTS.md` | The change list in full: what each addition does, how, and what it honestly cannot do. |
| `enhancements.patch` | The combined series, one file. |
| `patches/0001-*.patch` | `voice_receiver.c` — stop leaking a decoder every time someone stops talking. |
| `patches/0002-*.patch` | Ghost mode and call recording. |
| `structure_check.py` | Headers match their `.c`, every touched file exists, the hooks are present. 34 assertions. |
| `balance_check.py` | Braces and parens balance across the seven touched files, strings and comments ignored. |
| `wav_check.py` | The C WAV writer transliterated into Python, run, then read back with the standard `wave` module. 16 assertions. |
| `ghost_check.py` | Ghost mode read out of the patch itself: the send is gated, no added line sends `TRUE`, the ungated one is removed, the stop call is untouched, the schema key defaults to false. 13 assertions. |
| `verify_patch.ps1` | Clones upstream at the recorded base, applies the series with `git am --3way`, compares the resulting tree hash. |

## The three changes

**Ghost mode.** You talk, everyone hears you, nobody sees the green ring. The
ring is opcode 5 (`SPEAKING`) on the voice WebSocket, not something derived from
audio, so the client sends the "not speaking" value once and never sends another.
Audio is on a separate RTP/UDP path and is untouched.

The same change exists in three other shapes: `../abaddon/` (`[voice]
ghost_mode=true`, a config key, since Abaddon has no settings dialog),
`../stealth-speaking/` (a Vencord/BetterDiscord plugin that also patches the
worker Blob the web client builds its voice engine in), and the Abaddon fork's
`GHOST_MODE.md`, which is where the wire-format explanation is written out
longest.

**Call recording.** Writes the whole call to a WAV at 48 kHz, stereo, 16-bit PCM
— the exact format Opus already decodes into, so nothing is resampled on the way
to disk.

**Receive-path fixes.** The decoder leak in `voice_receiver.c` — one decoder
allocated per speaker-start and never freed — plus the surrounding null and
bounds checks.

## Why the checks are shaped like this

There is no C toolchain on the machine this was written on: no Windows SDK, no
MSYS2, no clang, no WSL distro, and no GTK3 dev headers to link against. "It
would probably compile" is not a check. So the C is checked structurally, the
WAV writer is checked by executing the same algorithm and reading the result
back, and the patch is checked by applying it to a pristine clone of upstream at
the recorded base commit.

Without `-Network` the patch application check is skipped and says so out loud.
The other three run offline.

## Requirements

- PowerShell 5.1 or newer
- Python 3.9+ on `PATH`
- Git on `PATH` for `-Network`

## Status

The patch series applies cleanly to `1ca6b8c` and produces tree
`f4df762ee5b064adb4b9d239aaddfd2c76076d43`. It has not been compiled — no
toolchain exists here to compile it with. That is the one gap, and it is a gap
in the environment rather than in the patch.

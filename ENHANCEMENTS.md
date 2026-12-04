# LibreDiscord enhancements

Three additions to [LibreDiscord](https://gitlab.com/zipdox/librediscord), the
voice-only Discord client written in C with GTK3. Two are features it does not
have; one is a set of real bugs in the receive path.

Delivered as a **patch series**, not a fork. Upstream is on GitLab and needs an
account to fork into, so the work is here as commits that apply cleanly to the
current master.

| | |
| --- | --- |
| Base | `1ca6b8c` — "Remove useless function causing segfaults on connection close" |
| Branch | `enhancements` (two commits, local) |
| Combined patch | `enhancements.patch` — 30,132 B |
| Series | `patches/0001-*.patch`, `patches/0002-*.patch` |
| Diff | 9 files, +537 −11 |
| Resulting tree | `f4df762ee5b064adb4b9d239aaddfd2c76076d43` |

---

## 1. Ghost mode

**What it does.** You talk, everyone hears you, nobody sees the green ring
around your avatar.

**How.** The ring is not drawn from audio. It comes from opcode 5
(`SPEAKING`) on the voice WebSocket, which Discord relays to every other client
in the channel. Audio is a separate stream — RTP over UDP, keyed by `ssrc` —
and nothing on that path consults the flag.

So the client simply sends the "not speaking" value instead of `1` the first
time it starts transmitting, and never sends another one:

```c
VoiceConnection_speaking(client->voice_connection, !client->ghost_mode);
```

`client->speaking` is still tracked, so muting, flushing and reconnecting behave
exactly as before. The only thing that changes is what the server is told.

**Honest limits.** This hides the ring from other users' clients. It does not
hide your account from anything that reads audio itself — a bot that joins and
records, or the server-side voice logs Discord keeps — and it does not change
your icon's appearance in the member list, which comes from presence, not voice.
The same trick is in `../stealth-speaking/` for the browser clients, and in
`../abaddon/` as a config key (`[voice] ghost_mode=true`, because Abaddon has no
settings dialog). `ghost_check.py` in `../librediscord-checks/` asserts every one
of these properties straight out of the patch, so a rebase or a hand edit that
drops the gate fails a check instead of quietly relighting the ring.

**Setting.** Schema key `ghost-mode`, type `b`, default `false`.
Settings → Privacy → Ghost mode.

---

## 2. Call recording

**What it does.** Writes the whole call — everyone, including you — to a WAV
file while it happens.

**Format.** 48 kHz, stereo, 16-bit PCM. That is the exact format Opus is decoded
into, so nothing is resampled and nothing is re-encoded on the way to disk.

**Where the tap sits.** `DiscordClient_process_audio` is where the call is
assembled. It is restructured so `out` starts silent, the receiver sums into it,
and the recorder reads that buffer **at unity gain, inside the voice mutex,
before the sidetone and before the deafen are applied**:

```c
memset(out, 0, 2 * n_frames * sizeof(float));
g_mutex_lock(&client->voice_mutex);
    ... VoiceConnection_get_samples(..., 1.0);
    if(client->recorder) Recorder_write(client->recorder, out, n_frames);
g_mutex_unlock(&client->voice_mutex);

if(client->monitor) { /* sidetone added here, after the tap */ }
if(client->deafened) memset(out, 0, ...);   /* deafen applied here, after the tap */
```

That ordering is the whole design. A recording is therefore:

- the call itself, not what your speakers played
- free of your own monitoring echo
- still running when you deafen yourself or turn the output down

**Lifecycle.** The file is created when the voice WebSocket reaches stage 2 —
off the audio thread, before a single sample can arrive — and closed on every
path that can end a call: leaving a channel, the gateway closing, a settings
change, and client teardown. `voice_closed` only tears down the recorder when
the socket that closed is the live one, because a region change replaces the
connection while the client stays connected and cutting the file there would
split a call in two.

**Thread safety.** `Recorder_write` runs on the audio callback and allocates
nothing. The file carries a 256 KiB stdio buffer so the callback is not in
`write(2)` on every frame. Teardown always happens from another thread holding
`voice_mutex`, which is the same lock the write is inside, so the file cannot be
freed underneath a write.

**Limits.** Frames past the 4 GiB RIFF ceiling are dropped and the header is
left valid — roughly 3 hours 20 minutes, then the file stops growing instead of
corrupting. A full disk or a failed write sets the same flag. Paths are opened
with `g_fopen`, which takes UTF-8 on Windows where `fopen` takes the local
codepage.

**Naming.** `librediscord-<channel id>-YYYYMMDD-HHMMSS.wav`, with `-1`, `-2`
appended if that name is somehow taken, so two calls in the same second cannot
truncate each other.

**Settings.** `record-enable` (`b`, `false`) and `record-dir` (`s`, `""`).
Empty means the XDG Music folder, falling back to `~/LibreDiscord`. Changing
either mid-call closes the current file; the new setting applies at the next
join, rather than leaving a header in one directory and samples in another.
Settings → Privacy.

---

## 3. Three fixes in the receive path

Not features. These are defects that made the client misbehave on a long call.

### A decoder leak every time somebody speaks

`VoiceReceiver_voice_speaking` looked an entry up and then ignored the result —
it always allocated a new one:

```c
VoiceReceiverVoice *voice = find_voice_by_user_id(voice_receiver, user_id);
voice = g_new0(VoiceReceiverVoice, 1);      // <- lookup discarded
```

A `SPEAKING` event for somebody already in the call is routine — it fires again
whenever their `ssrc` changes. Each one leaked the previous entry, which stayed
in `voices` with its own decoder and ring buffer and kept being summed into the
output. That person got louder every time they started talking, and the audio
was duplicated rather than mixed.

A repeat event now updates the existing entry's `ssrc` in place, which keeps
their decoder, their buffer and the volume you set for them.

### `g_list_remove` on a pointer that may not be in the list

```c
voice_receiver->voices = g_list_remove(voice_receiver->voices, voice);
if(!voice) return;                           // <- too late
```

A `USER_LEFT` for somebody already gone is normal. Removing a pointer that is
not in the list is undefined. The guard now runs first.

### Silence produced `-INFINITY`

```c
if(rms_l <= .0f) sum_l = FLT_EPSILON;        // <- assigns the wrong variable
```

The floor was assigned to `sum_l`/`sum_r` after the RMS had already been taken
from them, so `log10(0)` ran on the next line and the VU meter received
`-INFINITY`, then `NaN`. The floor now lands on `rms_l`/`rms_r`, where the
comment always said it should.

---

## Applying it

**One patch:**

```bash
git clone https://gitlab.com/zipdox/librediscord.git
cd librediscord
git checkout 1ca6b8c
git apply enhancements.patch
```

**As a series, to keep the two commits:**

```bash
git am --3way patches/*.patch
```

Then build the same way you always have — the `Makefile` globs `./src/*.c`, so
`recorder.c` is picked up with no change to the build:

```bash
make
make run
```

The schema is compiled into a GResource (`resources.xml` → `gschemas.compiled`
→ `resources.c`), so the three new keys ship inside the binary. There is
nothing to install and no `glib-compile-schemas` step to remember.

## If you would rather not use the settings dialog

The schema has path `/`, id `net.librediscord`, so the CLI works once the build
folder has its compiled schemas:

```bash
GSETTINGS_SCHEMA_DIR=build/assets gsettings set net.librediscord ghost-mode true
GSETTINGS_SCHEMA_DIR=build/assets gsettings set net.librediscord record-enable true
GSETTINGS_SCHEMA_DIR=build/assets gsettings set net.librediscord record-dir "/home/you/calls"
GSETTINGS_SCHEMA_DIR=build/assets gsettings get net.librediscord record-dir
```

Ordinary `gsettings` works too once `build/assets/gschemas.compiled` has been
copied somewhere on `XDG_DATA_DIRS`.

---

## What was actually run

There is **no C compiler on this machine** — no Windows SDK headers, no MSYS2,
no clang, no WSL distro — so the client was never built and never run. Anything
below that says "checked" means checked structurally, not compiled.

| Check | How | Result |
| --- | --- | --- |
| Combined patch applies to pristine `1ca6b8c` | `git apply --check --whitespace=error-all` on a fresh clone | clean, exit 0 |
| Combined patch applies for real | `git apply`, then confirm the new files exist | 9 files, +537 −11 |
| Numbered series applies | `git am --3way patches/*.patch` on a fresh clone | 2 commits, no conflicts |
| Series matches the branch | `git rev-parse HEAD^{tree}` vs `enhancements^{tree}` | both `f4df762`, identical |
| Header/tail/glade/schema structure | `librediscord-checks/structure_check.py` | 34 / 34 |
| Braces, parens, brackets | `librediscord-checks/balance_check.py` over all 7 touched C files | 7 / 7 |
| WAV byte layout | `librediscord-checks/wav_check.py` — the C writer transliterated line for line into Python, output parsed with the stdlib `wave` module | 16 / 16 |

The WAV check is the one worth explaining, because it is the only place where
"it looks right" would be a weak claim. `recorder.c` is mirrored into Python
with the same constants, the same chunking and the same patch-the-header-at-close
flow, fed 2.5 seconds of two-tone stereo, then read back:

- `wave` accepts the file, 2 channels, 16-bit, 48 000 Hz, 120 000 frames
- the raw `RIFF` and `data` size fields equal the real payload length
- ±2.5 clips to 32767 / −32767 rather than wrapping
- 0.0 is exactly zero, not one LSB of DC
- one frame at the 4 GiB ceiling still writes; the frame after it is refused

That covers the header arithmetic and the conversion, which are the two things
in this module that are easy to get wrong and invisible by reading.

**Not verified:** that the client links, that GTK renders the new settings rows,
that ghost mode actually suppresses the ring on a live connection, and that a
recording contains what it should. All four need a build and a live session.
The row count in the reflected glade and the tree-hash match are the strongest
evidence available without them.

Re-run all of it with:

```powershell
cd ..\librediscord-checks
.\run-all.ps1 -Network
```

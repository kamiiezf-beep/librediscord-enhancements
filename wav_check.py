#!/usr/bin/env python3
"""Byte-for-byte transliteration of recorder.c's writer, checked against a real
WAV parser.

This does not compile the C. It checks the thing that is actually easy to get
wrong and impossible to see by reading: the header layout, the sizes that get
patched after the fact, and the sample conversion. The Python below mirrors the
C line for line — same constants, same order, same patch-at-close flow — so a
mistake in the C shows up here as a file Python's wave module rejects.

    python wav_check.py
"""

import math
import os
import struct
import sys
import tempfile
import wave

RECORDING_SAMPLE_RATE = 48000
RECORDING_CHANNELS = 2
RECORDING_BITS = 16
RECORDING_HEADER_SIZE = 44
RECORDING_BYTES_PER_FRAME = RECORDING_CHANNELS * (RECORDING_BITS // 8)
RECORDING_MAX_DATA_BYTES = 0xFFFFFFFF - RECORDING_HEADER_SIZE
RECORDING_CONVERT_FRAMES = 1024


def put_u16(value):
    return struct.pack("<H", value & 0xFFFF)


def put_u32(value):
    return struct.pack("<I", value & 0xFFFFFFFF)


def build_header(data_bytes):
    header = b""
    header += b"RIFF"
    header += put_u32(36 + data_bytes)
    header += b"WAVE"
    header += b"fmt "
    header += put_u32(16)
    header += put_u16(1)
    header += put_u16(RECORDING_CHANNELS)
    header += put_u32(RECORDING_SAMPLE_RATE)
    header += put_u32(RECORDING_SAMPLE_RATE * RECORDING_BYTES_PER_FRAME)
    header += put_u16(RECORDING_BYTES_PER_FRAME)
    header += put_u16(RECORDING_BITS)
    header += b"data"
    header += put_u32(data_bytes)
    assert len(header) == RECORDING_HEADER_SIZE, len(header)
    return header


def clamp(sample):
    if sample > 1.0:
        return 1.0
    if sample < -1.0:
        return -1.0
    return sample


def convert(frames):
    out = bytearray()
    for value in frames:
        # lrintf(sample * 32767.0f), rounded half away from zero
        scaled = clamp(value) * 32767.0
        integer = int(math.floor(scaled + 0.5)) if scaled >= 0 else -int(math.floor(-scaled + 0.5))
        if integer > 32767:
            integer = 32767
        if integer < -32768:
            integer = -32768
        out += struct.pack("<h", integer)
    return bytes(out)


class Recorder:
    def __init__(self, path):
        self.file = open(path, "wb")
        self.data_bytes = 0
        self.full = False
        self.file.write(build_header(0))

    def write(self, frames, n_frames):
        if self.full:
            return
        incoming = n_frames * RECORDING_BYTES_PER_FRAME
        if self.data_bytes + incoming > RECORDING_MAX_DATA_BYTES:
            self.full = True
            return

        done = 0
        while done < n_frames:
            chunk = min(n_frames - done, RECORDING_CONVERT_FRAMES)
            block = frames[done * RECORDING_CHANNELS:(done + chunk) * RECORDING_CHANNELS]
            self.file.write(convert(block))
            self.data_bytes += chunk * RECORDING_BYTES_PER_FRAME
            done += chunk

    def close(self):
        self.file.seek(0)
        self.file.write(build_header(self.data_bytes))
        self.file.close()


def main():
    passed = 0
    failed = 0

    def check(name, condition, detail=""):
        nonlocal passed, failed
        if condition:
            passed += 1
            print("  ok    " + name)
        else:
            failed += 1
            print("  FAIL  " + name + ("  -> " + str(detail) if detail else ""))

    # 2.5 seconds of 440 Hz on the left, 220 Hz on the right, at full scale.
    seconds = 2.5
    total_frames = int(RECORDING_SAMPLE_RATE * seconds)
    block = 512
    frames = []
    for i in range(total_frames):
        angle = 2.0 * math.pi * 440.0 * i / RECORDING_SAMPLE_RATE
        angle2 = 2.0 * math.pi * 220.0 * i / RECORDING_SAMPLE_RATE
        frames.append(math.sin(angle) * 0.9)
        frames.append(math.sin(angle2) * 0.9)

    path = os.path.join(tempfile.gettempdir(), "recorder-check.wav")

    recorder = Recorder(path)
    for start in range(0, total_frames, block):
        count = min(block, total_frames - start)
        recorder.write(frames[start * 2:(start + count) * 2], count)
    recorder.close()

    check("data size matches frames written",
          recorder.data_bytes == total_frames * RECORDING_BYTES_PER_FRAME,
          recorder.data_bytes)

    check("file is header plus payload",
          os.path.getsize(path) == RECORDING_HEADER_SIZE + recorder.data_bytes,
          os.path.getsize(path))

    with wave.open(path, "rb") as parsed:
        channels = parsed.getnchannels()
        width = parsed.getsampwidth()
        rate = parsed.getframerate()
        n_frames = parsed.getnframes()
        payload = parsed.readframes(n_frames)

    check("wave module accepts the file", True)
    check("channels", channels == 2, channels)
    check("sample width is 16-bit", width == 2, width)
    check("sample rate", rate == 48000, rate)
    check("frame count", n_frames == total_frames, n_frames)
    check("duration is 2.5 s", abs(n_frames / rate - seconds) < 1e-6, n_frames / rate)
    check("payload length", len(payload) == recorder.data_bytes, len(payload))

    # The patched sizes must be readable from the raw bytes, not only through the
    # parser: this is the part that happens at close(), after the fact.
    with open(path, "rb") as handle:
        raw = handle.read()
    riff_size = struct.unpack("<I", raw[4:8])[0]
    data_size = struct.unpack("<I", raw[40:44])[0]
    check("RIFF size field", riff_size == 36 + recorder.data_bytes, riff_size)
    check("data size field", data_size == recorder.data_bytes, data_size)

    # Clipping: a mix with several people at once goes past unity.
    loud = [2.5, -2.5]
    clipped = convert(loud)
    check("positive clip", struct.unpack("<h", clipped[0:2])[0] == 32767, struct.unpack("<h", clipped[0:2])[0])
    check("negative clip", struct.unpack("<h", clipped[2:4])[0] == -32767, struct.unpack("<h", clipped[2:4])[0])

    zero = convert([0.0, 0.0])
    check("silence is zero", zero == b"\x00\x00\x00\x00", zero)

    # The 4 GiB guard: simulate being one frame short of the limit.
    guard = Recorder(os.path.join(tempfile.gettempdir(), "recorder-guard.wav"))
    guard.data_bytes = RECORDING_MAX_DATA_BYTES - RECORDING_BYTES_PER_FRAME
    guard.write([0.0, 0.0], 1)
    check("one frame at the limit still writes", guard.full is False, guard.full)
    guard.write([0.0, 0.0], 1)
    check("the frame past the limit is refused", guard.full is True, guard.full)
    guard.close()
    os.remove(os.path.join(tempfile.gettempdir(), "recorder-guard.wav"))

    os.remove(path)

    print("")
    print("%d passed, %d failed" % (passed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

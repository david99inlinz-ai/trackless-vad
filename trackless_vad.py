import argparse
import json
import math
import struct
import sys
from contextlib import nullcontext


class PCMFrames:
    def __init__(self, rate):
        if not isinstance(rate, int) or not 100 <= rate <= 384000:
            raise ValueError("rate must be an integer in 100..384000 Hz")
        self.rate = rate
        self.pending = bytearray()
        self.index = 0
        self.finished = False

    def feed(self, data):
        if self.finished:
            raise ValueError("stream already finished")
        offset = 0
        while offset < len(data):
            samples = ((self.index + 1) * self.rate // 100) - (self.index * self.rate // 100)
            take = min(2 * samples - len(self.pending), len(data) - offset)
            self.pending.extend(data[offset:offset + take])
            offset += take
            if len(self.pending) == 2 * samples:
                frame = bytes(self.pending)
                self.pending.clear()
                self.index += 1
                yield frame

    def finish(self):
        if self.finished:
            return b""
        if len(self.pending) % 2:
            raise ValueError("truncated PCM16 sample at end of input")
        self.finished = True
        tail = bytes(self.pending)
        self.pending.clear()
        return tail


class ActivityDetector:
    def __init__(self, rate=16000, threshold_db=-45.0, start_ms=90, hangover_ms=500):
        self.frames = PCMFrames(rate)
        if not math.isfinite(threshold_db) or not -120 <= threshold_db <= 0:
            raise ValueError("threshold must be between -120 and 0 dBFS")
        if not all(isinstance(x, int) and x > 0 for x in (start_ms, hangover_ms)):
            raise ValueError("duration thresholds must be positive integer milliseconds")
        self.threshold_power = 32768**2 * 10**(threshold_db / 10)
        self.onset = (rate * start_ms + 999) // 1000
        self.release = (rate * hangover_ms + 999) // 1000
        self.position = self.run = 0
        self.active = False

    def _consume(self, frame):
        length = len(frame) // 2
        self.position += length
        power = sum(x*x for (x,) in struct.iter_unpack("<h", frame))
        above = power > length * self.threshold_power
        self.run = self.run + length if above != self.active else 0
        if self.run < (self.release if self.active else self.onset):
            return []
        self.active = not self.active
        self.run = 0
        return [{"kind": "start" if self.active else "end", "sample": self.position}]

    def feed(self, pcm):
        return [event for frame in self.frames.feed(pcm) for event in self._consume(frame)]

    def finish(self):
        tail = self.frames.finish()
        events = self._consume(tail) if tail else []
        if self.active:
            self.active = False
            events.append({"kind": "end", "sample": self.position})
        return events


class FramedEnergyVAD:
    def __init__(self, vad):
        self.vad = vad
        self.frames = PCMFrames(vad.rate)

    def feed(self, pcm):
        return [event for frame in self.frames.feed(pcm)
                for event in self.vad.feed(frame, emit_speech=False)]

    def finish(self):
        if self.frames.finished:
            return []
        tail = self.frames.finish()
        events = self.vad.feed(tail, emit_speech=False) if tail else []
        return events + self.vad.flush()


def main(argv=None):
    p = argparse.ArgumentParser(description="Print sample-indexed energy activity events from mono s16le PCM.")
    p.add_argument("input", nargs="?", default="-", help="raw PCM file or - for stdin")
    p.add_argument("--rate", type=int, default=16000)
    p.add_argument("--threshold-db", type=float, default=-45)
    p.add_argument("--start-ms", type=int, default=90)
    p.add_argument("--hangover-ms", type=int, default=500)
    args = p.parse_args(argv)
    try:
        detector = ActivityDetector(args.rate, args.threshold_db, args.start_ms, args.hangover_ms)
        with nullcontext(sys.stdin.buffer) if args.input == "-" else open(args.input, "rb") as source:
            for packet in iter(lambda: source.read(16384), b""):
                for event in detector.feed(packet):
                    print(json.dumps(event))
            for event in detector.finish():
                print(json.dumps(event))
    except (OSError, ValueError) as error:
        p.exit(2, f"trackless-vad: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

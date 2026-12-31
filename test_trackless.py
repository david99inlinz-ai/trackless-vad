import importlib.util
import itertools
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import unittest

from trackless_vad import ActivityDetector, FramedEnergyVAD, PCMFrames


def signal(rate, duration):
    return (bytes(2 * (310 * rate // 1000)) + struct.pack("<hh", 4600, -4600) * (duration * rate // 2000)
            + bytes(2 * (700 * rate // 1000)))


def replay(detector, data, sizes):
    pos = 0
    events = []
    for size in itertools.cycle(sizes):
        if pos >= len(data):
            break
        events.extend(detector.feed(data[pos:pos+size]))
        pos += size
    return events + detector.finish()


LAYOUTS = [(320,), (640,), (960,), (1280,), (1, 17, 757, 388), (65536,)]


class Tests(unittest.TestCase):
    def test_same_signal(self):
        for duration, expected in ((60, []), (120, [{"kind":"start","sample":6400},{"kind":"end","sample":14880}])):
            for layout in LAYOUTS:
                with self.subTest(duration=duration, layout=layout):
                    self.assertEqual(replay(ActivityDetector(), signal(16000,duration),layout),expected)

    def test_fractional_window_and_tail(self):
        pcm = bytes(22050 * 2 + 6)
        for layout in LAYOUTS:
            frames = PCMFrames(22050)
            pos, windows = 0, []
            for size in itertools.cycle(layout):
                if pos >= len(pcm):
                    break
                windows.extend(frames.feed(pcm[pos:pos+size]))
                pos += size
            self.assertEqual([len(w) for w in windows], [440,442]*50)
            self.assertEqual(frames.finish(), bytes(6))
            self.assertEqual(frames.finish(), b"")

    def test_end_of_stream(self):
        detector = ActivityDetector(start_ms=15)
        self.assertEqual(detector.feed(struct.pack("<h", 4600)*240), [])
        self.assertEqual(detector.finish(), [{"kind":"start","sample":240},{"kind":"end","sample":240}])
        self.assertEqual(detector.finish(), [])
        with self.assertRaises(ValueError):
            detector.feed(b"abc")
        detector = ActivityDetector()
        detector.feed(b"X")
        with self.assertRaises(ValueError):
            detector.finish()

    def test_cli(self):
        cli = [sys.executable, str(Path(__file__).with_name("trackless_vad.py"))]
        ok = subprocess.run(cli, input=signal(16000,120), capture_output=True, check=True)
        self.assertEqual([json.loads(x)["sample"] for x in ok.stdout.splitlines()], [6400,14880])
        self.assertEqual(subprocess.run(cli, input=b"X", capture_output=True).returncode,2)

    @unittest.skipUnless(os.environ.get("FREEFALL_VAD"), "set FREEFALL_VAD to the reviewed pinned vad.py")
    def test_original_and_corrected_freefall(self):
        spec = importlib.util.spec_from_file_location("freefall_original", os.environ["FREEFALL_VAD"])
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        for duration in (60,120):
            data = signal(16000,duration)
            for step in (10,20,30,40):
                vad = module.EnergyVAD()
                events = [e.kind for i in range(0,len(data),32*step)
                          for e in vad.feed(data[i:i+32*step],emit_speech=False)] + [e.kind for e in vad.flush()]
                self.assertEqual(events, ["start","end"] if duration==120 or step in (30,40) else [])
            reference = None
            for layout in LAYOUTS:
                events = replay(FramedEnergyVAD(module.EnergyVAD()),data,layout)
                self.assertEqual([e.kind for e in events], ["start","end"] if duration==120 else [])
                if reference is None:
                    reference = events
                self.assertEqual(events,reference)

if __name__ == "__main__":
    unittest.main()

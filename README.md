# Trackless VAD

Turn a raw mono signed 16-bit little-endian PCM stream into JSON Lines of energy activity. A network packet can split anywhere, even between the two bytes of a sample. The detector evaluates fixed 10 ms windows on the stream clock, carries partial windows between reads, and processes the final short window once.

## CLI

Requires Python 3.10+ and its standard library. Pass a raw PCM file or use stdin.

```sh
python trackless_vad.py --rate 16000 --start-ms 90 --hangover-ms 500 stream.pcm
python trackless_vad.py --rate 24000 --threshold-db -40 < stream.pcm
```

Each event gives the exclusive sample index at which the detector confirmed a change. For example, `{"kind":"start","sample":6400}` means that 6,400 samples have been consumed. At 16 kHz this is 400 ms. Defaults are 16 kHz and −45 dBFS. At end of input the detector closes any active span. A truncated sample returns exit code 2. Headered formats such as WAV must first be decoded to raw mono s16le.

## Library

```python
from trackless_vad import ActivityDetector

detector = ActivityDetector(rate=16000)
for packet in packets:
    for event in detector.feed(packet):
        handle(event)
for event in detector.finish():
    handle(event)
```

Create one detector per stream. Each window qualifies by RMS energy. Opening and closing require consecutive qualifying sample counts. For rates such as 22,050 Hz, alternating frame lengths follow the sample clock without accumulated rounding error. The detector stores at most one incomplete window and returns events for the supplied packet. It does not retain audio. A steady machine tone can trigger it. No speech-recognition or speaker-identification accuracy has been measured.

## Freefall comparison and integration

[Freefall issue #2333](https://github.com/walidboulanouar/freefall/issues/2333), reported by **oatnayuy**, describes a short signal creating a spurious utterance under ordinary packet sizes. The existing [upstream proposal #2501](https://github.com/walidboulanouar/freefall/pull/2501) was closed without merging. This comparison uses the [MIT-licensed EnergyVAD in v0.6.0](https://github.com/walidboulanouar/freefall/blob/fa158a33c32015ba89e0bc81e23e38678ca09824/src/freefall/audio/vad.py) by the Freefall contributors.

The input consisted of 310 ms of zeros, 60 ms of alternating ±4600 PCM16 values, and 700 ms of zeros at 16 kHz. With the original 90 ms start threshold:

| Feed size | Original Freefall events (ms) | Freefall through the adapter |
| --- | --- | --- |
| 10 or 20 ms | None | None |
| 30 ms | Start 390, end 900 | None |
| 40 ms | Start 400, end 920 | None |

With a 120 ms positive control, the adapter gives start at 400 ms and end at 930 ms across all six tested layouts. The original detector chose end times ranging from 930 to 960 ms. This checks synthetic signal delivery and event timing. It does not establish real-world classification performance.

To keep Freefall's adaptive detector, wrap a fresh instance at the segment-event consumer:

```python
from freefall.audio.vad import EnergyVAD
from trackless_vad import FramedEnergyVAD

detector = FramedEnergyVAD(EnergyVAD(rate=16000))
events = detector.feed(packet)
final_events = detector.finish()
```

The optional adapter forwards Freefall's native start and end events, including their native payloads. It suppresses intermediate speech snapshots. Use it when the consumer needs completed segments, and create a fresh wrapper and detector for each new stream. The standalone CLI uses its own fixed energy threshold. The upstream desktop voice pipeline and interim-transcription behavior have not been tested.

## Tests

```sh
python -B -m unittest -v
```

Set `FREEFALL_VAD` to a local, reviewed copy of the pinned `vad.py` to include the original-versus-adapter comparison. The standalone tests compare fixed packets, irregular byte splits, and a single large packet. All test signals are constructed in memory. Freefall is optional, and its source is not bundled.

[MIT license](LICENSE)

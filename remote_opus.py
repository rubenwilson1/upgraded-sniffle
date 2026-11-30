"""Opus packet codec for remote audio; network transport is separate."""
import numpy as np
from fractions import Fraction

RATE = 48000
FRAME = 960

class RemoteOpusEncoder:
    def __init__(self, bitrate=128000, channels=2):
        import av
        if channels not in (1, 2):
            raise ValueError("Canales inválidos")
        self.av = av
        self.channels = channels
        self.layout = "stereo" if channels == 2 else "mono"
        self.codec = av.CodecContext.create("libopus", "w")
        self.codec.sample_rate = RATE
        self.codec.layout = self.layout
        self.codec.format = "flt"
        self.codec.bit_rate = max(32000, min(256000, int(bitrate)))
        self.codec.time_base = Fraction(1, RATE)
        self.codec.options = {"application": "audio", "frame_duration": "20", "compression_level": "10", "vbr": "on"}
        self.codec.open()
        self.pts = 0

    def encode(self, pcm):
        block = np.asarray(pcm, dtype=np.float32)
        if block.shape != (FRAME, self.channels):
            raise ValueError("Se requiere un bloque Opus de 20 ms a 48 kHz")
        # Reserve headroom for codec reconstruction peaks; avoid hard clipping.
        block = np.nan_to_num(block, nan=0.0, posinf=0.0, neginf=0.0)
        block = block * np.float32(0.794328)
        peak = np.max(np.abs(block))
        if peak > 0.95:
            block = block * np.float32(0.95 / peak)
        block = np.ascontiguousarray(block, dtype=np.float32)
        frame = self.av.AudioFrame.from_ndarray(
            block.reshape(1, -1), format="flt", layout=self.layout)
        frame.sample_rate = RATE
        frame.time_base = Fraction(1, RATE)
        frame.pts = self.pts
        self.pts += FRAME
        return [bytes(packet) for packet in self.codec.encode(frame)]

class RemoteOpusDecoder:
    def __init__(self, channels=2):
        import av
        if channels not in (1, 2):
            raise ValueError("Canales inválidos")
        self.av = av
        self.channels = channels
        self.codec = av.CodecContext.create("opus", "r")
        self.codec.sample_rate = RATE
        self.codec.layout = "stereo" if channels == 2 else "mono"
        self.codec.open()
        self.resampler = av.AudioResampler(format="fltp",
            layout="stereo" if channels == 2 else "mono", rate=RATE)

    def decode(self, packet):
        if not packet or len(packet) > 4000:
            raise ValueError("Paquete Opus inválido")
        blocks = []
        for frame in self.codec.decode(self.av.Packet(packet)):
            for converted in self.resampler.resample(frame):
                blocks.append(np.ascontiguousarray(converted.to_ndarray().T,
                                                   dtype=np.float32))
        return blocks

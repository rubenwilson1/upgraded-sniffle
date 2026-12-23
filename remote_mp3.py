"""Optional MPEG Layer III remote audio. IDs do not overlap legacy PCM/Opus."""
import numpy as np

_RATES = (8,16,24,32,40,48,56,64,80,96,112,128,144,160,192,224,256,320)
LEGACY_MP3_FORMATS = {
    2_000_000 + kbps * 10 + channels: (
        {8:12000 if channels == 1 else 8000, 16:24000 if channels == 1 else 16000,
         24:24000, 32:48000 if channels == 1 else 44100, 144:24000}.get(kbps,48000),
        channels, kbps * 1000)
    for channels in (1,2) for kbps in _RATES
}


REMOTE_MP3_RATE = 44_100
# MPEG-1 Layer III CBR table. Other requested rates are silently rounded by LAME.
_FIXED_RATES = (32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
# Distinct wire IDs: a previous sender must never claim to serve 44.1 kHz
# while sending its old 48 kHz (or lower) mode. Keep the old origin IDs intact.
FIXED_MP3_FORMATS = {
    2_100_000 + kbps * 10 + channels: (REMOTE_MP3_RATE, channels, kbps * 1000)
    for channels in (1, 2) for kbps in _FIXED_RATES
}
MP3_FORMATS = {**LEGACY_MP3_FORMATS, **FIXED_MP3_FORMATS}


def mp3_label(code):
    rate, channels, bitrate = MP3_FORMATS[code]
    return f"MP3 {bitrate//1000} kbps {'mono' if channels == 1 else 'estéreo'} ({rate} Hz)"


class RemoteMP3Encoder:
    def __init__(self, code):
        import av
        rate, channels, bitrate = MP3_FORMATS[code]
        self.av = av
        self.channels = channels
        self.layout = 'mono' if channels == 1 else 'stereo'
        self.codec = av.CodecContext.create('libmp3lame','w')
        self.codec.sample_rate = rate
        self.codec.layout = self.layout
        self.codec.format = 'fltp'
        self.codec.bit_rate = bitrate
        # Each transport audio packet remains decodable after dropping an older
        # packet. No inter-frame bit reservoir across network queue boundaries.
        self.codec.options = {'reservoir':'0'}
        self.codec.open()
        self.frame_size = self.codec.frame_size
        if self.frame_size not in (576,1152):
            raise ValueError('Tamaño de trama MP3 inesperado')

    def encode(self, stereo):
        planar = (stereo.mean(axis=1)[None,:] if self.channels == 1 else stereo.T)
        frame = self.av.AudioFrame.from_ndarray(np.ascontiguousarray(planar,dtype=np.float32),
                                                format='fltp',layout=self.layout)
        frame.sample_rate = self.codec.sample_rate
        return [bytes(p) for p in self.codec.encode(frame)]


class RemoteMP3Decoder:
    def __init__(self, code):
        import av
        self.av = av
        self.rate, self.channels, _ = MP3_FORMATS[code]
        self.codec = av.CodecContext.create('mp3float','r')

    def decode(self, packet):
        frames = self.codec.decode(self.av.Packet(packet))
        result = []
        for f in frames:
            if f.sample_rate != self.rate or f.layout.nb_channels != self.channels or f.samples not in (576,1152):
                raise ValueError('Trama MP3 incompatible con el formato remoto')
            pcm = f.to_ndarray().T
            result.append(np.ascontiguousarray(np.repeat(pcm,2,axis=1) if self.channels == 1 else pcm))
        return result

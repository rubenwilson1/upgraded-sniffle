"""Shared remote PCM format identifiers; legacy stereo IDs remain unchanged."""
PCM_FORMATS = {}
for rate in (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000):
    for channels in (1, 2):
        bits = rate * channels * 16
        code = bits if channels == 2 and rate in (44100, 48000) else bits + channels
        PCM_FORMATS[code] = (rate, channels)
OPUS_FORMATS = tuple(n*1000 for n in (8,16,32,48,64,80,96,112,128,160,192,224,256))
def wire_bitrate(code):
    if code in PCM_FORMATS:
        rate, channels = PCM_FORMATS[code]
        return rate * channels * 16
    return code
def pcm_label(code):
    rate, channels = PCM_FORMATS[code]
    return f"PCM {rate} Hz {'mono' if channels == 1 else 'estéreo'} 16 bits ({wire_bitrate(code)/1000:g} kbps)"

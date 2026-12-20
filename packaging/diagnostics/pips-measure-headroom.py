"""Offline only: measure the specified signal mixed after the Procesor.

Use a finished stereo WAV and the intended signal level. A dry input needs a
verified settings snapshot and an explicit AGC routing choice. No playback,
configuration change, export of user settings, or assumption about future peaks.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
from scipy.signal import resample_poly
import soundfile as sf

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from native_mixer import _lib, process_deck_audio, time_pips


BLOCK=1024
OVERSAMPLE=4


def db(value):
    return round(float(20*np.log10(value)),3) if value>0 else None


def true_peaks(stereo):
    return np.max(np.abs(resample_poly(stereo,OVERSAMPLE,1,axis=0)),axis=0)


def pips(rate,percent):
    one=round(rate*.1); last=5*one
    raw=time_pips(0,5*rate+last,1000,one,last,rate,rate,100,max(1,min(one//2,round(rate*.005))))
    if raw is None:raise ValueError('Falta la generación nativa de pitidos')
    out,_=process_deck_audio(raw,1.,1.,percent/100.,0,len(raw),0.,0.,'linear')
    if out is None or not np.isfinite(out).all():raise ValueError('El PCM de prueba no es válido')
    return out


def configured_render(x,rate,snapshot,agc):
    from processor_preview import read_output_settings
    from processor_preview_engine import BlockProcessor
    from agc import AgcProcessor,read_agc_settings
    if not (snapshot/'procesor-preescucha.json').is_file():
        raise ValueError('Faltan los ajustes guardados; no se sustituirán por valores de fábrica')
    if (snapshot/'procesor-activo.json').is_file() and json.loads((snapshot/'procesor-activo.json').read_text(encoding='utf-8-sig')).get('enabled') is False:
        raise ValueError('Procesor deshabilitado en la copia; confirma la ruta antes de medirla')
    proc=BlockProcessor(_lib,rate,read_output_settings(snapshot/'procesor-preescucha.json',snapshot/'procesor-techo.json'))
    automatic=None
    if agc=='on':
        if not (snapshot/'agc.json').is_file():raise ValueError('Se indicó AGC activo pero faltan sus ajustes')
        settings=read_agc_settings(snapshot/'agc.json')
        if not settings['enabled']:raise ValueError('La copia y el estado AGC previsto no coinciden')
        automatic=AgcProcessor(rate,settings)
    try:
        out=[]
        for start in range(0,len(x),BLOCK):
            block=x[start:start+BLOCK]
            out.append(proc.process(automatic.process(block) if automatic is not None else block))
        return np.concatenate(out,axis=0)
    finally:
        proc.close()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('wav',type=Path)
    p.add_argument('--input',choices=('post-procesor','dry'),required=True)
    p.add_argument('--snapshot',type=Path)
    p.add_argument('--agc-route',choices=('on','off'))
    p.add_argument('--signal-level',type=float)
    p.add_argument('--reference-dbtp',type=float,required=True,help='Measurement reference, does not configure a limiter')
    p.add_argument('--at',type=float,action='append',default=[],help='Signal start time in the WAV, seconds; repeat for comparisons')
    a=p.parse_args()
    if not -12<=a.reference_dbtp<=0:p.error('Referencia de medición inválida')
    level=a.signal_level
    if a.snapshot and (a.snapshot/'senales-nivel.json').is_file():
        stored=json.loads((a.snapshot/'senales-nivel.json').read_text(encoding='utf-8-sig'))
        v=stored.get('volumen_efectivo')
        if v is not None and level is not None and v!=level:p.error('El nivel explícito no coincide con la copia')
        if level is None:level=v
    if level is None or not 0<level<=100:p.error('Falta el volumen real de las señales, entre 1 y 100')
    info=sf.info(a.wav)
    if info.format not in ('WAV','WAVEX','RF64') or info.channels!=2 or info.samplerate not in (44100,48000) or not 6<=info.duration<=95:
        p.error('Necesito WAV PCM estéreo a 44,1/48 kHz, de 6 a 95 segundos')
    pcm,rate=sf.read(a.wav,always_2d=True,dtype='float32')
    if not np.isfinite(pcm).all():p.error('Hay samples inválidos')
    if a.input=='dry':
        if not a.snapshot or a.agc_route is None:p.error('La señal cruda requiere copia de ajustes y estado AGC del destino')
        pcm=configured_render(pcm,rate,a.snapshot,a.agc_route)
    elif a.agc_route is not None:p.error('No se vuelve a aplicar AGC al WAV final')
    tone=pips(rate,level)
    base_tp=true_peaks(pcm);tone_tp=true_peaks(tone)
    if not a.at:
        # Both ends and the strongest instantaneous passages, without assuming a music/clock alignment.
        last=len(pcm)-len(tone);strength=np.max(np.abs(pcm),axis=1)
        positions={0,last,last//2}
        for lo in range(0,len(pcm),rate):
            peak=lo+int(np.argmax(strength[lo:lo+rate]))
            for pulse in (0,2,5):
                start=int(np.clip(peak-pulse*rate-round(.045*rate),0,last));positions.add(start)
    else:
        positions={round(x*rate) for x in a.at}
        if min(positions)<0 or max(positions)+len(tone)>len(pcm):p.error('La secuencia no cabe en uno de los instantes dados')
    rows=[]
    for start in sorted(positions):
        # Linear addition with no limiting, attenuation, or export. Assess clipping BEFORE conversion.
        part=pcm[start:start+len(tone)] + tone
        peak=float(max(true_peaks(part)))
        rows.append((peak,start,int(np.count_nonzero(np.abs(part)>1))))
    worst=max(rows)
    ceiling=10**(a.reference_dbtp/20)
    guaranteed_bound=float(max(base_tp+tone_tp))
    print(json.dumps(dict(input_stage=a.input,seconds=round(info.duration,3),rate=rate,signal_volume=level,reference_dbTP=a.reference_dbtp,
        estimate_method='4x interpolation',base_dbTP_by_channel=[db(x) for x in base_tp],pips_dbTP_by_channel=[db(x) for x in tone_tp],
        base_samples_at_or_over_fullscale=int(np.count_nonzero(np.abs(pcm)>=1)),
        measured_candidate_peak_dbTP=db(max(float(max(base_tp)),worst[0])),loudest_candidate_at_s=round(worst[1]/rate,6),
        candidate_clipped_trials=sum(row[2]>0 for row in rows),tested_alignments=len(rows),
        conservative_any_alignment_bound_dbTP=db(guaranteed_bound),
        conservative_sample_margin_db=round(a.reference_dbtp-db(guaranteed_bound),3),
        required_base_dbTP_by_channel=[db(x) for x in ceiling-tone_tp],
        bound_pass_for_this_capture_only=bool(guaranteed_bound<=ceiling)),ensure_ascii=False,indent=2))


if __name__=='__main__':main()

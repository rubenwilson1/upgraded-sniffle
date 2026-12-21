"""Separate early bulletin energy from a known tock-to-voice boundary."""
import numpy as np

EARLY_LEVEL_LIMIT = .025
REFERENCE_MAX_RMS = .00004


def _basis(a, b, rate, freq):
    phase = 2*np.pi*freq*np.arange(a,b)/rate
    return np.column_stack((np.sin(phase), np.cos(phase)))


def early_news_level(pcm, sample_rate, window, bands, span, voice_start, news_freq):
    """Keep every bin; model known signals in one bin without fitting it.

    A distinct PCM witness supplies voice_start. The reference coefficients
    come entirely from adjacent unchanged data, never the bin under test.
    If references cannot be established, leave the original gate unchanged.
    """
    index=voice_start//window
    raw=float(np.max(bands[:span,1]))
    if not 3<=index<span or voice_start%window==0:
        return raw,None
    low=index*window; high=low+window
    if high+3*window>len(pcm):
        return raw,None
    left=pcm[low-3*window:low]; right=pcm[high:high+3*window]
    gram_l=_basis(low-3*window,low,sample_rate,1000)
    gram_r=_basis(high,high+3*window,sample_rate,317)
    coef_l=np.linalg.lstsq(gram_l,left,rcond=None)[0]
    coef_r=np.linalg.lstsq(gram_r,right,rcond=None)[0]
    rms=lambda x: float(np.sqrt(np.mean(np.square(x))))
    if min(np.linalg.norm(coef_l),np.linalg.norm(coef_r))<=.075:
        return raw,None
    if max(rms(left-gram_l@coef_l),rms(right-gram_r@coef_r))>REFERENCE_MAX_RMS:
        return raw,None
    expected=np.r_[(_basis(low,voice_start,sample_rate,1000)@coef_l),
                   (_basis(voice_start,high,sample_rate,317)@coef_r)]
    residual=pcm[low:high]-expected
    fit=np.column_stack([_basis(0,window,sample_rate,f) for f in (317,news_freq,761,1000)])
    target_projector=np.linalg.pinv(fit)[2:4]
    value=float(np.linalg.norm(target_projector@residual))
    # Check the entire original prefix with only that modelled bin replaced.
    original=bands[:span,1].copy(); original[index]=value
    return float(original.max()), dict(bin=index,raw_window=float(bands[index,1]),
             residual_window=value,original_prefix=raw,used_samples=len(residual),
             voice_start_sample=voice_start)

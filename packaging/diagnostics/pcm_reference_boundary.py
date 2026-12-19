"""Report the boundary between two known decoded fixture files, including MP3.

Rather than fitting a pure sine to the lossy codec tail, correlate non-periodic
interior markers against the actual decoded samples. Markers sit away from the
boundary so a short genuine overlap cannot obscure them.
"""
import numpy as np


def _locate(pcm, template, estimate, sample_rate):
    radius = round(sample_rate*.045)
    first = max(0,estimate-radius)
    region = np.asarray(pcm[first:estimate+radius+len(template)],dtype=np.float64)
    template = np.asarray(template,dtype=np.float64)
    if len(region)<len(template) or not np.any(template):
        raise AssertionError('PCM witness unavailable at expected boundary')
    scores = np.correlate(region,template,'valid')
    power = np.r_[0.,np.cumsum(region*region)]
    norm = np.sqrt(np.maximum((power[len(template):]-power[:-len(template)])*float(template@template),1e-15))
    scores /= norm
    best = int(np.argmax(scores))
    far = np.abs(np.arange(len(scores))-best)>round(.003*sample_rate)
    second = float(np.max(scores[far])) if np.any(far) else 0.
    if scores[best]<.97 or scores[best]-second<.0003:
        raise AssertionError(('Decoded PCM witness is not unambiguous', float(scores[best]),second))
    return first+best,float(scores[best])


def decoded_boundary(pcm, sample_rate, outgoing, incoming, expected_out_end, expected_in_start):
    """Return signed sample separation, with negative values indicating overlap."""
    away, width = round(sample_rate*.045),round(sample_rate*.16)
    left = len(outgoing)-away-width
    right = away
    assert left>=0 and len(incoming)>=right+width
    left_at,left_score = _locate(pcm,outgoing[left:left+width],expected_out_end-(len(outgoing)-left),sample_rate)
    right_at,right_score = _locate(pcm,incoming[right:right+width],expected_in_start+right,sample_rate)
    old_end = left_at+(len(outgoing)-left)
    new_start = right_at-right
    result = dict(gap_samples=new_start-old_end,old_end=old_end,new_start=new_start,
                  confidence=(round(left_score,5),round(right_score,5)))
    if new_start<old_end:
        observed = np.asarray(pcm[new_start:old_end],dtype=np.float64)
        old_witness = outgoing[left:left+width].astype(np.float64)
        new_witness = incoming[right:right+width].astype(np.float64)
        gain_a = float(pcm[left_at:left_at+width] @ old_witness)/float(old_witness @ old_witness)
        gain_b = float(pcm[right_at:right_at+width] @ new_witness)/float(new_witness @ new_witness)
        a = outgoing[-len(observed):].astype(np.float64)*gain_a
        b = incoming[:len(observed)].astype(np.float64)*gain_b
        exclusive_a = np.r_[0.,np.cumsum((observed-a)**2)]
        exclusive_b = np.r_[0.,np.cumsum((observed-b)**2)]
        unshared = exclusive_a + exclusive_b[-1] - exclusive_b
        cut = int(np.argmin(unshared))
        result['shared'] = dict(simultaneous_rms=round(float(np.sqrt(np.mean((observed-a-b)**2))),6),
                                best_cut_rms=round(float(np.sqrt(max(0.,unshared[cut])/len(observed))),6),
                                cut_sample=new_start+cut)
    return result

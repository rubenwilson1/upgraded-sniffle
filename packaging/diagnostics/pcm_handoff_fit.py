"""Diagnostic only: compare distinct-tone handoffs at sample resolution.

The existing 10 ms assertions still decide pass/fail. This fit tells us whether
one shared analysis window came from a clean cut, actual overlap, or an
unmodelled signal. It makes no changes to playback.
"""
import numpy as np


def handoff_fit(pcm, sample_rate, frequencies, outgoing, incoming, window):
    if not len(outgoing) or not len(incoming):
        return {'reason':'missing audible segment'}
    lo = min(int(outgoing[-1]), int(incoming[0])) * window
    hi = (max(int(outgoing[-1]), int(incoming[0])) + 1) * window
    if hi - lo > 12 * window or lo < 3 * window or hi + 3 * window > len(pcm):
        return {'reason':'boundary outside diagnostic region', 'old_last_bin':int(outgoing[-1]), 'new_first_bin':int(incoming[0])}
    n = np.arange(lo-3*window, hi+3*window, dtype=float)
    axis = 2*np.pi*n/sample_rate
    bases = [np.column_stack((np.sin(axis*f), np.cos(axis*f))) for f in frequencies]
    span = pcm[lo-3*window:hi+3*window].astype(float)
    flank = 3*window
    sides = (slice(None,flank),slice(-flank,None))
    old,new = [b @ np.linalg.lstsq(b[side], span[side], rcond=None)[0] for b,side in zip(bases,sides)]
    rms = lambda data: round(float(np.sqrt(np.mean(data*data))), 6)
    observed = span[flank:-flank]
    old_n,new_n = old[flank:-flank],new[flank:-flank]
    costs = [(observed-wave)**2 for wave in (old_n,new_n,np.zeros_like(observed),old_n+new_n)]
    prefix = [np.r_[0.,np.cumsum(c)] for c in costs]
    old_cost,new_cost,gap_cost,both_cost = prefix
    # Distinct start/end: old then (silence or both), then new. Find the best
    # interval in O(n) for each hypothesis and also force a clean cut.
    cut = old_cost + new_cost[-1] - new_cost
    cut_at = int(np.argmin(cut))
    def interval(middle):
        left = old_cost-middle
        best_left = 0
        best = (float(cut[cut_at]),cut_at,cut_at)
        for right in range(len(left)):
            if left[right] < left[best_left]:
                best_left = right
            cost = float(left[best_left]+middle[right]+new_cost[-1]-new_cost[right])
            if cost < best[0]:
                best = (max(0.,cost),best_left,right)
        return {'samples':best[2]-best[1], 'start_in_boundary_samples':best[1],
                'rms':round((best[0]/len(observed))**.5,6)}
    return {'old_last_bin':int(outgoing[-1]), 'new_first_bin':int(incoming[0]),
            'left_flank_rms':rms(span[:flank]-old[:flank]), 'right_flank_rms':rms(span[-flank:]-new[-flank:]),
            'cut':{'samples':cut_at,'rms':round((max(0.,float(cut[cut_at]))/len(observed))**.5,6)},
            'gap':interval(gap_cost), 'overlap':interval(both_cost)}


def verified_disjoint_handoff(pcm, sample_rate, frequencies, outgoing, incoming, window):
    """Prove disjoint PCM, even if a 10 ms analysis bin straddles the cut.

    The normal detection still enforces tone duration and the order of all
    non-shared bins. Only an exactly shared bin needs the strict sample fit.
    Unmodelled signals, shared adjacent bins, and measured overlap all fail.
    """
    if not len(outgoing) or not len(incoming):
        return False
    if int(outgoing[-1]) < int(incoming[0]):
        return True
    if int(outgoing[-1]) != int(incoming[0]):
        return False
    fit = handoff_fit(pcm, sample_rate, frequencies, outgoing, incoming, window)
    if 'cut' not in fit:
        return False
    # At roughly twice the 16-bit fixture's observed PCM quantization RMS.
    # A mixed millisecond cannot fit this disjoint model (negative controls).
    pcm_quantization_rms = .00004
    return (max(fit['left_flank_rms'], fit['right_flank_rms'], fit['cut']['rms']) <= pcm_quantization_rms
            and fit['overlap']['samples'] == 0)

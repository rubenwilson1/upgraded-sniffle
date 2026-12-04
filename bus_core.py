"""Referencia en Python puro del calculo de una salida del bus (hito H1 del motor C++).

No importa main_app ni librerias nativas. Sirve de patron para el banco de paridad."""
import numpy as np

REPLACED = frozenset(("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "relay"))
DUCKED = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías", "deck_3_Auxiliar", "relay")
LOCAL_PROGRAMME = ("deck_1_Principal", "deck_5_Principal B", "deck_2_Sintonías")


def mix_output_reference(blocks, routes, exclusive_hourly, preview, remote, event_source,
                         pad, duck, previous, toks, toks_sources, toks_intro, volume):
    """blocks: dict id -> (frames,2) float32. duck: escalar o array (frames,1) float32."""
    frames = len(next(iter(blocks.values()))) if blocks else 0
    mix = np.zeros((frames, 2), dtype=np.float32)
    for sid, block in blocks.items():
        allowed = routes is None or routes.get(sid, not sid.startswith(("mic_", "line_")))
        if not (allowed and (not exclusive_hourly or sid != "relay") and (preview or sid != "preview")
                and (not remote or sid not in REPLACED or sid == event_source)):
            continue
        local = sid in LOCAL_PROGRAMME
        g_pad = pad if local else 1.0
        g_prev = previous if local or sid == "relay" else 1.0
        g_toks = toks if sid in toks_sources or sid == toks_intro or sid == "relay" else 1.0
        g_duck = duck if sid in DUCKED else 1.0
        gain = np.float32(1.0) * np.asarray(g_pad * g_duck * g_prev * g_toks, dtype=np.float32)
        mix += block * gain
    return np.clip(mix * np.float32(volume), -1, 1).astype(np.float32)

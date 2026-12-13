"""Run the deferred-hourly regression cases in the Windows release suite."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))


def load_tests(loader, standard_tests, pattern):
    return loader.loadTestsFromNames([
        'test_finish_dispatches_pending_event.FinishDispatchesPendingEventTests.'
        'test_locucion_diferida_suena_antes_del_informativo_y_de_la_lista',
        'test_finish_dispatches_pending_event.FinishDispatchesPendingEventTests.'
        'test_locucion_diferida_no_encontrada_lanza_informativo_en_el_mismo_callback',
        'test_finish_dispatches_pending_event.FinishDispatchesPendingEventTests.'
        'test_inmediato_o_minuto_no_armado_no_buscan_el_archivo',
        'test_event_priority_dispatch.PriorityDispatchTests.'
        'test_locucion_sin_tok_entra_en_el_primer_tick_del_minuto',
    ])

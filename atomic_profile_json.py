"""Atomic profile JSON writes without sharing or deleting a legacy temp path."""
import json
import logging
import os
import tempfile


def write_profile_json(path, data):
    target = os.path.abspath(path)
    staging = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=os.path.dirname(target),
                                         prefix=os.path.basename(target)+'.', suffix='.tmp', delete=False) as stream:
            staging = stream.name
            json.dump(data,stream,indent=4,ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows requires the handle above to be closed. A locked/denied final
        # path remains a real error; do not change permissions or truncate it.
        os.replace(staging,target)
        staging = None
    finally:
        if staging is not None:
            try:
                os.unlink(staging)
            except FileNotFoundError:
                pass
            except OSError:
                logging.getLogger(__name__).warning('No se pudo retirar el temporal de guardado propio',exc_info=True)

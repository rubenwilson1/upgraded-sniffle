"""Datos y orden explícito del Gestor de programas enlatados."""
from datetime import datetime, time, timedelta
import ntpath
import os
import re
import stat

from promos import AUDIO_EXTENSIONS


def clock_values(text, maximum):
    values = [value.strip() for value in text.split(',')]
    if any(not re.fullmatch(r'[0-9]{1,2}', value) or int(value)>maximum for value in values):
        raise ValueError(f'Escribe valores de 0 a {maximum} separados por comas.')
    return sorted({int(value) for value in values})


def make_times(days, hours, minutes, seconds):
    weekdays = sorted({d for d in days if type(d) is int and 0 <= d <= 6})
    if not weekdays:
        raise ValueError('Marca al menos un día de la semana.')
    return [dict(days=weekdays, time=time(h,m,s).isoformat()) for h in clock_values(hours,23)
            for m in clock_values(minutes,59) for s in clock_values(seconds,59)]


def audio_name(value):
    return (isinstance(value, str) and bool(value) and not ntpath.splitdrive(value)[0]
            and '/' not in value and '\\' not in value and not value.startswith('.')
            and os.path.splitext(value)[1].casefold() in AUDIO_EXTENSIONS)


def unique_files(values):
    found, result = set(), []
    for name in values:
        if audio_name(name) and name.casefold() not in found:
            found.add(name.casefold())
            result.append(name)
    return result


def folder_files(path):
    if not path:
        return []
    try:
        with os.scandir(path) as entries:
            return unique_files(sorted((item.name for item in entries if item.is_file()), key=str.casefold))
    except OSError as exc:
        raise ValueError('No se pudo leer la carpeta seleccionada.') from exc


def random_folder_files(path):
    """Return distinct relative audio paths in this folder and its subfolders."""
    if not path:
        return []
    result = []
    pending = [(path,'')]
    while pending:
        current, prefix = pending.pop()
        try:
            with os.scandir(current) as entries:
                for item in entries:
                    try:
                        # Do not leave the selected tree via a link or a Windows
                        # junction; a junction can also loop back to its parent.
                        if item.is_symlink():
                            continue
                        relative = os.path.join(prefix,item.name)
                        if item.is_dir(follow_symlinks=False):
                            if os.name=='nt' and (item.stat(follow_symlinks=False).st_file_attributes
                                                  & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                                continue
                            pending.append((item.path,relative))
                        elif audio_name(item.name) and item.is_file(follow_symlinks=False):
                            result.append(relative)
                    except OSError:
                        continue  # one vanishing entry must not hide the others
        except OSError as exc:
            if not prefix:
                raise ValueError('No se pudo leer la carpeta seleccionada.') from exc
    return sorted(result,key=lambda name:(os.path.normcase(name),name))


def inventory(master_order, available):
    """Return every saved position, including missing files, then new files.

    Missing paths stay in the editor so they never silently shift Thursday's
    programme to Wednesday. An inventory scan cannot rewrite authored order.
    """
    current = {name.casefold(): name for name in unique_files(available)}
    ordered = []
    for saved in unique_files(master_order):
        resolved = current.pop(saved.casefold(), None)
        ordered.append((resolved or saved, 'ordered' if resolved is not None else 'missing'))
    ordered.extend((name,'new') for name in sorted(current.values(), key=str.casefold))
    return ordered


AUDIO = 'Reproducir Archivo de Audio...'
RSS = 'Reproducir podcast (RSS)'
SOURCES = ('files','folder','podcasts')


def settings(value):
    if not isinstance(value, dict):
        value = {}
    shows = value.get('programmes', [])
    return dict(programmes=[row for row in shows if isinstance(row,dict)] if isinstance(shows,list) else [],
                exclusions=value.get('exclusions') if isinstance(value.get('exclusions'),dict) else {})


def enabled(show):
    """Existing programs have always aired unless excluded; preserve that default."""
    return show.get('enabled', True) is not False


def source_choices(show):
    return [source for source, field in zip(SOURCES, ('files','folder','podcast')) if show.get(field)]


def programme_source(show):
    valid = source_choices(show)
    saved = show.get('source')
    if saved in valid:
        return saved
    return valid[0] if len(valid)==1 else None


def positions(show):
    """Wall-clock order of the show's weekly passes, independent of actual plays."""
    found = set()
    for group in show.get('schedule_groups', []):
        try:
            rows = make_times([d-1 for d in group['weekdays']], group['hours'], group['minutes'], group['seconds'])
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
        found.update((day,time.fromisoformat(row['time'])) for row in rows for day in row['days'])
    return tuple(sorted(found))


def due(config, stamps, now):
    from programme_exclusions import excluded
    if not config.get('programmes') or excluded(now,config['exclusions']):
        return []
    occurrences = []
    for show in config['programmes']:
        if not enabled(show) or not (isinstance(show.get('id'),str) and show.get('id') and show.get('name') and programme_source(show)):
            continue
        slots = {key:i for i,key in enumerate(positions(show))}
        for at in stamps:
            slot = slots.get((at.weekday(),at.time().replace(microsecond=0)))
            if slot is not None and not excluded(at,config['exclusions']):
                occurrences.append((at,show,slot))
    return sorted(occurrences, key=lambda row:row[0])


def upcoming_downloads(config, now, end):
    """Feeds opted in for download with an eligible show coming up."""
    from programme_exclusions import excluded
    names = set()
    for show in config['programmes']:
        if (not enabled(show) or show.get('podcast_download') is not True or programme_source(show) != 'podcasts'
                or not isinstance(show.get('id'),str) or not show.get('id') or not show.get('name')):
            continue
        item,_ = media(show,0)
        if item is None or item[0] != RSS or item[1] in names:
            continue
        authored = positions(show)
        day = now.date()
        while day <= end.date():
            for weekday, at in authored:
                if day.weekday() != weekday:
                    continue
                stamp = datetime.combine(day,at,tzinfo=now.tzinfo)
                if now < stamp <= end and not excluded(stamp,config['exclusions']):
                    names.add(item[1])
                    yield dict(name=show['name'],action=RSS,param=item[1],podcast_download=True)
                    break
            if item[1] in names or day == end.date():
                break
            day += timedelta(days=1)


def next_folder_selection(show, consumed=None):
    """Pending single-use file, never a change to the weekly order."""
    selection = show.get('next_folder_file')
    if (programme_source(show) != 'folder' or show.get('folder_mode') != 'ordered'
            or not isinstance(selection, dict) or selection.get('folder') != show.get('folder')
            or not isinstance(selection.get('token'), str) or not selection['token']
            or selection['token'] == consumed or not audio_name(selection.get('file'))):
        return None
    return selection


def selected_folder_audio(show, name):
    folder = show.get('folder')
    if not isinstance(folder, str) or not os.path.isabs(folder) or not audio_name(name):
        return None
    path = os.path.join(folder, name)
    return (AUDIO, path) if os.path.isfile(path) else None


def same_programme_for_pending(first, second):
    """Choosing a one-time next file must not cancel a pending/sounding pass."""
    def authored(row):
        return {key: value for key, value in row.items() if key not in ('next_folder_file','enabled')}
    return authored(first) == authored(second)


def media(show, slot, *, choose=None):
    """Select exactly one source item. Never shift a later ordered file forward."""
    from urllib.parse import urlsplit
    from random import choice
    source = programme_source(show)
    if source == 'folder':
        if show.get('folder_mode') == 'ordered':
            order = unique_files(show.get('folder_order',[]))
            if not 0 <= slot < len(order):
                return None, 'no hay archivo colocado para este horario'
            path = os.path.join(show['folder'],order[slot])
        else:
            try:
                choices = random_folder_files(show['folder'])
            except ValueError as exc:
                return None, str(exc)
            if not choices:
                return None, 'carpeta sin archivos de audio'
            path = os.path.join(show['folder'],(choose or choice)(choices))
    elif source == 'files':
        files = show['files']
        if not files or (len(files)>1 and not 0 <= slot < len(files)):
            return None,'no hay archivo colocado para este horario'
        path = files[slot if len(files)>1 else 0]
    elif source == 'podcasts':
        feed = show['podcast']
        try:
            url = urlsplit(feed)
        except (ValueError, TypeError):
            return None,'dirección RSS no válida'
        if url.scheme not in ('https','http') or not url.hostname:
            return None,'dirección RSS no válida'
        return (RSS,feed), None
    else:
        return None,'elige la fuente activa del programa'
    if not isinstance(path,str) or not os.path.isabs(path) or not os.path.isfile(path):
        return None,'archivo de este pase no disponible'
    if not audio_name(os.path.basename(path)):
        return None,'el archivo de este pase no es de audio'
    return (AUDIO,path), None

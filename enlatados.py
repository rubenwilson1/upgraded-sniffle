"""Datos y orden explícito del Gestor de programas enlatados."""
from datetime import date, datetime, time, timedelta
import ntpath
import os
import re
import stat

from promos import AUDIO_EXTENSIONS, validity_date


def clock_values(text, maximum):
    values = [value.strip() for value in text.split(',')]
    if any(not re.fullmatch(r'[0-9]{1,2}', value) or int(value)>maximum for value in values):
        raise ValueError(f'Escribe valores de 0 a {maximum} separados por comas.')
    return sorted({int(value) for value in values})


def clock_times(hours, minutes, seconds):
    return tuple(time(h,m,s) for h in clock_values(hours,23)
                 for m in clock_values(minutes,59) for s in clock_values(seconds,59))


def make_times(days, hours, minutes, seconds):
    weekdays = sorted({d for d in days if type(d) is int and 0 <= d <= 6})
    if not weekdays:
        raise ValueError('Marca al menos un día de la semana.')
    return [dict(days=weekdays,time=clock.isoformat()) for clock in clock_times(hours,minutes,seconds)]


def audio_name(value):
    return (isinstance(value, str) and bool(value) and not ntpath.splitdrive(value)[0]
            and '/' not in value and '\\' not in value and not value.startswith('.')
            and os.path.splitext(value)[1].casefold() in AUDIO_EXTENSIONS)


def folder_audio_parts(value):
    """A relative ID below the chosen folder, with either saved separator."""
    if not isinstance(value,str) or '\x00' in value or ':' in value:
        return ()
    parts = tuple(value.replace('\\','/').split('/'))
    if any(not part or part in ('.','..') or part.rstrip(' .') != part for part in parts):
        return ()
    return parts if audio_name(parts[-1]) else ()


def folder_audio_key(value):
    return '/'.join(folder_audio_parts(value)).casefold()


def linked_entry(info):
    # Windows name-surrogate tags redirect the path (for example junctions).
    # Filesystem-managed cloud placeholders do not redirect the name.
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info,'st_reparse_tag',0) & 0x20000000)


def unique_files(values):
    found, result = set(), []
    for name in values:
        key = folder_audio_key(name)
        if key and key not in found:
            found.add(key)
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
    current = {folder_audio_key(name): name for name in unique_files(available)}
    ordered = []
    for saved in unique_files(master_order):
        resolved = current.pop(folder_audio_key(saved), None)
        ordered.append((resolved or saved, 'ordered' if resolved is not None else 'missing'))
    ordered.extend((name,'new') for name in sorted(current.values(), key=str.casefold))
    return ordered


def live_inventory(master_order, available):
    """Only files that can be found now, retaining the relative saved order."""
    return [(name,state) for name,state in inventory(master_order,available) if state != 'missing']


def apply_live_order(master_order, display_order):
    """Apply a visible reorder without shifting slots hidden by a missing file."""
    visible = unique_files(display_order)
    valid = {folder_audio_key(name) for name in visible}
    sequence = iter(visible)
    result = [next(sequence) if folder_audio_key(name) in valid else name for name in unique_files(master_order)]
    result.extend(sequence)
    return result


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


def dated_positions(show):
    for row in show.get('dated_schedule_groups', ()):
        try:
            day = validity_date(row['date'])
            if day is not None:
                yield (day, clock_times(row['hours'],row['minutes'],row['seconds']), row)
        except (TypeError, ValueError, KeyError, AttributeError):
            continue


def dated_match(rule_day, civil_day):
    return rule_day == civil_day if isinstance(rule_day,date) else rule_day == (civil_day.month,civil_day.day)



def same_folder(first, second):
    """Trailing separators and . spellings do not change the selected root."""
    return (isinstance(first, str) and isinstance(second, str) and bool(first and second)
            and os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second)))


def programme_excluded(show, when):
    for raw in show.get('excluded_dates', ()):
        try:
            day = validity_date(raw)
        except (ValueError, TypeError):
            continue
        if day is not None and dated_match(day, when.date()):
            return True
    return False


def _occurrence_position(show, at, explicit, slots):
    clock = at.time().replace(microsecond=0)
    matched = [(isinstance(day,date), row) for day,times,row in explicit
               if dated_match(day, at.date()) and clock in times]
    if matched:
        most_specific = max(fixed for fixed,_ in matched)
        selected = [row for fixed,row in matched if fixed == most_specific]
        return selected[0] if len(selected) == 1 else {'conflict': True}
    return slots.get((at.weekday(), clock))


def selected_pass(config, show, at):
    from programme_exclusions import excluded
    if not enabled(show) or programme_excluded(show, at) or excluded(at, config['exclusions']):
        return None
    return _occurrence_position(show, at, tuple(dated_positions(show)),
                                {key:i for i,key in enumerate(positions(show))})


def elapsed_passes(config, show, now):
    """Dated passes only: a changing weekly slot is not a historic file binding."""
    from programme_exclusions import excluded
    if not enabled(show):
        return []
    explicit = tuple(dated_positions(show))
    stamps = set()
    for day, clocks, _ in explicit:
        for clock in clocks:
            if isinstance(day, date):
                at = datetime.combine(day, clock, tzinfo=now.tzinfo)
                if at < now:
                    stamps.add(at)
                continue
            # An annually repeated February 29 has gaps of up to eight years.
            for year in range(now.year, max(0, now.year-9), -1):
                try:
                    at = datetime.combine(date(year,*day), clock, tzinfo=now.tzinfo)
                except ValueError:
                    continue
                if at < now:
                    stamps.add(at)
                    break
    return [(at, _occurrence_position(show, at, explicit, {})) for at in sorted(stamps, reverse=True)
            if not programme_excluded(show, at) and not excluded(at,config['exclusions'])]


def exact_audio_pass(show, position, *, folder_monitor=None):
    """A replay may never replace a past pass with a new random/RSS choice."""
    source = programme_source(show)
    if (position is None or source == 'podcasts'
            or (source == 'folder' and show.get('folder_mode') != 'ordered'
                and not (isinstance(position,dict) and position.get('folder_file')))):
        return None, 'este pase no tiene un archivo concreto asignado'
    return media(show, position, folder_monitor=folder_monitor)

def due(config, stamps, now):
    from programme_exclusions import excluded
    if not config.get('programmes') or excluded(now,config['exclusions']):
        return []
    occurrences = []
    for show in config['programmes']:
        if not enabled(show) or not (isinstance(show.get('id'),str) and show.get('id') and show.get('name') and programme_source(show)):
            continue
        slots = {key:i for i,key in enumerate(positions(show))}
        explicit = tuple(dated_positions(show))
        for at in set(stamps):
            if excluded(at,config['exclusions']) or programme_excluded(show,at) or programme_excluded(show,now):
                continue
            position = _occurrence_position(show, at, explicit, slots)
            if position is not None:
                occurrences.append((at,show,position))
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
        explicit = tuple(dated_positions(show))
        day = now.date()
        while day <= end.date():
            clocks = {at for weekday,at in authored if day.weekday()==weekday}
            clocks.update(at for when,values,_ in explicit if dated_match(when,day) for at in values)
            for at in sorted(clocks):
                stamp = datetime.combine(day,at,tzinfo=now.tzinfo)
                if now < stamp <= end and not excluded(stamp,config['exclusions']) and not programme_excluded(show, stamp):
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
            or selection['token'] == consumed or not folder_audio_parts(selection.get('file'))):
        return None
    return selection


def selected_folder_audio(show, name):
    folder = show.get('folder')
    parts = folder_audio_parts(name)
    if not isinstance(folder,str) or not os.path.isabs(folder) or not parts:
        return None
    if len(parts)==1:
        # Preserve the legacy treatment of files directly in the root.
        path = os.path.join(folder,parts[0])
        return (AUDIO,path) if os.path.isfile(path) else None
    path = folder
    try:
        for index,part in enumerate(parts):
            path = os.path.join(path,part)
            info = os.lstat(path)
            expected = stat.S_ISREG if index==len(parts)-1 else stat.S_ISDIR
            if linked_entry(info) or not expected(info.st_mode):
                return None
    except OSError:
        return None
    return AUDIO,path


def same_programme_for_pending(first, second):
    """Choosing a one-time next file must not cancel a pending/sounding pass."""
    def authored(row):
        return {key: value for key, value in row.items() if key not in ('next_folder_file','enabled','excluded_dates')}
    return authored(first) == authored(second)


def media(show, slot, *, choose=None, folder_monitor=None):
    """Select one file in the live order; a dated choice stays bound to its file."""
    from urllib.parse import urlsplit
    from random import choice
    source = programme_source(show)
    scheduled_date = slot if isinstance(slot,dict) else None
    if scheduled_date is not None:
        if scheduled_date.get('conflict'):
            return None,'hay más de un archivo asignado a la misma fecha y hora'
        if ((scheduled_date.get('folder_file') and source != 'folder')
                or (scheduled_date.get('fixed_file') and source != 'files')):
            return None,'la fuente guardada para la fecha ya no está configurada'
    if source == 'folder':
        if scheduled_date is not None and (scheduled_date.get('folder_file') or show.get('folder_mode') == 'ordered'):
            selected = scheduled_date.get('folder_file')
            if folder_monitor and selected:
                selected = folder_monitor.resolve(show['folder'],selected) or selected
            match = (same_folder(scheduled_date.get('folder'), show['folder']) and selected_folder_audio(show,selected))
            return (match,None) if match else (None,'no está disponible el archivo asignado a la fecha')
        if show.get('folder_mode') == 'ordered':
            order = (folder_monitor.ordered(show['folder'],show.get('folder_order',[])) if folder_monitor
                     else unique_files(show.get('folder_order',[])))
            if not 0 <= slot < len(order):
                return None, 'no hay archivo colocado para este horario'
            match = selected_folder_audio(show,order[slot])
            return (match,None) if match else (None,'archivo de este pase no disponible')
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
        if scheduled_date is not None and (len(files)>1 or scheduled_date.get('fixed_file')):
            path = scheduled_date.get('fixed_file')
            if path not in files:
                return None,'falta el archivo concreto asignado a esta fecha'
        else:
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

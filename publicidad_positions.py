"""Unpublished pilot: stable advertising positions and a single render/air plan.

No legacy profile is migrated automatically. A reference pass is necessary
because an old numeric anchor referred to that pass's filtered list.
"""
from copy import deepcopy
import os

import publicidad


def snapshot_legacy(config, reference, *, list_tracks=None):
    block = config.get('block', {})
    spots = config.get('spots', [])
    marked = [dict(spot, _prototype_slot=i) for i,spot in enumerate(spots)]
    active = publicidad.expand_spots(marked,reference,list_tracks=list_tracks,scheduled_at=reference)
    positions = {row['_prototype_slot']:i for i,row in enumerate(active,1)}
    second = publicidad.legacy_jingle(block,'opening2')
    actions = block.get('actions', ())
    jingles = block.get('jingles', ())
    claimed, assigned_jingles = set(), set()
    def named_steps(anchor, target=None, *, by_target=False, legacy_second=False):
        result = []
        for i,row in enumerate(jingles):
            if (row.get('anchor') == anchor and (not by_target or row.get('target') == target)
                    and (not legacy_second or row.get('includes_legacy_second'))
                    and (row.get('file') or row.get('folders'))):
                assigned_jingles.add(i)
                result.append(('jingle',deepcopy(row)))
        return result
    def around_tone(tone):
        target=tone.get('value')
        return [*named_steps('before-tone',target,by_target=True),('tono',deepcopy(tone)),
                *named_steps('after-tone',target,by_target=True)]
    def position_steps(position, marker, *, legacy_second=False):
        if position is None:
            return [marker]
        claimed.add(position)
        tail = [step for action in actions if action.get('after') == position for step in around_tone(action)]
        return [*named_steps('before-position',position,by_target=True), marker,
                *named_steps('after-position',position,by_target=True,legacy_second=legacy_second), *tail]
    head = named_steps('opening')
    opener = publicidad.legacy_jingle(block,'opening')
    if opener:
        head.append(('apertura',opener))
    if second:
        head.extend(position_steps(1,('apertura',second),legacy_second=True))
    groups = []
    for row in sorted(marked,key=lambda row:int(row.get('priority',0))):
        index = row.pop('_prototype_slot')
        old_position = positions.get(index)
        if old_position is not None and second:
            old_position += 1
        groups.append(dict(slot_id=f'legacy-row:{index}',spot=deepcopy(row),steps=position_steps(old_position,('cuña',None))))
    closing = [step for row in actions if row.get('after')=='closing' for step in around_tone(row)]
    tail = named_steps('after-last-spot')
    unassigned = ([('tono',deepcopy(row)) for row in actions
                   if isinstance(row.get('after'),int) and row['after'] not in claimed]
                  + [('jingle',deepcopy(row)) for i,row in enumerate(jingles) if i not in assigned_jingles])
    return dict(reference=reference.isoformat(),head=head,groups=groups,tail=tail,
                body_steps=[dict(kind=kind,data=data,slot_id=group['slot_id'] if kind=='cuña' else None)
                            for group in groups for kind,data in group.pop('steps')],
                closing=closing,close_at=publicidad.block_closing_time(block),unassigned=unassigned,
                exclusions=deepcopy(block.get('exclusions',{})))


def position_plan(layout, now, *, scheduled_at=None, list_tracks=None, sample=None,
                  rotation=None, file_exists=os.path.isfile):
    """Assemble the only position list. Output is usable by preview and runtime."""
    blocked = publicidad.excluded(now,layout['exclusions'])
    resolved = []
    for group in layout['groups']:
        # Resolve independently in authored order. Avoid sorting or compacting
        # real positions when a spot is expired or missing.
        candidates = (publicidad.expand_spots([dict(group['spot'], id=group['spot'].get('id') or group['slot_id'])],
                      now,list_tracks=list_tracks,sample=sample,rotation=rotation,
                      scheduled_at=now if scheduled_at is None else scheduled_at) if not blocked else [])
        playable = candidates[0] if candidates and file_exists(candidates[0]['path']) else None
        resolved.append((group,playable))
    active = any(clip for _,clip in resolved)
    plan = []
    def emit(section, steps, allow, spot=None):
        for kind,data in steps:
            enabled = active and (kind != 'cuña' or bool(allow))
            value = (spot or {}) if kind=='cuña' else data
            reason = '' if enabled else ('Cuña no disponible para este pase' if active else 'El bloque no tiene cuñas aptas')
            plan.append(dict(position=len(plan)+1, section=section, kind=kind, data=value,
                             eligible=enabled, reason=reason))
    emit('Apertura',layout['head'],active)
    by_slot = {group['slot_id']:(group,clip) for group,clip in resolved}
    for step in layout['body_steps']:
        if step['kind'] == 'cuña':
            group,clip = by_slot[step['slot_id']]
            emit('Bloque',[('cuña',None)],clip,clip or group['spot'])
        else:
            emit('Bloque',[(step['kind'],step['data'])],active)
    emit('Después de las cuñas',layout['tail'],active)
    emit('Cierre',layout['closing'],active)
    return plan


def audio_positions(plan):
    """Same list as preview but without ineligible rows; nothing is played here."""
    return tuple((row['position'],row['section'],row['kind'],row['data']) for row in plan if row['eligible'])


def compare_preview(layout, now, **options):
    options['rotation'] = deepcopy(options.get('rotation'))
    return [dict(position=row['position'], section=row['section'], kind=row['kind'],
                 name=row['data'].get('name') or row['data'].get('value') or row['data'].get('path'),
                 eligible=row['eligible'], reason=row['reason'])
            for row in position_plan(layout, now, **options)]


def materialize(layout, plan, *, jingle_path, tone_path):
    """Adapt the same ordered rows to the existing runtime, without starting it."""
    if not any(row['eligible'] and row['kind']=='cuña' for row in plan):
        return None
    sequence, closing = [], []
    for _,section,kind,value in audio_positions(plan):
        path = (value['path'] if kind=='cuña' else tone_path(value) if kind=='tono' else jingle_path(value))
        if path:
            if section=='Cierre':
                closing.append(path)
            else:
                sequence.append((kind,path))
    return dict(sequence=sequence, closing=closing, close_at=layout['close_at'], exclusions=layout['exclusions'])

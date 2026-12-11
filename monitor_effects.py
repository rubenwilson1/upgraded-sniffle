"""Per-monitor signal routing. Effects returns are never programme sources."""

MONITORS = ('monitor', 'monitor2')
EFFECT_RETURN_PREFIX = 'monitor_fx:'
MONITOR_RETURNS = ('delay', 'reverb', 'chorus', 'flanger')


def effect_return_id(source, effect):
    return f'{EFFECT_RETURN_PREFIX}{source}:{effect}'


def routes_for_output(config, destination):
    routes = config.output_routes[destination]
    if destination not in MONITORS:
        return routes
    selected = getattr(config, 'monitor_effect_only', {}).get(destination, {})
    if not any(selected.values()):
        return routes
    effects = config.output_effects[destination]
    result = dict(routes)
    for source, enabled in selected.items():
        if not enabled or source not in routes:
            continue
        result[source] = False
        for effect in MONITOR_RETURNS:
            result[effect_return_id(source, effect)] = bool(effects.get(effect, False))
    return result


def needs_effect_return(config, source, effect):
    selected = getattr(config, 'monitor_effect_only', {})
    return any(selected.get(destination, {}).get(source, False)
               and config.output_effects[destination].get(effect, False)
               and config.output_device(destination) != -2 for destination in MONITORS)


def input_mode_flags(settings):
    """Allow only actual JSON booleans, or legacy text true, not arbitrary truthiness."""
    return settings is True or isinstance(settings, str) and settings.strip().lower() in ('true', '1', 'yes')

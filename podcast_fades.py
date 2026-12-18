"""Match podcast fade rules to the feed the user configured, never to its media URL."""
from math import isfinite
from urllib.parse import urlsplit

CURVES = ('linear', 'power', 'log', 'smooth', 'fast')


def feed_key(value):
    if not isinstance(value, str):
        return None
    try:
        original = value.strip()
        if not original or any(ch.isspace() or ord(ch) < 32 for ch in original):
            return None
        parts = urlsplit(original)
        if parts.scheme not in ('http', 'https') or not parts.hostname or not parts.netloc:
            return None
        port = parts.port or (443 if parts.scheme == 'https' else 80)
        # Preserve the authored path, credentials and query. No redirects or
        # substring matching, and this key must never be written to the log.
        auth = parts.netloc.rsplit('@',1)[0] if '@' in parts.netloc else ''
        return (parts.scheme, parts.hostname.casefold(), port, parts.path or '/', parts.query, auth)
    except (ValueError, TypeError):
        return None


def _valid_seconds(value):
    return type(value) in (int, float) and isfinite(value) and 0 <= value <= 30


def checked_rules(values):
    if not isinstance(values, list):
        return []
    return [dict(rule) for rule in values if isinstance(rule, dict) and feed_key(rule.get('url')) is not None
            and isinstance(rule.get('name'),str) and rule['name'].strip()
            and _valid_seconds(rule.get('in')) and _valid_seconds(rule.get('out'))
            and rule.get('curve', 'linear') in CURVES]


def effective(feed_url, rules, global_fades):
    key = feed_key(feed_url)
    for rule in rules:
        if key is not None and feed_key(rule.get('url')) == key:
            return ({**global_fades, **{k:rule[k] for k in ('enabled','in','out','curve') if k in rule},
                     'overlap': 0}, 'del feed')
    return ({**global_fades, 'overlap': 0}, 'global')

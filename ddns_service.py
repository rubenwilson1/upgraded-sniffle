"""Background DDNS checks. The HTTP and clock functions can be replaced offline."""
import ipaddress
import queue
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from ddns_plan import build_request, classify_result, parse_interval_minutes
from ddns_profile import reveal_secret

IP_LOOKUP = 'https://api.ipify.org/'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, authorization=''):
    # Never forward credentials to redirects or configured HTTP proxies.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    headers = {'User-Agent': 'ServiciosRadioBroadcaster/DDNS-1', 'Accept': 'text/plain'}
    if authorization:
        headers['Authorization'] = authorization
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=6) as reply:
            raw = reply.read(4097)
            if len(raw) > 4096:
                return reply.status, ''
            return reply.status, raw.decode('utf-8', 'replace').strip()
    except urllib.error.HTTPError as error:
        with error:
            if error.code >= 400:
                raw = error.read(4097)
                if len(raw) <= 4096:
                    return error.code, raw.decode('utf-8', 'replace').strip()
            return error.code, ''


def lookup_ip(get):
    status, body = get(IP_LOOKUP)
    address = ipaddress.IPv4Address(body)
    if status != 200 or not address.is_global or address.is_multicast:
        raise ValueError('IPv4 pública no disponible')
    return str(address)


class DdnsService:
    def __init__(self, *, get=fetch, unlock=reveal_secret, clock=time.monotonic, executor=None):
        self._get, self._unlock, self._clock = get, unlock, clock
        self._executor = executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix='DDNS')
        self._rows, self._due, self._status, self._ack = {}, {}, {}, {}
        self._lock = threading.Lock()
        self._results = queue.SimpleQueue()
        self._busy = False
        self._ip = None
        self._ip_until = 0
        self._closed = False

    def configure(self, rows):
        active = {}
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict) or row.get('enabled') is not True or not row.get('secret_dpapi'):
                continue
            try:
                parse_interval_minutes(row.get('minutes'))
                if isinstance(row['id'], str) and row['id']:
                    active[row['id']] = dict(row)
            except (ValueError, KeyError):
                continue
        with self._lock:
            for key in self._rows.keys() | active.keys():
                if key in active and self._rows.get(key) == active[key]:
                    active[key] = self._rows[key]
                elif self._rows.get(key) != active.get(key):
                    self._due.pop(key, None)
                    self._status.pop(key, None)
                    self._ack.pop(key, None)
            self._rows = active

    def statuses(self):
        return dict(self._status)

    def tick(self):
        while True:
            try:
                results = self._results.get_nowait()
            except queue.Empty:
                break
            self._busy = False
            for key, row, state, text, ip, delay in results:
                if self._rows.get(key) is not row:
                    continue
                if state in ('updated', 'unchanged', 'accepted'):
                    self._ack[key] = ip
                self._status[key] = text
                interval = parse_interval_minutes(row['minutes']) * 60
                self._due[key] = self._clock() + max(interval, delay)
        if self._busy or self._closed:
            return
        now = self._clock()
        pending = [(key, row, self._ack.get(key)) for key, row in self._rows.items()
                   if self._due.get(key, 0) <= now]
        if pending:
            self._busy = True
            self._executor.submit(self._check, pending)

    def _current(self, key, row):
        with self._lock:
            return not self._closed and self._rows.get(key) is row

    def _check(self, pending):
        results = []
        try:
            if self._clock() >= self._ip_until or not self._ip:
                self._ip = lookup_ip(self._get)
                self._ip_until = self._clock() + 60
            ip = self._ip
        except Exception:
            self._results.put([(key, row, 'error', 'No se pudo comprobar la IPv4 pública', None, 60)
                               for key, row, _ in pending])
            return
        for key, row, previous in pending:
            if not self._current(key, row):
                continue
            if ip == previous:
                # Preserve the last confirmed/accepted status when nothing is sent.
                continue_text = self._status.get(key, 'IPv4 sin cambios')
                results.append((key, row, 'unchanged', continue_text, ip, 0))
                continue
            try:
                req = build_request(row['kind'], ip, host=row.get('host', ''),
                                    username=row.get('username', ''), secret=self._unlock(row['secret_dpapi']))
            except Exception:
                results.append((key, row, 'error', 'Revisa la credencial y los datos del proveedor', None, float('inf')))
                continue
            if not self._current(key, row):
                continue
            try:
                code, body = self._get(req.url, req.authorization)
                state, text = classify_result(row['kind'], code, body)
                if state != 'error':
                    delay = 0
                elif code == 429 or code >= 500 or body.split(maxsplit=1)[:1] in (['911'], ['dnserr']):
                    delay = 1800
                else:
                    delay = float('inf')  # edit or toggle the provider to retry after correction
                    text += '. Revisa el proveedor antes de reactivarlo.'
            except Exception:
                state, text, delay = 'error', 'No se pudo conectar con el proveedor', 1800
            results.append((key, row, state, text, ip, delay))
        self._results.put(results)

    def close(self):
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=False, cancel_futures=True)

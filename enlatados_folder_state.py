"""A live folder projection, separate from the saved Enlatados order."""
from collections import Counter
import os
import stat
from threading import Lock, Thread
from time import monotonic

from enlatados import folder_audio_key, linked_entry, unique_files


SETTLE_SECONDS = 15.0
SCAN_SECONDS = 7.0


def snapshot(path, *, watch=None):
    entries = []
    pending = [(path,'')]
    while pending:
        current,prefix = pending.pop()
        with os.scandir(current) as listing:
            if watch is not None:
                watch.add(current)
            for item in listing:
                if '\\' in item.name:
                    continue
                relative = os.path.join(prefix,item.name)
                if item.is_dir(follow_symlinks=False):
                    if not linked_entry(item.stat(follow_symlinks=False)):
                        pending.append((item.path,relative))
                    continue
                key = folder_audio_key(relative)
                if not key:
                    continue
                # os.stat retrieves NTFS identity, which DirEntry may omit.
                info = os.stat(item.path,follow_symlinks=not prefix)
                if not stat.S_ISREG(info.st_mode) or (prefix and linked_entry(info)):
                    continue
                identity = (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns) if info.st_ino else None
                entries.append((key,relative,identity))
    entries.sort()
    return {key:(name,identity) for key,name,identity in reversed(entries)}


class StableFolder:
    def __init__(self):
        self.current = {}
        self.checked = None
        self.since = None
        self.absent = {}
        self.aliases = {}
        self.unavailable = True

    def observe(self, seen, stamp):
        if self.checked is not None and stamp < self.checked:
            return
        self.checked = stamp
        if seen is None:
            self.unavailable = True
            self.since = None
            self.absent.clear()
            return
        if self.unavailable:
            self.since = stamp
            self.absent.clear()
        self.unavailable = False
        previous = self.current
        old_counts = Counter(identity for _,identity in previous.values() if identity is not None)
        new_counts = Counter(identity for _,identity in seen.values() if identity is not None)
        arrivals = {identity:key for key,(_,identity) in seen.items()
                    if key not in previous and identity is not None and new_counts[identity]==1}
        for key,(_,identity) in previous.items():
            if key not in seen:
                self.absent.setdefault(key,stamp)
                if identity is not None and old_counts[identity]==1 and identity in arrivals:
                    target = arrivals[identity]
                    self.aliases[key] = target
                    for saved,alias in tuple(self.aliases.items()):
                        if alias==key:
                            self.aliases[saved] = target
                else:
                    # Start the grace window when the currently proven alias
                    # disappears, not when its old name was first renamed.
                    for saved,alias in self.aliases.items():
                        if alias==key:
                            self.absent[saved] = stamp
        for key in seen:
            self.absent.pop(key,None)
            self.aliases.pop(key,None)  # An exact returned name always wins.
        self.current = seen

    def resolve(self, saved_name):
        key = folder_audio_key(saved_name)
        if self.unavailable or not key:
            return None
        if key in self.current:
            return self.current[key][0]
        alias = self.aliases.get(key)
        if alias is not None and alias in self.current:
            return self.current[alias][0]
        return None

    def ordered(self, saved):
        """Effective weekly file slots. Pending absences keep their slots briefly."""
        if self.unavailable or self.checked is None:
            return list(unique_files(saved))
        order = []
        seen = set()
        for name in unique_files(saved):
            current = self.resolve(name)
            if current is None:
                since = self.absent.get(folder_audio_key(name),self.since)
                if self.checked - since < SETTLE_SECONDS:
                    order.append(name)
                continue
            key = folder_audio_key(current)
            if key not in seen:
                order.append(current)
                seen.add(key)
        order.extend(name for key,(name,_) in sorted(self.current.items(),key=lambda item:('/' in item[0],item[0])) if key not in seen)
        return order

    def visible(self, saved):
        """A row is displayed only while its file actually exists."""
        if self.unavailable:
            return []
        authored = {folder_audio_key(name) for name in unique_files(saved)}
        authored.update(folder_audio_key(self.resolve(name)) for name in unique_files(saved) if self.resolve(name))
        return [(name,'ordered' if folder_audio_key(name) in authored else 'new')
                for name in self.ordered(saved) if folder_audio_key(name) in self.current]


class FolderMonitor:
    def __init__(self):
        self._lock = Lock()
        self._states = {}
        self._next = 0.
        self._working = False

    @staticmethod
    def key(folder):
        return os.path.normcase(os.path.abspath(folder))

    def observe(self, folder, entries, stamp):
        if folder:
            with self._lock:
                self._states.setdefault(self.key(folder),StableFolder()).observe(entries,stamp)

    def poll(self, folders):
        paths = sorted({folder for folder in folders if folder and os.path.isabs(folder)})
        if not paths:
            return
        now = monotonic()
        with self._lock:
            if self._working or now < self._next:
                return
            self._working = True
            self._next = now+SCAN_SECONDS
        def scan():
            try:
                for folder in paths:
                    stamp = monotonic()
                    try:
                        entries = snapshot(folder)
                    except OSError:
                        entries = None
                    self.observe(folder,entries,stamp)
            finally:
                with self._lock:
                    self._working = False
        Thread(target=scan,name='enlatados-carpetas',daemon=True).start()

    def ordered(self, folder, saved):
        with self._lock:
            state = self._states.get(self.key(folder)) if folder else None
            return state.ordered(saved) if state is not None else unique_files(saved)

    def visible(self, folder, saved):
        with self._lock:
            state = self._states.get(self.key(folder)) if folder else None
            return state.visible(saved) if state is not None else []

    def resolve(self, folder, saved_name):
        with self._lock:
            state = self._states.get(self.key(folder)) if folder else None
            return state.resolve(saved_name) if state is not None else None

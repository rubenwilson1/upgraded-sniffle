"""Bounded, optional look-ahead for a single plain local scheduled audio file."""
import io
import os
import threading

MAX_PCM_BYTES = 8 * 1024 * 1024


def playback_cache_key(path):
    st = os.stat(path)
    return (os.path.normcase(os.path.abspath(path)), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)


def safe_local_audio(path, *, allow_mp3=False, formats=None):
    extensions = formats if formats is not None else ('.wav', '.mp3') if allow_mp3 else ('.wav',)
    return (isinstance(path, str) and os.path.isabs(path) and os.path.splitext(path)[1].lower() in extensions
            and not path.startswith(('//', chr(92)*2)) and '://' not in path)


class _SharedReader:
    def __init__(self, reader, raw):
        self._reader, self._raw = reader, raw

    def __getattr__(self, name):
        return getattr(self._reader, name)

    def close(self):
        try:
            self._reader.close()
        finally:
            self._raw.close()


def _open_reader(path):
    import soundfile as sf
    if os.name != 'nt':
        return sf.SoundFile(path)
    # Windows must allow a producer to replace a file while it is primed.
    import ctypes as c
    import msvcrt
    kernel = c.WinDLL('kernel32', use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = [c.c_wchar_p, c.c_uint32, c.c_uint32, c.c_void_p,
                          c.c_uint32, c.c_uint32, c.c_void_p]
    open_file.restype = c.c_void_p
    handle = open_file(path, 0x80000000, 7, None, 3, 0x08000000, None)
    if handle in (None, c.c_void_p(-1).value):
        raise c.WinError(c.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle.argtypes = [c.c_void_p]
        kernel.CloseHandle(handle)
        raise
    try:
        raw = os.fdopen(fd, 'rb')
    except OSError:
        os.close(fd)
        raise
    try:
        # Virtual I/O avoids sharing a CRT descriptor with a different Windows DLL.
        return _SharedReader(sf.SoundFile(raw), raw)
    except Exception:
        raw.close()
        raise


class PreparedStream:
    def __init__(self, media):
        self._media = media

    def acquire(self):
        media, self._media = self._media, None
        return media

    def __del__(self):
        if self._media is not None:
            try:
                self._media.close()
            except Exception:
                pass


class ScheduledAudioPrep:
    def __init__(self, *, detached_stream=False):
        self._detached_stream = bool(detached_stream)
        self._lock=threading.Lock()
        self._active=None
        self._next=None
        self._ready=None

    @staticmethod
    def _load(path, *, streaming=False, detached_stream=False):
        media = None
        try:
            import soundfile as sf
            key = playback_cache_key(path)
            if not streaming and key[3] > MAX_PCM_BYTES:
                return None
            if detached_stream:
                if key[3]>MAX_PCM_BYTES:
                    return None  # never hold the replaceable source file open until airtime
                with open(path,'rb') as source:
                    encoded = source.read(MAX_PCM_BYTES+1)
                if len(encoded)!=key[3] or playback_cache_key(path)!=key:
                    return None
                memory = io.BytesIO(encoded)
                try:
                    media = _SharedReader(sf.SoundFile(memory),memory)
                except (OSError,RuntimeError,ValueError):
                    memory.close()
                    return None
            else:
                media = _open_reader(path) if streaming else sf.SoundFile(path)
            count, channels, rate = media.frames, media.channels, media.samplerate
            if count <= 0 or channels not in (1, 2):
                return None
            if count * channels * 4 > MAX_PCM_BYTES:
                if not streaming or playback_cache_key(path) != key:
                    return None
                primed = PreparedStream(media)
                media = None  # ownership follows the single prepared entry
                return path, key, primed
            data = media.read(count, dtype='float32', always_2d=True)
            if len(data) == count and playback_cache_key(path) == key:
                return path, key, (data, rate)
        except (OSError, RuntimeError, ValueError):
            pass
        finally:
            if media is not None:
                try:
                    media.close()
                except (OSError, RuntimeError):
                    pass
        return None

    def offer(self, path, *, allow_mp3=False, streaming=False, formats=None):
        if not safe_local_audio(path, allow_mp3=allow_mp3, formats=formats):
            return False
        return self._offer((path, streaming, None, self._detached_stream))

    def offer_detached(self, path, *, formats):
        """Look ahead with a bounded compressed copy, without holding the source."""
        if not safe_local_audio(path, formats=formats):
            return False
        return self._offer((path, True, None, True))

    def offer_unique_folder(self, folder, extensions):
        """Prewarm only a singleton, without drawing or recording any choice."""
        if (not self._detached_stream or not isinstance(folder, str) or not os.path.isabs(folder)
                or folder.startswith(('//', chr(92)*2)) or '://' in folder):
            return False
        return self._offer((folder, True, tuple(extensions), True))

    def _offer(self, job):
        path, _, folder_extensions, detach = job
        with self._lock:
            if self._active is not None:
                self._next = None if job == self._active else job
                return False
            previous = self._ready if self._ready and (self._ready[0] == path or folder_extensions) else None
            if previous is not None and not detach:
                return False
            self._active=job
            if previous is None:
                self._ready=None

        def work():
            candidate=job
            retained=previous
            while candidate is not None:
                source, stream, extensions, detach = candidate
                if extensions is not None:
                    import media_probe_native
                    files = media_probe_native.audio_files_recursive(source, extensions) or ()
                    source = files[0] if len(files) == 1 and safe_local_audio(files[0], formats=extensions) else None
                unchanged = False
                if source is not None and retained is not None and retained[0] == source:
                    try:
                        # A bulletin can be replaced after FTP while keeping its
                        # file name. Recheck on the worker, not the clock tick.
                        unchanged = playback_cache_key(source) == retained[1]
                    except OSError:
                        pass
                if source is None:
                    prepared=None
                elif unchanged:
                    prepared=retained
                elif detach:
                    prepared=self._load(source,streaming=stream,detached_stream=True)
                else:
                    prepared=self._load(source, streaming=True) if stream else self._load(source)
                with self._lock:
                    next_path=self._next
                    self._next=None
                    if unchanged and self._ready is not retained:
                        prepared=None  # The player may have consumed it during the stat.
                    self._ready=prepared if next_path is None else None
                    self._active=next_path
                retained=None
                candidate=next_path

        threading.Thread(target=work,name='preparar-audio-local',daemon=True).start()
        return True

    def take(self,path):
        """Do not wait on preparation or any lock held by file I/O."""
        with self._lock:
            if self._ready is None or self._ready[0]!=path:
                return None
            _,key,payload=self._ready
            self._ready=None
        try:
            return payload if playback_cache_key(path)==key else None
        except OSError:
            return None

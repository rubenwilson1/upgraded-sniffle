"""Private, bounded PCM for direct files on the visible cart page."""
from os import path as fs
from threading import Lock, Thread

from scheduled_audio_prep import playback_cache_key

DIRECT_CART_TYPES={'.wav','.flac','.ogg','.mp3','.aiff','.aif','.opus'}
MAX_CLIP=4*1024*1024
MAX_PAGE=16*1024*1024


def is_direct_local(path):
    return (isinstance(path,str) and fs.isabs(path) and fs.splitext(path)[1].lower() in DIRECT_CART_TYPES
            and not path.startswith(('//','\\\\')) and '://' not in path)


class CartAudioPrep:
    def __init__(self):
        self._lock=Lock()
        self._wanted=()
        self._generation=0
        self._loading=False
        self._cache={}

    def replace_page(self,paths):
        keys=tuple(dict.fromkeys(p for p in paths if is_direct_local(p)))[:10]
        with self._lock:
            if keys==self._wanted:
                return
            self._wanted=keys
            self._generation+=1
            self._cache={}
            if self._loading or not keys:
                return
            self._loading=True
        Thread(target=self._fill,name='preparar-cartuchera-local',daemon=True).start()

    @staticmethod
    def _get_audio(path, limit):
        try:
            import soundfile as sf
            key=playback_cache_key(path)
            if key[3] > MAX_CLIP:
                return None
            with sf.SoundFile(path) as source:
                if not 0<source.frames*source.channels*4<=limit or source.channels not in (1,2):
                    return None
                data=source.read(source.frames,dtype='float32',always_2d=True)
                rate=source.samplerate
            if playback_cache_key(path)==key and 0<data.nbytes<=limit:
                data.setflags(write=False)
                return key,data,rate
        except (OSError,RuntimeError,ValueError):
            pass
        return None

    def _fill(self):
        while True:
            with self._lock:
                generation,paths=self._generation,self._wanted
            remaining=MAX_PAGE
            for path in paths:
                if remaining<=0:
                    break
                with self._lock:
                    if generation!=self._generation:
                        break
                ready=self._get_audio(path,min(MAX_CLIP,remaining))
                with self._lock:
                    if generation!=self._generation:
                        break
                    if ready:
                        self._cache[path]=ready
                        remaining-=ready[1].nbytes
            with self._lock:
                if generation==self._generation:
                    self._loading=False
                    return

    def get(self,path):
        with self._lock:
            ready=self._cache.get(path)
        if ready is None:
            return None
        key,data,rate=ready
        try:
            if playback_cache_key(path)==key:
                return data,rate
        except OSError:
            pass
        with self._lock:
            if self._cache.get(path) is ready:
                self._cache.pop(path,None)
        return None

"""Background controller for direct remote audio connections."""
import logging
import native_clock
import queue
import threading
from collections import deque
import numpy as np
from remote_transport import DirectAudioServer, DirectAudioReceiver, BridgeAudioReceiver, BridgeAudioSender, AutomaticAudioReceiver

from remote_pcm import PCM_FORMATS
from remote_mp3 import MP3_FORMATS, RemoteMP3Encoder, RemoteMP3Decoder
from audio_diagnostics import PcmArrivalWatch
from native_mixer import decode_remote_pcm16le, encode_remote_pcm16le, NativeAudioQueue, NativeRemoteResampler

RATE = 48000
FRAME = RATE // 50
LOG = logging.getLogger(__name__)

class StreamingResampler:
    """Preserve filter history and fractional sample timing across packets."""
    def __init__(self, source_rate, target_rate):
        self.source_rate = source_rate
        self.target_rate = target_rate
        self.converter = None
        self.native = None
        if source_rate != target_rate:
            import av
            self.native = NativeRemoteResampler.open(av, source_rate, target_rate)
            if self.native is None:
                self.av = av
                self.converter = av.AudioResampler(format="flt", layout="stereo", rate=target_rate)

    def convert(self, block):
        if self.native is not None:
            return self.native.convert(block)
        if self.converter is None:
            return block
        frame = self.av.AudioFrame.from_ndarray(
            np.ascontiguousarray(block, dtype=np.float32).reshape(1, -1), format="flt", layout="stereo")
        frame.sample_rate = self.source_rate
        frames = self.converter.resample(frame)
        if not frames:
            return np.empty((0, 2), dtype=np.float32)
        # A single output frame needs no concatenation. Keep the same
        # float32 samples and FFmpeg filter state.
        if len(frames) == 1:
            return frames[0].to_ndarray().reshape(-1, 2)
        return np.concatenate([f.to_ndarray().reshape(-1, 2) for f in frames], axis=0)

class RemoteFrameBuffer:
    """Single-threaded stereo FIFO with native storage when available."""
    def __init__(self):
        try:
            self.native = NativeAudioQueue()
        except (RuntimeError, AttributeError, MemoryError):
            self.native = None
        self.pending = deque()
        self.pending_frames = 0

    @property
    def frames(self):
        return self.native.frames if self.native is not None else self.pending_frames

    def append(self, block):
        if not len(block):
            return
        if self.native is not None:
            self.native.append(block)
        else:
            block = np.array(block, dtype=np.float32, order='C', copy=True)
            if block.ndim != 2 or block.shape[1] != 2:
                raise ValueError('Expected stereo audio')
            self.pending.append(block)
            self.pending_frames += len(block)

    def read_reusable(self, frames):
        """Worker-only read: consume synchronously before the next read."""
        if frames < 0 or frames > self.frames:
            raise ValueError("Incomplete remote audio frame")
        if self.native is not None:
            return self.native.read_reusable(frames)
        return self.read(frames)

    def read(self, frames):
        if frames < 0 or frames > self.frames:
            raise ValueError("Incomplete remote audio frame")
        if self.native is not None:
            return self.native.read(frames)
        block = np.empty((frames,2),dtype=np.float32)
        pos = 0
        while pos < frames:
            head = self.pending[0]
            count = min(len(head),frames-pos)
            block[pos:pos+count] = head[:count]
            if count == len(head):
                self.pending.popleft()
            else:
                self.pending[0] = head[count:]
            pos += count
        self.pending_frames -= frames
        return block


class RemoteAudioController:
    def __init__(self, bus):
        self.bus = bus
        self.server = None
        self.server_threads = []
        self.receivers = {}
        self.bridge_senders = {}
        self.lock = threading.RLock()

    def clock_candidates(self):
        return {i: item.name for i, item in enumerate(self.bus.remote_audio.receivers)
                if item.username and item.token and ((item.mode != "bridge" and item.address.strip()) or
                   (item.mode in ("bridge", "automatic") and item.bridge_host and item.bridge_room
                    and item.bridge_username and item.bridge_password))}

    def configure_clock_chain(self, settings):
        native_clock.configure_chain(settings if isinstance(settings, dict) else {}, self.clock_candidates())

    def ensure_server(self, host, port, context, token, bitrate=128000):
        """Start the configured listener once; new clients need no restart."""
        with self.lock:
            if self.server is not None and not self.server.stop_event.is_set():
                return
            self.start_server(host, port, context, token, bitrate)

    def start_server(self, host, port, context, token, bitrate=128000):
        with self.lock:
            self.stop_server()
            server = DirectAudioServer(host, port, context, token, bitrate)
            self.server = server
            while True:
                try:
                    self.bus.remote_send_queue.get_nowait()
                except queue.Empty:
                    break
            def listen():
                try:
                    server.serve()
                except Exception:
                    LOG.exception("Error del servidor de audio remoto")
                finally:
                    server.stop()
                    if self.server is server:
                        self.bus.remote_audio.server_enabled = False
            def encode():
                pending = RemoteFrameBuffer()
                rate = self.bus.sample_rate
                converter = StreamingResampler(rate, RATE)
                pcm_states = {}
                mp3_states = {}
                mp3_failed = set()
                try:
                    while not server.stop_event.is_set():
                        try:
                            block = self.bus.remote_send_queue.get(timeout=.2)
                        except queue.Empty:
                            continue
                        block = converter.convert(block)
                        pending.append(block)
                        while pending.frames >= FRAME:
                            frame = pending.read_reusable(FRAME)
                            active = server.active_bitrates()
                            for unused in set(pcm_states) - active:
                                del pcm_states[unused]
                            for unused in set(mp3_states) - active:
                                del mp3_states[unused]
                            mp3_failed.intersection_update(active)
                            for selected in active:
                                if selected in MP3_FORMATS:
                                    if selected in mp3_failed:
                                        continue
                                    try:
                                        if selected not in mp3_states:
                                            sample_rate, _, _ = MP3_FORMATS[selected]
                                            mp3_states[selected] = (StreamingResampler(RATE, sample_rate), RemoteFrameBuffer(), RemoteMP3Encoder(selected))
                                        resampler, buffered, encoder = mp3_states[selected]
                                        buffered.append(resampler.convert(frame))
                                        while buffered.frames >= encoder.frame_size:
                                            for packet in encoder.encode(buffered.read_reusable(encoder.frame_size)):
                                                server.publish(packet, selected)
                                    except (ValueError, RuntimeError, OSError, ImportError, LookupError):
                                        # An optional encoder cannot interrupt existing PCM clients.
                                        mp3_states.pop(selected, None)
                                        mp3_failed.add(selected)
                                        LOG.exception("No se pudo codificar este perfil remoto MP3")
                                        server.disconnect_failed_format(selected)
                                    continue
                                if selected in PCM_FORMATS:
                                    sample_rate, channels = PCM_FORMATS[selected]
                                    if selected not in pcm_states:
                                        pcm_states[selected] = (StreamingResampler(RATE, sample_rate), RemoteFrameBuffer(), 0)
                                    resampler, buffered, phase = pcm_states[selected]
                                    buffered.append(resampler.convert(frame))
                                    while True:
                                        frames, next_phase = divmod(sample_rate + phase, 200)
                                        if buffered.frames < frames:
                                            break
                                        pcm = buffered.read_reusable(frames)
                                        phase = next_phase
                                        server.publish(encode_remote_pcm16le(pcm, channels), selected)
                                    pcm_states[selected] = (resampler, buffered, phase)
                                    continue
                except Exception:
                    LOG.exception("Error de codificación remota")
                    server.stop()
                    if self.server is server:
                        self.bus.remote_audio.server_enabled = False
            self.bus.remote_audio.server_enabled = True
            self.server_threads = [threading.Thread(target=fn, daemon=True)
                                   for fn in (listen, encode)]
            for thread in self.server_threads:
                thread.start()

    def start_bridge_sender(self, bridge, on_trust=None):
        with self.lock:
            if self.server is None or self.server.stop_event.is_set():
                raise RuntimeError('Servidor de audio no iniciado')
            key = (bridge['host'], int(bridge['port']), bridge['room'])
            if key in self.bridge_senders:
                return
            sender = BridgeAudioSender(self.server, bridge, on_trust)
            thread = threading.Thread(target=sender.run, daemon=True)
            self.bridge_senders[key] = (sender, thread)
            thread.start()

    def stop_bridge_sender(self, key):
        with self.lock:
            item = self.bridge_senders.pop(key, None)
            if item:
                item[0].stop()

    def stop_server(self):
        with self.lock:
            self.bus.remote_audio.server_enabled = False
            for key in list(self.bridge_senders):
                self.stop_bridge_sender(key)
            if self.server:
                self.server.stop()
                for thread in self.server_threads:
                    if thread is not threading.current_thread():
                        thread.join(timeout=2)
            self.server = None
            self.server_threads = []

    def start_receiver(self, index, host, port, token, context=None, on_state=None, fingerprint=None, bridge=None, automatic=False, bitrate=128000, username=""):
        if not 0 <= index < 10:
            raise IndexError("Recepción fuera de rango")
        if bitrate not in PCM_FORMATS and bitrate not in MP3_FORMATS:
            raise ValueError("Selecciona un formato PCM o MP3 para esta recepción. Los ajustes Opus no se convierten automáticamente.")
        with self.lock:
            self.stop_receiver(index)
            use_mp3 = bitrate in MP3_FORMATS
            if use_mp3:
                source_rate, channels, _ = MP3_FORMATS[bitrate]
                decoder = RemoteMP3Decoder(bitrate)
            else:
                source_rate, channels = PCM_FORMATS[bitrate]
                decoder = None
            valid_packet_sizes = (source_rate // 200 * channels * 2, (source_rate + 199) // 200 * channels * 2)
            converter = StreamingResampler(source_rate, self.bus.sample_rate)
            diag = getattr(self.bus, "audio_diag", None)
            watch = PcmArrivalWatch(diag.add, index + 1, nominal_us=round(1e6 * (1152 if source_rate >= 32000 else 576) / source_rate) if use_mp3 else 5000, prefix="mp3" if use_mp3 else "pcm") if diag is not None else None
            def receive(packet):
                if receiver.stop_event.is_set():
                    return
                if not use_mp3 and len(packet) not in valid_packet_sizes:
                    if diag is not None:
                        diag.add("pcm_invalid_frame", index + 1, len(packet))
                    raise ValueError("Bloque PCM inválido para la frecuencia y canales solicitados")
                if watch is not None:
                    watch.observe()
                blocks = decoder.decode(packet) if use_mp3 else [decode_remote_pcm16le(packet, channels)]
                for block in blocks:
                    if not receiver.stop_event.is_set():
                        detector = getattr(self.bus, "remote_tone_callbacks", {}).get(index)
                        if detector is not None:
                            try:
                                detector(block, source_rate)
                            except Exception:
                                LOG.exception("Error en detector remoto %s", index + 1)
                        self.bus.submit_remote_audio(index, converter.convert(block), self.bus.sample_rate, detect=False)
            def state_changed(state):
                nonlocal converter, decoder
                if watch is not None:
                    watch.state(state)
                if state.startswith('conectada'):
                    converter = StreamingResampler(source_rate, self.bus.sample_rate)
                    if use_mp3:
                        decoder = RemoteMP3Decoder(bitrate)
                if on_state and not receiver.stop_event.is_set():
                    on_state(state)
            if bridge is not None and automatic and host:
                direct = DirectAudioReceiver(host, port, token, receive, context, state_changed, fingerprint=fingerprint, single_attempt=True, bitrate=bitrate, username=username, clock_index=index)
                fallback = BridgeAudioReceiver(bridge, token, fingerprint, receive, state_changed, bitrate=bitrate, username=username, clock_index=index)
                receiver = AutomaticAudioReceiver(direct, fallback)
            elif bridge is not None:
                receiver = BridgeAudioReceiver(bridge, token, fingerprint, receive, state_changed, bitrate=bitrate, username=username, clock_index=index)
            else:
                receiver = DirectAudioReceiver(host, port, token, receive, context, state_changed, fingerprint=fingerprint, bitrate=bitrate, username=username, clock_index=index)
            thread = threading.Thread(target=receiver.run, daemon=True)
            self.receivers[index] = (receiver, thread)
            self.bus.set_remote_receiver(index, True)
            thread.start()

    def stop_receiver(self, index):
        with self.lock:
            self.bus.set_remote_receiver(index, False)
            item = self.receivers.pop(index, None)
            if item:
                item[0].stop()

    def close(self):
        with self.lock:
            self.stop_server()
            for index in list(self.receivers):
                self.stop_receiver(index)

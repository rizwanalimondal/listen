"""Text-to-speech: split text into sentences, synthesize ahead in the background, play them back to back.

Natural voices come from Microsoft's online neural service (the one Edge's Read Aloud uses); if it can't be
reached, the built-in Windows voice takes over. Audio plays through Windows' MCI player, so pause/resume is
instant and nothing extra needs installing.
"""
import asyncio
import ctypes
import os
import re
import shutil
import tempfile
import threading
import time
import wave

from PySide6.QtCore import QObject, QTimer, Signal

# (label, voice) - multilingual voices also read Hindi and other languages in the same text
VOICES = [
    ("Ava · US · multilingual", "en-US-AvaMultilingualNeural"),
    ("Andrew · US · multilingual", "en-US-AndrewMultilingualNeural"),
    ("Emma · US · multilingual", "en-US-EmmaMultilingualNeural"),
    ("Brian · US · multilingual", "en-US-BrianMultilingualNeural"),
    ("Aria · US", "en-US-AriaNeural"),
    ("Jenny · US", "en-US-JennyNeural"),
    ("Guy · US", "en-US-GuyNeural"),
    ("Sonia · UK", "en-GB-SoniaNeural"),
    ("Ryan · UK", "en-GB-RyanNeural"),
    ("Neerja · India", "en-IN-NeerjaNeural"),
    ("Prabhat · India", "en-IN-PrabhatNeural"),
    ("Swara · Hindi", "hi-IN-SwaraNeural"),
    ("Madhur · Hindi", "hi-IN-MadhurNeural"),
    ("Natasha · Australia", "en-AU-NatashaNeural"),
]
SPEEDS = [0.75, 1.0, 1.25, 1.5, 1.75, 2.0]
AHEAD = 3            # chunks synthesized ahead of the one playing
CHUNK_CHARS = 260    # roughly one or two sentences: quick to start, quick to skip
FIRST_CHARS = 90
NET_TIMEOUT = 15


# -- text ------------------------------------------------------------------
def paragraphs(text):
    text = text.replace("\r", "").replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)   # words hyphenated across a line break
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()]


def _split_long(sentence, limit):
    out, cur = [], ""
    for part in re.split(r"(?<=[,;:])\s+|\s+(?=—)", sentence):
        while len(part) > limit:  # no punctuation to break on: break between words
            cut = part.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if cur and len(cur) + len(part) + 1 > limit:
            out.append(cur)
            cur = part
        else:
            cur = f"{cur} {part}".strip()
    if cur:
        out.append(cur)
    return out


def chunks(text):
    """Sentence-sized pieces. The very first one is kept short so speaking starts quickly."""
    out = []
    for para in paragraphs(text):
        sentences = []
        for s in re.split(r"(?<=[.!?…।])\s+", para):
            if s.strip():
                sentences.extend(_split_long(s.strip(), CHUNK_CHARS) if len(s) > CHUNK_CHARS else [s.strip()])
        cur = ""
        for s in sentences:
            limit = FIRST_CHARS if not out else CHUNK_CHARS  # the first piece stays short: speech starts sooner
            if cur and len(cur) + len(s) + 1 > limit:
                out.append(cur)
                cur = s
            else:
                cur = f"{cur} {s}".strip()
        if cur:
            out.append(cur)
    return out


# -- synthesis ---------------------------------------------------------------
def _rate(speed):
    return f"{int(round((speed - 1) * 100)):+d}%"


async def _natural(text, voice, speed):
    import edge_tts
    audio = bytearray()
    async for part in edge_tts.Communicate(text, voice, rate=_rate(speed)).stream():
        if part["type"] == "audio":
            audio += part["data"]
    if not audio:
        raise RuntimeError("no audio")
    return bytes(audio)


_offline_names = []


def offline_voices():
    if not _offline_names:
        try:
            from winrt.windows.media.speechsynthesis import SpeechSynthesizer
            _offline_names.extend(v.display_name for v in SpeechSynthesizer.all_voices)
        except Exception:
            pass
    return list(_offline_names)


async def _offline(text, voice_name, speed):
    from winrt.windows.media.speechsynthesis import SpeechSynthesizer
    from winrt.windows.storage.streams import DataReader
    synth = SpeechSynthesizer()
    for v in SpeechSynthesizer.all_voices:
        if v.display_name == voice_name:
            synth.voice = v
    synth.options.speaking_rate = max(.5, min(6.0, speed))
    stream = await synth.synthesize_text_to_stream_async(text)
    reader = DataReader(stream.get_input_stream_at(0))
    await reader.load_async(stream.size)
    data = bytearray(stream.size)
    reader.read_bytes(data)
    return bytes(data)


class Engine:
    """One long-lived asyncio loop for all synthesis. The first request in a process is slow (TLS, imports);
    keeping one loop warm makes every later request quick."""

    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True, name="tts-engine").start()

    def run(self, coro, timeout=None):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def warm_up(self, voice):
        """Pay the one-time startup cost in the background, before the first real read."""
        def work():
            offline_voices()
            try:
                self.run(_natural("Hi.", voice, 1.0), NET_TIMEOUT)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()


ENGINE = Engine()


class Job:
    """Synthesizes the chunks of one reading on a worker thread, a few ahead of playback."""

    def __init__(self, parts, voice, offline_voice, offline_only, speed, folder, start=0):
        self.parts, self.voice, self.offline_voice = parts, voice, offline_voice
        self.offline_only, self.speed, self.folder = offline_only, speed, folder
        self.files, self.used_offline, self.errors = {}, False, 0
        self.cursor, self.cancelled = start, False
        self.cond = threading.Condition()
        threading.Thread(target=self._run, daemon=True, name="tts").start()

    def ready(self, i):
        with self.cond:
            return self.files.get(i)

    def move(self, i):
        with self.cond:
            self.cursor = i
            self.cond.notify_all()

    def cancel(self):
        with self.cond:
            self.cancelled = True
            self.cond.notify_all()

    def _next_index(self):
        with self.cond:
            while not self.cancelled:
                for i in range(self.cursor, min(len(self.parts), self.cursor + AHEAD + 1)):
                    if i not in self.files:
                        return i
                self.cond.wait(.5)
        return None

    def _run(self):
        while True:
            i = self._next_index()
            if i is None:
                return
            text, data, ext = self.parts[i], None, "mp3"
            if not self.offline_only and self.errors < 2:
                try:
                    data = ENGINE.run(_natural(text, self.voice, self.speed), NET_TIMEOUT)
                except Exception:
                    self.errors += 1  # offline or the service hiccuped: fall back to the Windows voice
            if data is None:
                try:
                    data, ext = ENGINE.run(_offline(text, self.offline_voice, self.speed), NET_TIMEOUT), "wav"
                    self.used_offline = True
                except Exception:
                    data = b""
            path = os.path.join(self.folder, f"{id(self)}-{i}.{ext}")
            if data:
                with open(path, "wb") as f:
                    f.write(data)
            with self.cond:
                if self.cancelled:
                    return
                self.files[i] = path if data else ""


# -- playback ------------------------------------------------------------------
_mci = ctypes.windll.winmm.mciSendStringW
_mci.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]


def mci(cmd):
    buf = ctypes.create_unicode_buffer(128)
    err = _mci(cmd, buf, 128, None)
    return buf.value if err == 0 else None


class Clip:
    """One audio file opened in MCI."""
    _n = 0

    def __init__(self, path, volume):
        Clip._n += 1
        self.alias = f"listen{Clip._n}"
        self.started = 0.0
        self.ok = mci(f'open "{path}" type mpegvideo alias {self.alias}') is not None
        if self.ok:
            mci(f"set {self.alias} time format milliseconds")
            mci(f"setaudio {self.alias} volume to {int(volume * 10)}")

    def length(self):
        try:
            return int(mci(f"status {self.alias} length") or 0)
        except ValueError:
            return 0

    def play(self, frac=0.0):
        """Play from the start, or from a fraction of the way in."""
        self.started = time.monotonic()
        if frac > 0:
            mci(f"play {self.alias} from {int(self.length() * min(frac, .99))}")
        else:
            mci(f"play {self.alias}")

    def seek(self, frac):
        """Move while paused; playback picks up from here on resume."""
        mci(f"seek {self.alias} to {int(self.length() * min(frac, .99))}")

    def done(self):
        """Finished playing (ignoring the instant right after starting, when MCI may not have begun yet)."""
        return time.monotonic() - self.started > .3 and self.mode() == "stopped"

    def pause(self):
        mci(f"pause {self.alias}")

    def resume(self):
        self.started = time.monotonic()
        mci(f"play {self.alias}")  # continues from the paused (or sought) position

    def mode(self):
        return mci(f"status {self.alias} mode") or "stopped"

    def position(self):
        try:
            pos, length = int(mci(f"status {self.alias} position") or 0), self.length()
        except ValueError:
            return 0.0
        return pos / length if length else 0.0

    def close(self):
        mci(f"close {self.alias}")


class KeepAwake:
    """Inaudible silence on a loop while reading.

    Bluetooth headphones (and power-saving sound cards) go to sleep when nothing plays and need up to a second
    to wake up, swallowing whatever is played meanwhile: the first words. Starting this silence the moment a
    read begins wakes them while the voice is being prepared, and keeps them awake through pauses."""
    PREROLL = .6  # seconds the device must have been awake before speech starts

    def __init__(self, folder):
        self.path = os.path.join(folder, "keepawake.wav")
        with wave.open(self.path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(bytes(24000 * 2))  # one second of silence, looped
        self.clip, self.since = None, 0.0

    def start(self):
        if self.clip is None:
            self.clip = Clip(self.path, 100)
            if self.clip.ok:
                mci(f"play {self.clip.alias} repeat")
                self.since = time.monotonic()
            else:
                self.clip = None

    def ready(self):
        return self.clip is None or time.monotonic() - self.since >= self.PREROLL

    def stop(self):
        if self.clip:
            self.clip.close()
            self.clip = None


class Reader(QObject):
    """Reads text aloud. States: idle, preparing (waiting for audio), playing, paused."""
    changed = Signal()
    finished = Signal()

    def __init__(self, settings):
        super().__init__()
        self.s = settings
        self.folder = os.path.join(tempfile.gettempdir(), "Listen")
        shutil.rmtree(self.folder, ignore_errors=True)
        os.makedirs(self.folder, exist_ok=True)
        self.state, self.parts, self.index, self.job = "idle", [], 0, None
        self.clip, self.next_clip, self.text = None, None, ""
        self.starts, self.total = [], 1
        self.pending = None  # (fraction into the sentence, stay paused) after a seek
        self.awake = KeepAwake(self.folder)
        self._cool = QTimer(self, singleShot=True, interval=4000)  # let the device rest a few seconds after reading
        self._cool.timeout.connect(self.awake.stop)
        self._poll = QTimer(self, interval=60)
        self._poll.timeout.connect(self._tick)

    # -- control -------------------------------------------------------
    def read(self, text):
        self.stop(quiet=True)
        self.text = text
        self.parts = chunks(text)
        if not self.parts:
            return False
        # progress and seeking are measured in characters, so the slider maps evenly onto the text
        self.starts, pos = [], 0
        for part in self.parts:
            self.starts.append(pos)
            pos += len(part) + 1
        self.total = max(1, pos)
        self.index = 0
        self._cool.stop()
        self.awake.start()
        self._start_job(0)
        return True

    def _start_job(self, start):
        if self.job:
            self.job.cancel()
        s = self.s
        voices = offline_voices()
        offline = s["offline_voice"] if s["offline_voice"] in voices else (voices[0] if voices else "")
        self.job = Job(self.parts, s["voice"], offline, s["offline_only"], s["speed"], self.folder, start)
        self.state = "preparing"
        self._poll.start()
        self.changed.emit()

    def toggle(self):
        if self.state == "playing":
            self.clip.pause()
            self.state = "paused"
        elif self.state == "paused":
            self.clip.resume()
            self.state = "playing"
        self.changed.emit()

    def skip(self, delta):
        if not self.parts:
            return
        if delta < 0 and self.clip and self.clip.position() > .35:
            target = self.index  # back = start of this sentence, unless we just started it
        else:
            target = max(0, min(len(self.parts) - 1, self.index + delta))
        self._go(target, 0.0, paused=False)

    def seek(self, frac):
        """Jump to a point in the text (0..1), e.g. from clicking the player's progress bar."""
        if not self.parts or self.state == "idle":
            return
        target = max(0.0, min(.999, frac)) * self.total
        i = max(0, min(len(self.parts) - 1, sum(1 for st in self.starts if st <= target) - 1))
        within = (target - self.starts[i]) / max(1, len(self.parts[i]))
        paused = self.state == "paused"
        if i == self.index and self.clip:
            if paused:
                self.clip.seek(within)
            else:
                self.clip.play(within)
            self.changed.emit()
        else:
            self._go(i, within, paused)

    def _go(self, i, within, paused):
        self._close_clips()
        self.index = i
        self.job.move(i)
        self.pending = (within, paused)
        self.state = "preparing"
        self._tick()
        self.changed.emit()

    def set_speed(self, speed):
        """New speed applies at once: the current sentence restarts at the new pace."""
        self.s["speed"] = speed
        if self.state in ("playing", "paused", "preparing") and self.parts:
            self._close_clips()
            self.pending = None
            self._start_job(self.index)

    def stop(self, quiet=False):
        if self.job:
            self.job.cancel()
            self.job = None
        self._close_clips()
        self._poll.stop()
        self._cool.start()
        was = self.state
        self.state, self.parts, self.pending = "idle", [], None
        for f in os.listdir(self.folder):
            if f != "keepawake.wav":
                try:
                    os.remove(os.path.join(self.folder, f))
                except OSError:
                    pass
        if not quiet and was != "idle":
            self.changed.emit()

    def shutdown(self):
        self.stop(quiet=True)
        self.awake.stop()

    # -- internals -----------------------------------------------------
    def _close_clips(self):
        for c in (self.clip, self.next_clip):
            if c:
                c.close()
        self.clip = self.next_clip = None

    def _open(self, i):
        path = self.job.ready(i) if self.job else None
        if path is None:
            return None  # not synthesized yet
        clip = Clip(path, self.s["volume"]) if path else None
        return clip if clip and clip.ok else False  # False = this piece failed: skip it

    def _tick(self):
        if not self.job:
            return
        if self.state == "preparing":
            if not self.awake.ready():
                return  # give the headphones a moment to wake up so the first words aren't lost
            clip = self._open(self.index)
            if clip is None:
                return
            if clip is False:
                self._advance()
                return
            self.clip = clip
            within, paused = self.pending or (0.0, False)
            self.pending = None
            if paused:
                self.clip.seek(within)
                self.state = "paused"
            else:
                self.clip.play(within)
                self.state = "playing"
            self.job.move(self.index)
            self.changed.emit()
        elif self.state == "playing":
            if self.next_clip is None and self.index + 1 < len(self.parts):
                nxt = self._open(self.index + 1)
                if nxt:
                    self.next_clip = nxt  # opened early so the next sentence starts without a gap
            if self.clip.done():
                self._advance()

    def _advance(self):
        if self.clip:
            self.clip.close()
        self.clip = None
        self.index += 1
        if self.index >= len(self.parts):
            self.stop(quiet=True)
            self.changed.emit()
            self.finished.emit()
            return
        self.job.move(self.index)
        if self.next_clip:
            self.clip, self.next_clip = self.next_clip, None
            self.clip.play()
            self.state = "playing"
        else:
            self.state = "preparing"
        self.changed.emit()

    # -- queries -------------------------------------------------------
    @property
    def current_text(self):
        return self.parts[self.index] if self.parts and self.index < len(self.parts) else ""

    def progress(self):
        if not self.parts:
            return 0.0
        within = self.clip.position() if self.clip and self.state in ("playing", "paused") else 0.0
        if self.pending and self.state == "preparing":
            within = self.pending[0]
        return min(1.0, (self.starts[self.index] + within * len(self.parts[self.index])) / self.total)

    @property
    def offline_now(self):
        return bool(self.job and self.job.used_offline)

"""Thread-safe handoff between the single laptop microphone and phone speaker."""
import threading
import time
from collections import deque


class PhoneVoice:
    def __init__(self):
        self.lock = threading.Lock()
        self.client = None
        self.last_seen = 0
        self.capture = False
        self.phase = 'idle'
        self.pending = deque()
        self.serial = 0
        self.language = 'ar'
        self.last_error = ''
        self.resume_at = 0.0

    def ready(self):
        return self.client is not None and time.monotonic() - self.last_seen < 5

    def poll(self, client, enabled, ack=None, failed=False):
        with self.lock:
            if not self.ready() and enabled:
                self.client = client
            if client == self.client and enabled:
                self.last_seen = time.monotonic()
                if self.pending and ack == self.pending[0]['id']:
                    self.pending.popleft()
                    self.resume_at = time.monotonic() + .35
                    self.last_error = 'Phone TTS failed — check phone speech engine.' if failed else ''
            elif client == self.client:
                self.client = None
            active = enabled and client == self.client and self.ready()
            if active and self.last_error:
                # A failed playback must not re-arm the mic. Require another phone tap.
                self.client = None
                self.last_error = ''
                return {'active': False, 'speech': None, 'animation': 'error', 'sound_failed': True}
            item = self.pending[0].copy() if active and self.pending and not self.capture else None
            return {'active': active, 'speech': item, 'animation': item['animation'] if item else self.phase}

    def enqueue(self, text, language, animation='responding'):
        if not text:
            return
        with self.lock:
            self.serial += 1
            self.pending.append(dict(id=self.serial, text=text, language=language, animation=animation))

    def begin_capture(self):
        with self.lock:
            if not self.ready() or self.pending or self.capture or time.monotonic() < self.resume_at:
                return False
            self.capture = True
            return True

    def interrupted(self):
        with self.lock:
            return not self.ready() or bool(self.pending)

    def end_capture(self):
        with self.lock:
            self.capture = False

    def set_phase(self, phase):
        with self.lock:
            self.phase = phase

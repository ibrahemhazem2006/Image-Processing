"""Single default Windows input; original ChineseVoice Whisper decoder unchanged."""
import os
import io
import math
import threading
import wave
import time
from collections import deque
import tkinter as tk
from tkinter import ttk
import numpy as np
from . import microphone
from .hologram import split_wake, reply_language

LANGUAGES={'Auto':'auto','Arabic / Egyptian':'ar','English':'en','Mixed Arabic + English':'mix','Simplified Chinese':'zh'}
END_SILENCE_SECONDS = .78
FOLLOWUP_SECONDS = 8.0


class WakeSession:
    """One activation authorizes one utterance, never the following one."""
    def __init__(self, required=True):
        self.required = required
        self.awaiting = False

    def reset(self):
        self.awaiting = False

    def route(self, text):
        wake, cmd = split_wake(text)
        if wake and not cmd:
            self.awaiting = True
            return 'activated', ''
        if self.required and not self.awaiting and not wake:
            return 'ignore', ''
        self.reset()
        cmd = (cmd if wake else text).strip()
        if not cmd or len(cmd) > 1000:
            return 'ignore', ''
        return 'command', cmd


class Utterance:
    """Small recording envelope around the earlier native PCM capture approach."""
    def __init__(self, rate, frames):
        self.seconds=frames/rate
        self.floor=100.
        self.pre=deque(maxlen=max(1,round(.35/self.seconds)))
        self.chunks=[]
        self.voiced=0.
        self.quiet_frames=0
        self.end_frames=max(1, math.ceil(END_SILENCE_SECONDS/self.seconds - 1e-9))
        self.heard=False
        self.elapsed=0.
    def feed(self, pcm):
        x=np.frombuffer(pcm,dtype='<i2').astype(np.float32)
        rms=float(np.sqrt(np.mean(x*x))) if len(x) else 0.
        loud=rms>=max(240.,self.floor*2.5)
        if not self.heard:
            self.pre.append(pcm)
            if loud: self.voiced+=self.seconds
            else:
                self.voiced=0.
                self.floor=.94*self.floor+.06*min(rms,400.)
            if self.voiced>=.18:
                self.heard=True; self.chunks=list(self.pre); self.elapsed=len(self.chunks)*self.seconds
            return False
        self.chunks.append(pcm); self.elapsed+=self.seconds
        self.quiet_frames=0 if loud else self.quiet_frames+1
        return self.quiet_frames>=self.end_frames or self.elapsed>=20.
    def wav(self,rate):
        if not self.heard: return None
        out=io.BytesIO()
        with wave.open(out,'wb') as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate); f.writeframes(b''.join(self.chunks))
        return out.getvalue()


def capture_wav(stop, phone, phase, limit=None):
    import sounddevice as sd
    rate=int(sd.query_devices(kind='input')['default_samplerate'])
    frames=max(1,int(rate*.06)); detector=Utterance(rate,frames)
    deadline=time.monotonic()+limit if limit else None
    with sd.RawInputStream(samplerate=rate,blocksize=frames,channels=1,dtype='int16') as stream:
        while not stop.is_set() and not phone.interrupted():
            if deadline and not detector.heard and time.monotonic()>deadline: return None
            data,_=stream.read(frames)
            done=detector.feed(bytes(data))
            # Standby remains visually idle until a wake phrase has been decoded.
            phone.set_phase(phase)
            if done: return detector.wav(rate)
    return None


class DesktopVoice:
    def __init__(self,app):
        self.app=app; self.bridge=app.bridge; self.phone=self.bridge.phone
        self.stop=threading.Event(); self.thread=None
        self.status=tk.StringVar(value='Open phone link, tap Enable sound once, then Start Mic.')
        self.language=tk.StringVar(value='Auto')
        frame=ttk.Frame(app,padding=(18,0,18,8)); frame.pack(fill='x',before=app.main_frame)
        self.button=ttk.Button(frame,text='Start Mic',style='Accent.TButton',command=self.toggle); self.button.pack(side='left',padx=(0,8))
        self.langbox=ttk.Combobox(frame,textvariable=self.language,values=list(LANGUAGES),state='readonly',width=24); self.langbox.pack(side='left')
        ttk.Button(frame,text='Copy phone link',command=self.copy_link).pack(side='left',padx=8)
        ttk.Label(frame,textvariable=self.status,style='Muted.TLabel',wraplength=720).pack(side='left',padx=5)
    def copy_link(self):
        link=self.bridge.addresses()[1]
        self.app.clipboard_clear(); self.app.clipboard_append(link)
        self.status.set('Copied Wi-Fi link. For Tailscale use its HTTPS hostname + same path.')
    def toggle(self):
        if self.thread and self.thread.is_alive():
            self.stop.set(); self.button.configure(text='Stopping…',state='disabled'); return
        self.stop=threading.Event(); lang=LANGUAGES[self.language.get()]
        wake = os.getenv("SAFESHARE_WAKE_WORD") == "1"
        self.button.configure(text='Stop Mic'); self.langbox.configure(state='disabled')
        self.thread=threading.Thread(target=self.run,args=(lang,wake),daemon=True); self.thread.start()
    def tell(self,text): self.app.events.put(('desktop_voice',('status',text)))
    def handle(self,event):
        kind,value=event
        if any('\u0600' <= c <= '\u06ff' for c in value):
            print('[Voice status]', value, flush=True)
            value='Voice operation failed. See the terminal for technical details.'
        if kind=='status': self.status.set(value)
        elif kind=='stopped':
            self.status.set(value); self.button.configure(text='Start Mic',state='normal'); self.langbox.configure(state='readonly')
    def run(self,lang,wake_required):
        stop=self.stop; session=WakeSession(wake_required); final='Mic stopped.'
        try:
            self.tell('Loading local Whisper model…')
            microphone.prepare_model()
            while not stop.is_set():
                if not self.phone.begin_capture():
                    # A disconnected phone cancels an unfinished wake session.
                    if not self.phone.ready(): session.reset()
                    self.phone.set_phase('idle')
                    self.tell('Waiting for phone / phone speaking…'); stop.wait(.15); continue
                active=session.awaiting or not wake_required
                phase='listening' if active else 'idle'
                try:
                    self.phone.set_phase(phase)
                    self.tell('Listening for command…' if active else 'Standby — say Hey SafeShare')
                    wav=capture_wav(stop,self.phone,phase,FOLLOWUP_SECONDS if session.awaiting else None)
                finally: self.phone.end_capture()
                if stop.is_set(): break
                if self.phone.interrupted():
                    session.reset(); continue
                if not wav:
                    session.reset(); self.phone.set_phase('idle'); continue
                # Keep the existing ChineseVoice decoder, model, and beam size.
                if active: self.phone.set_phase('thinking')
                self.tell('Whisper processing…')
                try: text=microphone.transcribe(wav,None if lang=='auto' else lang)
                except ValueError:
                    session.reset(); self.phone.set_phase('idle'); continue
                if stop.is_set(): break
                if not self.phone.ready():
                    session.reset(); continue
                self.tell('Speech recognized (Arabic).' if any('\u0600' <= c <= '\u06ff' for c in text) else 'Speech recognized (Chinese).' if any('\u3400' <= c <= '\u9fff' for c in text) else 'Recognized: '+text)
                action,cmd=session.route(text)
                if action=='ignore':
                    self.phone.set_phase('idle'); continue
                if action=='activated':
                    # No spoken greeting that would mask the next command or require
                    # a tap. The phone's listening animation is the ready signal.
                    self.phone.set_phase('listening')
                    continue
                self.phone.set_phase('thinking')
                self.phone.language=reply_language(cmd)
                try:
                    result=self.bridge.desktop_command(cmd)
                except Exception as exc:
                    # Do not retry an operation whose execution status is unknown.
                    self.tell('Command connection error: '+str(exc))
                    self.phone.set_phase('error')
                    self.phone.enqueue({'ar':'حصل خطأ في الاتصال. راجع حالة التطبيق.','en':'Connection error. Check the application status.','zh':'连接错误，请检查应用状态。'}[self.phone.language],self.phone.language,'error')
                else:
                    self.phone.enqueue(result.get('message',''),result.get('language',self.phone.language))
                # The phone is the only speaker. Resume standby only after its
                # playback acknowledgement and the existing acoustic guard.
                while not stop.is_set() and self.phone.interrupted():
                    if not self.phone.ready(): break
                    stop.wait(.10)
                self.phone.set_phase('idle')
        except Exception as exc:
            final='Mic stopped: '+str(exc); self.phone.set_phase('error')
        finally:
            self.phone.end_capture(); self.phone.set_phase('idle'); self.app.events.put(('desktop_voice',('stopped',final)))
    def close(self): self.stop.set()

/* Hands-free controller. Retains MediaRecorder and the original bridge.
 * Audio remains on this phone until a speech segment is submitted to the laptop.
 */
(() => {
    'use strict';
    const SILENCE_MS = 720, MIN_SPEECH_MS = 220, MAX_SPEECH_MS = 12000,
          IDLE_ROLL_MS = 6500, COMMAND_WAIT_MS = 10000;
    const initButton = byId('voice-init');
    const mobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) ||
        (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    let enabled = false, generation = 0, stream, context, source, analyser, frame,
        session, loop, request, starting = false, phase = 'wake', commandUntil = 0,
        noise = .006, wakeLock, voiceState = 'standby', speaking = false,
        lastScan = null, pendingNotice = null, noticeBusy = false, lastLanguage = 'en', retryAt = 0;
    const labels = {
        standby:'Say “Hey SafeShare”', wake_detected:'Ready for your command',
        listening:'Listening…', processing:'Recognizing speech…', executing:'Running command…',
        speaking:'Speaking…', success:'Scan complete', error:'Voice unavailable — try again'
    };
    function state(next, detail = labels[next]) {
        voiceState = next;
        hologram.dataset.voice = next;
        const display = {standby:'idle',wake_detected:'listening',listening:'listening',processing:'waiting',executing:'processing',speaking:'recognized',success:'completed',error:'error'};
        showState(display[next], detail);
        microphone.setAttribute('aria-pressed', String(enabled));
        listeningLabel.textContent = enabled ? labels[next] : 'Enable hands-free voice';
    }
    function language() {
        const manual = byId('speech-language').value;
        return ['ar','en','zh'].includes(manual) ? manual : lastLanguage;
    }
    function translated(en, ar, zh, lang = language()) { return lang === 'zh' ? zh : lang === 'ar' ? ar : en; }
    function inferred(text, fallback = language()) {
        return /[\u3400-\u9fff]/u.test(text) ? 'zh' : /[\u0600-\u06ff]/u.test(text) ? 'ar' : /[a-z]/i.test(text) ? 'en' : fallback;
    }
    function tracks(on) { stream?.getAudioTracks().forEach(t => {t.enabled = on;}); }
    function discard() {
        const old = session;
        session = null;
        clearInterval(loop); loop = undefined;
        if (old && old.recorder.state !== 'inactive') {
            old.recorder.onstop = null; old.recorder.ondataavailable = null;
            try { old.recorder.stop(); } catch {}
        }
        tracks(false);
    }
    function releaseWakeLock() { const old = wakeLock; wakeLock = null; if (old) void old.release().catch(() => {}); }
    async function keepAwake() {
        if (!hologram.hidden && !document.hidden && navigator.wakeLock && !wakeLock) {
            try { const lock = await navigator.wakeLock.request('screen');
                if (hologram.hidden || document.hidden) { await lock.release(); return; }
                wakeLock = lock;
                lock.addEventListener('release', () => { if (wakeLock === lock) wakeLock = null; });
            } catch {}
        }
    }
    function stop() {
        enabled = false; generation++; starting = false; discard(); request?.abort(); request = null;
        if (speaking) window.speechSynthesis?.cancel();
        stream?.getTracks().forEach(t => t.stop()); stream = null;
        if (context) void context.close().catch(() => {});
        context = source = analyser = null; speaking = false; phase = 'wake'; pendingNotice = null;
        releaseWakeLock();
        initButton.hidden = !hologram.hidden ? false : true;
        microphone.setAttribute('aria-pressed','false');
        listeningLabel.textContent = 'Enable hands-free voice';
    }
    function offline() {
        if (!enabled) return;
        discard(); request?.abort(); phase = 'wake';
        state('error','Laptop disconnected. Waiting to reconnect…');
    }
    async function unlockSound() {
        if (context?.state === 'suspended') void context.resume().catch(() => {});
        // A short silent utterance may unlock Safari on the first user gesture.
        if (window.speechSynthesis && window.SpeechSynthesisUtterance && !speaking) {
            const unlock = new SpeechSynthesisUtterance(' '); unlock.volume = 0;
            try { speechSynthesis.speak(unlock); } catch {}
        }
    }
    async function start(gesture = false) {
        if (mockActive) return;
        if (enabled && stream) { if (gesture) void unlockSound(); void keepAwake(); return; }
        if (starting) { if (gesture) void unlockSound(); return; }
        const token = ++generation; starting = true; enabled = true;
        const begun = performance.now();
        try {
            if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder || !(window.AudioContext || window.webkitAudioContext)) throw new Error('HTTPS / microphone API unavailable');
            context = new (window.AudioContext || window.webkitAudioContext)();
            if (!gesture) initButton.hidden = false;
            if (gesture) void unlockSound();
            const selected = audioInput.value;
            const captured = await navigator.mediaDevices.getUserMedia({audio:{
                ...(selected ? {deviceId:{exact:selected}} : {}), echoCancellation:true,
                noiseSuppression:true, autoGainControl:false, channelCount:1}});
            if (token !== generation) {captured.getTracks().forEach(t=>t.stop()); return;}
            stream = captured; tracks(false);
            await context.resume();
            if (token !== generation) return;
            source = context.createMediaStreamSource(stream);
            analyser = context.createAnalyser(); analyser.fftSize = 1024; source.connect(analyser);
            frame = new Float32Array(analyser.fftSize);
            for (const track of stream.getAudioTracks()) track.addEventListener('ended', () => {
                if (token !== generation) return;
                stop(); state('error','Microphone disconnected. Enable voice again.');
            });
            void loadAudioInputs(); initButton.hidden = true;
            console.info('[Voice] microphone initialization ms', Math.round(performance.now()-begun));
            phase = 'wake'; noise = .006; state('standby'); void keepAwake();
            if (online && !document.hidden) arm();
        } catch (err) {
            if (token !== generation) return;
            stop(); initButton.hidden = false;
            state('error', `Microphone / permission: ${err.message || err.name}. Tap Enable voice once.`);
        } finally { if (token === generation) starting = false; }
    }
    function arm() {
        if (!enabled || !stream || !analyser || session || request || activeRequest || speaking || noticeBusy || !online || mockActive || document.hidden || performance.now() < retryAt) return;
        if (pendingNotice) { void announceNotice(); return; }
        const now = performance.now();
        if (phase === 'command' && now >= commandUntil) phase = 'wake';
        tracks(true);
        let recorder;
        try { recorder = new MediaRecorder(stream); }
        catch (err) { stop(); state('error',err.message); return; }
        const clip = {recorder, chunks:[], born:now, first:0, last:0, voiced:0, streak:0,
                      phase, token:generation, end:0, smooth:0, stationary:0};
        session = clip;
        recorder.ondataavailable = e => {if (e.data.size) clip.chunks.push(e.data);};
        recorder.onerror = () => { if (session === clip) {discard(); retryAt = performance.now()+1000; state('error','Recording interrupted. Retrying…');} };
        recorder.onstop = () => { if (session === clip) {session = null; void processClip(clip);} };
        try { recorder.start(); }
        catch (err) {discard(); retryAt = performance.now()+1000; state('error',err.message); return;}
        state(phase === 'wake' ? 'standby' : 'listening');
        loop = setInterval(() => tick(clip), 40);
    }
    function tick(clip) {
        if (session !== clip || clip.recorder.state !== 'recording') return;
        const now = performance.now();
        analyser.getFloatTimeDomainData(frame);
        let sum = 0; for (const v of frame) sum += v*v;
        const rms = Math.sqrt(sum/frame.length);
        // Learn a stable fan/air-conditioner floor gradually, without suppressing brief speech peaks.
        if (clip.smooth && Math.abs(rms-clip.smooth) < Math.max(.001,clip.smooth*.12)) clip.stationary += 40;
        else clip.stationary = 0;
        clip.smooth = clip.smooth ? clip.smooth*.8+rms*.2 : rms;
        if (clip.stationary >= 1600) noise = Math.min(.05,Math.max(noise,clip.smooth*.95));
        const threshold = Math.max(.009, noise*2.7);
        const loud = rms > threshold;
        hologram.style.setProperty('--voice-level', Math.min(1,rms*7).toFixed(3));
        if (!clip.first && !loud) noise = Math.min(.07,Math.max(.001,noise*.96+rms*.04));
        if (loud) {
            clip.streak++;
            if (clip.streak >= 2) {
                if (!clip.first) clip.first = now-40;
                clip.last = now; clip.voiced += 40;
                if (clip.phase === 'command' && voiceState !== 'listening') state('listening');
            }
        } else clip.streak = 0;
        if (clip.first && (now-clip.last >= SILENCE_MS || now-clip.first >= MAX_SPEECH_MS)) {
            clip.end = now;
            if (now-clip.first >= MAX_SPEECH_MS && now-clip.last < SILENCE_MS) {
                // Never execute a command cut off mid-sentence by the hard timeout.
                discard(); phase='wake'; retryAt=performance.now()+800;
                state('error','Speech was too long. Say Hey SafeShare and repeat a short command.');
                if (clip.phase==='command') void speak(translated('Please repeat a shorter command.','ممكن تعيد الأمر بجملة أقصر؟','请重复一个简短的命令。'),language(),'error').then(arm);
                return;
            }
            if (clip.voiced < MIN_SPEECH_MS) {discard(); arm(); return;}
            clearInterval(loop); loop = undefined;
            console.info('[Voice] endpoint silence ms',Math.round(now-clip.last));
            try {clip.recorder.stop();} catch {discard(); arm();}
        } else if (!clip.first && !loud && ((clip.phase === 'command' && now >= commandUntil) || now-clip.born >= IDLE_ROLL_MS)) {
            // Rotate only quiet recordings: each submitted clip is a complete MediaRecorder container,
            // with preceding silence retained as onset padding. No orphan WebM/MP4 chunks.
            discard(); arm();
        }
    }
    async function beep() {
        if (!context || context.state !== 'running') return;
        try {
            const osc = context.createOscillator(), gain = context.createGain();
            osc.frequency.value = 660; gain.gain.setValueAtTime(.035,context.currentTime);
            gain.gain.exponentialRampToValueAtTime(.001,context.currentTime+.13);
            osc.connect(gain);gain.connect(context.destination); osc.start();osc.stop(context.currentTime+.14);
            await new Promise(r=>setTimeout(r,180));
        } catch {}
    }
    async function speak(text, lang, animation='speaking', speechEnd=null) {
        if (!text) return;
        discard(); speaking = true; state(animation,text);
        const began = performance.now();
        try {
            if (!window.speechSynthesis || !window.SpeechSynthesisUtterance) throw new Error('TTS unavailable');
            const synth = window.speechSynthesis; synth.cancel();
            const utterance = new SpeechSynthesisUtterance(text);
            utterance.lang = {ar:'ar-EG',zh:'zh-CN',en:'en-US'}[lang] || 'en-US';
            const voices = synth.getVoices();
            const exact = voices.find(v=>v.lang.replace('_','-').toLowerCase()===utterance.lang.toLowerCase());
            const same = voices.find(v=>v.lang.toLowerCase().startsWith(utterance.lang.slice(0,2)));
            if (exact || same) utterance.voice = exact || same;
            await new Promise((resolve,reject)=>{
                let settled=false; const done=(error)=>{if(settled)return;settled=true;clearTimeout(timer);error?reject(error):resolve();};
                const timer=setTimeout(()=>{synth.cancel();done(new Error('TTS timeout'));},Math.min(45000,Math.max(9000,text.length*150)));
                utterance.onstart=()=>{console.info('[Voice] TTS start ms',Math.round(performance.now()-began));if(speechEnd!==null)console.info('[Voice] end of speech to spoken response ms',Math.round(performance.now()-speechEnd));};
                utterance.onend=()=>done(); utterance.onerror=e=>done(new Error(e.error||'TTS failed'));
                try{synth.speak(utterance);}catch(e){done(e);}
            });
        } catch(err) {console.warn('[Voice]',err); state('error','Speech playback unavailable. Enable sound or install the language voice.');}
        finally {speaking=false; await new Promise(r=>setTimeout(r,250));}
    }
    async function processClip(clip) {
        tracks(false);
        const token = clip.token;
        if (!enabled || token!==generation) return;
        const controller = new AbortController(); request = controller;
        const timeout = setTimeout(()=>controller.abort(),45000);
        const valid = ()=>enabled && token===generation && !controller.signal.aborted && online;
        try {
            state('processing');
            const blob = new Blob(clip.chunks,{type:clip.recorder.mimeType});
            if (!blob.size) throw new Error('Empty recording');
            const response=await fetch(api+'/transcribe',{method:'POST',body:blob,signal:controller.signal,
                headers:{'X-Speech-Language':byId('speech-language').value,'X-Voice-Phase':clip.phase}});
            const data=await response.json();
            clearTimeout(timeout);
            if (!valid()) return;
            if (!response.ok) throw new Error(data.message||'Recognition failed');
            console.info('[Voice] backend decode ms',data.decode_ms,'language',data.language,data.language_probability);
            if (!data.confident) {
                if (clip.phase==='command') await speak(translated('Please repeat clearly.','ممكن تعيد الأمر بوضوح؟','请再说一遍。'),language());
                phase='wake'; return;
            }
            if (clip.phase==='wake' && !data.wake) {phase='wake';return;}
            if (data.wake) {
                state('wake_detected'); await beep();
                if (!valid()) return;
                if (!data.command) {phase='command'; commandUntil=performance.now()+COMMAND_WAIT_MS;return;}
            }
            phase='wake';
            if (!data.command || !data.ticket) return;
            lastLanguage=inferred(data.command,data.language);
            transcript.value=data.command; addConversation('user',data.command); state('executing');
            const result=await sendCommand(data.command,'handsfree',data.ticket);
            if (!valid()) return;
            console.info('[Voice] end of recording to command response ms',Math.round(performance.now()-clip.end));
            if (result?.language) lastLanguage=result.language;
            if (result?.scan_started) {hologram.dataset.scan='started'; await beep();}
            if (result?.message) await speak(result.message,lastLanguage,result.status==='error'?'error':'speaking',clip.last);
            else await speak(translated('Please try again.','حاول تاني.','请再试一次。'),lastLanguage,'error');
        } catch(err) {
            if (enabled && token===generation) {
                phase='wake'; retryAt=performance.now()+700; state('error',err.message||'Voice connection failed');
            }
        } finally {
            clearTimeout(timeout); if(request===controller) request=null;
            if(enabled && token===generation && online && !document.hidden) arm();
        }
    }
    async function announceNotice() {
        if (!pendingNotice || !enabled || request || activeRequest || speaking || noticeBusy || !online) return;
        noticeBusy = true;
        const event=pendingNotice;pendingNotice=null;
        const token=generation; discard(); phase='wake';
        if (event.kind==='completed') {
            state('success'); await beep();
            if(token===generation) await speak(translated('Scan completed successfully.','تم الفحص بنجاح.','扫描成功完成。'),lastLanguage,'success');
        } else if(event.kind==='error') {
            await speak(translated('The scan could not be completed. Check the laptop for the error.','تعذر إكمال الفحص. راجع الخطأ على اللابتوب.','扫描未能完成，请在电脑上查看错误。'),lastLanguage,'error');
        }
        noticeBusy = false;
        if(token===generation) arm();
    }
    function health(data) {
        const ev=data.scan_event;
        if(ev) {
            hologram.dataset.scan=ev.kind==='started'?'started':'idle';
            if(lastScan!==null && ev.id!==lastScan && ['completed','error'].includes(ev.kind) && enabled) pendingNotice=ev;
            lastScan=ev.id;
        }
        if(enabled && !mockActive && !request && !activeRequest && !speaking && !noticeBusy && !starting) {
            if(pendingNotice && (!session || !session.first)) void announceNotice();
            else if(!session) arm();
        }
    }
    async function speakNow() {
        if (mockActive || request || activeRequest || speaking || noticeBusy) return;
        await start(true);
        if (!enabled || !stream || !analyser || request || activeRequest || speaking) return;
        discard(); phase='command'; commandUntil=performance.now()+COMMAND_WAIT_MS; arm();
    }
    byId('speak-now').addEventListener('click',()=>void speakNow());
    async function typedReply(result) { if(result?.message) await speak(result.message,result.language||inferred(result.message)); }
    window.safeVoice={start,stop,offline,health,typedReply,releaseWakeLock,get enabled(){return enabled;}};
    microphone.addEventListener('click',()=>{if(starting) {void unlockSound();} else if(enabled) {stop();state('standby','Voice paused. Tap microphone to enable.');} else void start(true);});
    initButton.addEventListener('click',event=>{event.stopPropagation();void start(true);});
    audioInput.addEventListener('change',()=>{if(enabled){stop();void start(true);}});
    document.addEventListener('visibilitychange',()=>{
        if(document.hidden){discard();releaseWakeLock();}
        else if(enabled){void keepAwake();arm();}
    });
    window.addEventListener('pageshow',e=>{if(e.persisted && mobile)void start(false);});
    if(mobile) void start(false);
})();

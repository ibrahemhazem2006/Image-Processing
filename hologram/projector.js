// Phone display + speaker only. Never requests getUserMedia or records audio.
const stage=document.getElementById('stage'), button=document.getElementById('enable'), notice=document.getElementById('notice');
const allowed=new Set(['idle','listening','thinking','scanning','responding','success','error','offline']);
let client=globalThis.crypto?.randomUUID?.() || String(Date.now())+Math.random();
let enabled=false, busy=false, speaking=false, ack=null, failed=false, lastSpoken=null, lock=null;
function animation(s){if(allowed.has(s))stage.dataset.state=s;}
async function keepAwake(){if(document.hidden||!navigator.wakeLock||lock)return;try{lock=await navigator.wakeLock.request('screen');lock.addEventListener('release',()=>{lock=null;});}catch{}}
function speak(item){
    if(speaking)return;
    speaking=true; animation(item.animation);
    let timer, ended=false;
    const finish=(error)=>{
        if(ended)return;ended=true;clearTimeout(timer);speaking=false;
        ack=item.id; failed=!!error;lastSpoken=item.id;
        if(error){notice.textContent='Phone voice unavailable. Tap Enable sound and check Text-to-Speech settings.';button.hidden=false;}
        void sync();
    };
    try{
        const synth=window.speechSynthesis;
        const u=new SpeechSynthesisUtterance(item.text);
        u.lang=({ar:'ar-EG',zh:'zh-CN',en:'en-US'})[item.language]||'en-US';
        const voices=synth.getVoices(); const base=u.lang.split('-')[0];
        const voice=voices.find(v=>v.lang.toLowerCase()===u.lang.toLowerCase())||voices.find(v=>v.lang.toLowerCase().startsWith(base));
        if(voice)u.voice=voice;
        u.onend=()=>finish(false);u.onerror=()=>finish(true);
        timer=setTimeout(()=>{synth.cancel();finish(true);},Math.min(90000,Math.max(15000,item.text.length*220)));
        synth.speak(u);
    }catch{finish(true);}
}
async function sync(){
    if(busy)return;busy=true;
    const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),3000);
    try{
        const sentAck=ack;
        const r=await fetch('phone',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({client,enabled,ack:sentAck,failed}),cache:'no-store',signal:controller.signal});
        if(!r.ok)throw Error();const data=await r.json();
        if(data.sound_failed){ack=null;failed=false;enabled=false;button.hidden=false;notice.textContent='Phone speech failed. Enable sound again.';animation('error');return;}
        if(sentAck===ack&&data.active){ack=null;failed=false;}
        if(!speaking)animation(data.animation);
        if(enabled&&!data.active)notice.textContent='Another phone is active; close its display.';
        else if(enabled&&button.hidden)notice.textContent='';
        if(data.active&&data.speech&&!speaking){
            if(data.speech.id===lastSpoken)ack=lastSpoken;
            else speak(data.speech);
        }
    }catch{if(!speaking)animation('offline');notice.textContent='Reconnecting to laptop…';}
    finally{busy=false;clearTimeout(timer);}
}
button.addEventListener('click',()=>{
    if(!window.speechSynthesis||!window.SpeechSynthesisUtterance){notice.textContent='Open in Chrome with a speech engine enabled.';return;}
    if(speaking)return;
    // A real short utterance from the user's tap unlocks browser audio.
    button.disabled=true;
    let finished=false;let timer;
    function done(ok){if(finished)return;finished=true;clearTimeout(timer);button.disabled=false;enabled=ok;button.hidden=ok;notice.textContent=ok?'':'Enable phone Text-to-Speech and try again.';void sync();}
    const u=new SpeechSynthesisUtterance('SafeShare ready');u.lang='en-US';u.onend=()=>done(true);u.onerror=()=>done(false);
    try{timer=setTimeout(()=>{speechSynthesis.cancel();done(false);},12000);speechSynthesis.speak(u);}catch{done(false);}
    if(!document.fullscreenElement&&stage.requestFullscreen)stage.requestFullscreen().catch(()=>{});void keepAwake();
});
document.addEventListener('visibilitychange',()=>{if(!document.hidden){void keepAwake();void sync();}});
void sync();setInterval(sync,350);void keepAwake();

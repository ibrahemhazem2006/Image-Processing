// Node VM test with browser API doubles, NOT a real microphone or browser test.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const flush = () => new Promise(r=>setImmediate(r));
async function run() {
    let now=100, amplitude=0, loop=null, track={enabled:false,stop(){},addEventListener(){}}, recorders=[], responses=[], sent=[], spoken=[], requests=0;
    const nodes = {};
    function node(id) {return nodes[id] ||= {hidden:false,value:id==='speech-language'?'auto':'',dataset:{},style:{setProperty(){}},setAttribute(){},addEventListener(){}};}
    class Recorder {
        constructor(stream){this.state='inactive';this.mimeType='audio/webm';recorders.push(this);}
        start(){this.state='recording';}
        stop(){this.state='inactive';this.ondataavailable?.({data:new Blob(['audio'])});this.onstop?.();}
    }
    class Context {
        constructor(){this.state='running';this.currentTime=0;this.destination={};}
        resume(){return Promise.resolve();} close(){return Promise.resolve();}
        createMediaStreamSource(){return {connect(){}};}
        createAnalyser(){return {fftSize:1024,getFloatTimeDomainData(arr){arr.fill(amplitude);}};}
        createOscillator(){return {frequency:{},connect(){},start(){},stop(){}};}
        createGain(){return {gain:{setValueAtTime(){},exponentialRampToValueAtTime(){}},connect(){}};}
    }
    const hologram=node('hologram');
    const sandbox={console,Blob,AbortController,Float32Array,Math,performance:{now:()=>now},
        navigator:{userAgent:'Desktop',platform:'Win32',mediaDevices:{getUserMedia:async()=>({getTracks:()=>[track],getAudioTracks:()=>[track]})}},
        document:{hidden:false,addEventListener(){}},AudioContext:Context,MediaRecorder:Recorder,
        speechSynthesis:{getVoices:()=>[],cancel(){},speak(u){if(u.text.trim()){assert.equal(track.enabled,false,'microphone muted during TTS');spoken.push(u.text);}setImmediate(()=>{u.onstart?.();u.onend?.();});}},
        SpeechSynthesisUtterance:class{constructor(text){this.text=text;}},
        byId:node, hologram, microphone:node('mic'),audioInput:node('audio-input'),listeningLabel:node('listening'),transcript:node('transcript'),
        online:true,mockActive:false,activeRequest:null,api:'http://fixture',showState(){},loadAudioInputs:async()=>{},addConversation(){},
        setInterval(fn){loop=fn;return 1;},clearInterval(){loop=null;},setTimeout,clearTimeout,addEventListener(){},
        fetch:async()=>{requests++;assert.equal(track.enabled,false,'mic muted while transcribing');const reply=responses.shift();assert.ok(reply,'unexpected transcription');return {ok:true,json:async()=>reply};},
        sendCommand:async(command,source,ticket)=>{assert.equal(track.enabled,false);sent.push({command,source,ticket});return {message:'Okay.',language:'en',status:'completed'};}
    };sandbox.window=sandbox;
    vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../hologram/voice.js'),'utf8'),sandbox);
    await sandbox.safeVoice.start(true);await flush();
    assert.equal(hologram.dataset.voice,'standby');
    function step(ms, level) {amplitude=level;for(let i=0;i<ms;i+=40){now+=40;loop?.();}}
    function utterance(reply){responses.push(reply);step(400,0);step(520,.08);step(760,0);}
    const wait=ms=>new Promise(r=>setTimeout(r,ms));
    // Quiet input never transcribes, even across a quiet recorder rollover.
    step(8000,0);assert.equal(requests,0);assert.equal(recorders.filter(r=>r.state==='recording').length,1);
    // Ordinary speech without wake word never dispatches.
    utterance({confident:true,wake:false,command:''});await flush();assert.equal(requests,1);assert.equal(sent.length,0);
    // Wake + separate command; recorder is automatically stopped by silence.
    utterance({confident:true,wake:true,command:''});await wait(230);assert.equal(hologram.dataset.voice,'listening');
    utterance({confident:true,wake:false,command:'start scanning',ticket:'separate'});await wait(350);assert.equal(sent.length,1);assert.equal(hologram.dataset.voice,'standby');
    // One continuous utterance, no manual approval.
    utterance({confident:true,wake:true,command:'start scanning',ticket:'combined'});await wait(550);assert.equal(sent.length,2);assert.equal(spoken.length,2);
    assert.equal(sent[1].source,'handsfree');assert.equal(hologram.dataset.voice,'standby');
    // Low confidence never dispatches.
    utterance({confident:false,wake:true,command:'start scanning'});await flush();assert.equal(sent.length,2);
    // Reconnection re-arms once and only once.
    sandbox.online=false;sandbox.safeVoice.offline();assert.equal(track.enabled,false);sandbox.online=true;
    sandbox.safeVoice.health({scan_event:{id:0,kind:'idle'}});assert.equal(recorders.filter(r=>r.state==='recording').length,1);
    sandbox.safeVoice.health({scan_event:{id:1,kind:'completed'}});await wait(600);assert.ok(spoken.includes('Scan completed successfully.'));
    sandbox.safeVoice.health({scan_event:{id:1,kind:'completed'}});assert.equal(spoken.filter(x=>x==='Scan completed successfully.').length,1);
    sandbox.safeVoice.stop();assert.equal(track.enabled,false);assert.equal(recorders.filter(r=>r.state==='recording').length,0);
    console.log('PASS: 1 simulated controller scenario (silence, wake styles, TTS pause, recovery, completion deduplication).');
}
run().catch(e=>{console.error(e);process.exitCode=1;});

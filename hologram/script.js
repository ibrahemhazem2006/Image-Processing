const api = new URL(".", location.href).href.replace(/\/$/, "");
const byId = (id) => document.getElementById(id);
const status = byId("status");
const connection = byId("connection");
const transcript = byId("transcript");
const microphone = byId("mic");
const listeningLabel = byId("listening");
const mockEnabled = byId("mock-enabled");
const mockState = byId("mock-state");
const settings = byId("settings");
const hologram = byId("hologram");
const hologramToggle = byId("hologram-toggle");
const audioInput = byId("audio-input");
const conversation = byId("conversation");
const chineseMode = () => byId("speech-language").value === "zh";
const isChinese = text => /[\u3400-\u9fff]/u.test(text);
const voiceLabel = (other, zh) => chineseMode() ? zh : other;
function addConversation(who, text) { const p=document.createElement("p"); p.dir="auto"; p.textContent=(who === "user" ? "You: " : "SafeShare: ")+text; conversation.appendChild(p); conversation.scrollTop=conversation.scrollHeight; }
async function loadAudioInputs() { if (!navigator.mediaDevices?.enumerateDevices) return; try { const devices=await navigator.mediaDevices.enumerateDevices(); const selected=audioInput.value; audioInput.replaceChildren(); devices.filter(d=>d.kind==="audioinput").forEach((d,i)=>{const o=document.createElement("option");o.value=d.deviceId;o.textContent=d.label||`Microphone ${i+1}`;audioInput.appendChild(o);}); if(selected) audioInput.value=selected; } catch {} }

const messages = {
    idle: "I'm ready to help!",
    listening: "I'm listening...",
    recognized: "Command recognized.",
    waiting: "Sending your command to SafeShare AI...",
    processing: "Processing your document...",
    completed: "Your document has been processed successfully.",
    disconnected: "Connection to laptop lost.",
    error: "Something went wrong. Please try again."
};

let currentState = "idle";
let online = false;
let checkingHealth = false;
let activeRequest = null;
let speechSession = null;
let mockActive = false;
let savedTranscript = "";

function showState(state, detail = messages[state]) {
    currentState = state;
    status.dataset.state = state;
    status.textContent = mockActive ? "Development preview · " + detail : detail;
    const listening = state === "listening";
    microphone.setAttribute("aria-pressed", listening);
    microphone.setAttribute("aria-label", listening ? "Stop listening" : "Start listening");
    listeningLabel.textContent = listening ? voiceLabel("Listening…", "正在聆听…") : voiceLabel("Tap to speak", "点击说话");
}

function showConnection() {
    connection.dataset.state = api ? (online ? "online" : "offline") : "unconfigured";
    connection.textContent = api
        ? (online ? "Laptop connected" : "Laptop disconnected")
        : "Laptop not configured";
}

let lastReply = "";
let caption = "";
let captionPages = [];
let captionIndex = 0;

function updateCaption(text) {
    if (text === caption) return;
    caption = text;
    captionPages = text.match(/.{1,65}(?:\s+|$)|.{1,65}/gu) || [];
    captionIndex = 0;
    drawCaption();
}

function drawCaption() {
    const part = captionPages.length ? captionPages[captionIndex++ % captionPages.length] : "";
    document.querySelectorAll(".reflection span").forEach(el => { el.textContent = part; });
}
setInterval(drawCaption, 4500);

async function checkConnection() {
    if (!api || checkingHealth) return;
    checkingHealth = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);

    try {
        const response = await fetch(api + "/health", {
            cache: "no-store",
            signal: controller.signal
        });
        online = response.ok;
        if (online) {
            const data = await response.json();
            const state = data.state;
            const summary = chineseMode() ? (!state.pages ? "请在电脑上打开文件" :
                (state.busy ? "正在扫描" : "当前阶段 " + state.stage + "/4") + " · 页数: " + state.pages + " · 标记区域: " + state.regions) : !state.pages ? "افتح ملف على اللابتوب" :
                (state.busy ? "جاري الفحص" : "المرحلة " + state.stage + " من 4") +
                " · صفحات: " + state.pages + " · مناطق محددة: " + state.regions;
            byId("live-state").textContent = summary;
            updateCaption((data.message ? data.message + " · " : "") + summary);
            window.safeVoice?.health(data);
            if (data.message && !mockActive && !window.safeVoice?.enabled && !activeRequest && data.message !== lastReply) {
                lastReply = data.message;
                showState("completed", data.message);
            }
        }
    } catch {
        online = false;
    } finally {
        clearTimeout(timeout);
        checkingHealth = false;
    }

    showConnection();
    if (mockActive) return;
    if (!online) {
        window.safeVoice?.offline();
        activeRequest?.abort();
        showState("disconnected");
    } else if (currentState === "disconnected" && !window.safeVoice?.enabled) {
        showState("idle");
    }
}

async function sendCommand(command, source = "typed", ticket = null) {
    if (mockActive || activeRequest) return;
    if (!api) {
        showState("error", "Set the laptop API URL in script.js before sending a command.");
        return;
    }

    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort("timeout"), 120000);
    activeRequest = controller;
    showState("waiting");

    try {
        let response = await fetch(api + "/command", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ command, source, ticket }),
            signal: controller.signal
        });
        let result = await response.json().catch(() => null);
        if (result?.status === "confirm" && source !== "handsfree") {
            if (controller.signal.aborted || mockActive) return;
            showState("recognized", result.message);
            const chinese = isChinese(command);
            const approved = window.confirm(chinese ? "确定开始扫描吗？\n\n" + command + "\n\n请核对识别文字，特别是是否包含否定词。" : "هل تريد بدء الفحص؟ / Start scan?\n\n" + command + "\n\nراجع النص، خصوصًا لو فيه نفي. / Check the transcript before confirming.");
            if (!approved || controller.signal.aborted || mockActive) {
                showState("idle", chinese ? "已取消扫描请求，未执行新操作。" : "تم إلغاء طلب الفحص. لم يتم تنفيذ أمر جديد.");
                addConversation("assistant", chinese ? "已取消扫描请求。" : "تم إلغاء طلب الفحص.");
                return;
            }
            response = await fetch(api + "/command", {
                method: "POST", headers: {"Content-Type": "application/json"},
                body: JSON.stringify({command, source, confirmation: result.confirmation}), signal: controller.signal
            });
            result = await response.json().catch(() => null);
        }
        if (controller.signal.aborted) return;
        if (mockActive) return;

        const detail = typeof result?.message === "string" ? result.message
            : typeof result?.detail === "string" ? result.detail : "";

        if (!response.ok || result?.status === "error") {
            showState("error", detail || "The laptop could not process the command (HTTP " + response.status + ").");
            return {status:"error", message:detail};
        } else if (result?.status === "completed") {
            lastReply = detail;
            addConversation("assistant", detail);
            updateCaption(detail);
            showState("completed", detail);
            return result;
        } else if (response.status === 202 || result?.status === "processing") {
            showState("processing");
        } else {
            showState("error", "The laptop returned an unrecognized command response.");
        }
    } catch {
        if (controller.signal.reason === "timeout") {
            showState("error", "The laptop took too long to respond.");
        } else if (!controller.signal.aborted) {
            showState("error", "The command could not reach the laptop.");
            void checkConnection();
        }
    } finally {
        clearTimeout(timeout);
        if (activeRequest === controller) activeRequest = null;
    }
}

function stopSpeech() { window.safeVoice?.stop(); }
window.addEventListener("pagehide", stopSpeech);

byId("command-form").addEventListener("submit", (event) => {
    event.preventDefault();
    if (mockActive || activeRequest) return;

    const command = transcript.value.trim();
    if (!command) {
        showState("error", "Speak or type a command first.");
        transcript.focus();
        return;
    }

    void (async () => {
        const restart = window.safeVoice?.enabled;
        stopSpeech();
        const result = await sendCommand(command);
        await window.safeVoice?.typedReply(result);
        if (restart && !mockActive) void window.safeVoice.start(false);
    })();
});

byId("clear").addEventListener("click", () => {
    stopSpeech();
    activeRequest?.abort();
    activeRequest = null;
    transcript.value = "";
    if (mockActive) mockState.value = "idle";
    showState(!mockActive && api && !online ? "disconnected" : "idle");
});

function previewMockState() {
    const state = mockState.value;
    const sample = "Process the sample document";
    transcript.value = state === "recognized" ? sample : "";

    const detail = state === "recognized" ? "Command recognized: " + sample
        : state === "error" ? "Sample error: the document could not be opened." : messages[state];

    showState(state, detail);
}

mockEnabled.addEventListener("change", () => {
    mockActive = mockEnabled.checked;
    byId("mock-controls").hidden = !mockActive;
    microphone.disabled = mockActive;
    transcript.readOnly = mockActive;
    byId("command-form").querySelector('[type="submit"]').disabled = mockActive;

    if (mockActive) {
        savedTranscript = transcript.value;
        stopSpeech();
        activeRequest?.abort();
        activeRequest = null;
        previewMockState();
    } else {
        transcript.value = savedTranscript;
        showState(api && !online ? "disconnected" : "idle");
    }
});

mockState.addEventListener("change", previewMockState);

const size = byId("size");
const rotation = byId("rotation");
const mirror = byId("mirror");
const cross = hologram.querySelector(".cross");

function updateCalibration() {
    byId("size-value").value = size.value + "%";
    cross.style.setProperty("--image-size", Number(size.value) / 100);
    cross.style.setProperty("--offset", rotation.value + "deg");
    cross.style.setProperty("--mirror", mirror.checked ? "-1" : "1");
}

size.addEventListener("input", updateCalibration);
rotation.addEventListener("change", updateCalibration);
mirror.addEventListener("change", updateCalibration);
updateCalibration();

let hologramFullscreen = false;

function enterHologram() {
    settings.close();
    byId("interface").hidden = true;
    hologram.hidden = false;
    hologramToggle.setAttribute("aria-pressed", "true");
    document.body.classList.add("hologram-active");
    hologram.focus({ preventScroll: true });
    void window.safeVoice?.start(true);

    if (hologram.requestFullscreen) {
        hologram.requestFullscreen().catch(() => { });
    }
}

function exitHologram() {
    if (hologram.hidden) return;
    hologram.hidden = true;
    byId("interface").hidden = false;
    hologramToggle.setAttribute("aria-pressed", "false");
    document.body.classList.remove("hologram-active");

    if (document.fullscreenElement === hologram) {
        document.exitFullscreen().catch(() => { });
    }

    hologramFullscreen = false;
    hologramToggle.focus();
    window.safeVoice?.releaseWakeLock();
}

byId("settings-toggle").addEventListener("click", () => settings.showModal());
byId("preview").addEventListener("click", enterHologram);
hologramToggle.addEventListener("click", enterHologram);
hologram.addEventListener("click", event => { if (!event.target.closest("#voice-init")) exitHologram(); });

document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") exitHologram();
});

document.addEventListener("fullscreenchange", () => {
    if (document.fullscreenElement === hologram) {
        hologramFullscreen = true;
    } else if (hologramFullscreen) {
        exitHologram();
    }
});

showConnection();
loadAudioInputs();
navigator.mediaDevices?.addEventListener?.("devicechange", loadAudioInputs);
if (api) {
    void checkConnection();
    setInterval(checkConnection, 2000);
}

const characterFile = byId("character-file");
const characterStatus = byId("character-status");
let characterUrl;

characterFile.addEventListener("change", () => {
    const file = characterFile.files[0];
    if (!file) return;

    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
        characterStatus.textContent = "اختاري ملف PNG أو JPG أو WebP.";
        return;
    }

    const url = URL.createObjectURL(file);
    const preview = new Image();

    preview.onload = () => {
        if (characterFile.files[0] !== file) {
            URL.revokeObjectURL(url);
            return;
        }

        document.querySelectorAll(".portrait img, .view img").forEach((image) => {
            image.src = url;
        });

        if (characterUrl) URL.revokeObjectURL(characterUrl);
        characterUrl = url;
        characterStatus.textContent = "تم اختيار الصورة. اختاريها مرة تانية بعد إعادة تحميل الصفحة.";
    };

    preview.onerror = () => {
        URL.revokeObjectURL(url);
        if (characterFile.files[0] === file) {
            characterStatus.textContent = "الصورة ما فتحتش. اختاري ملف صورة تاني.";
        }
    };

    preview.src = url;
});
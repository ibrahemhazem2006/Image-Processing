"""Transcribe short microphone recordings on the laptop."""
import io
import os
import threading
import time

_model = None
_lock = threading.Lock()
_beam_size = 5


def prepare_model():
    """Load once and retain the model for the lifetime of this process."""
    global _model
    with _lock:
        return _get_model()


def _get_model():
    global _model
    if _model is None:
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise ValueError("مكتبات الصوت مش متثبتة. ثبّت requirements-voice.txt.") from exc
        try:
            _model = WhisperModel(os.getenv("SAFESHARE_WHISPER_MODEL", "small"),
                                  device="cpu", compute_type="int8")
        except Exception as exc:
            raise ValueError("تعذّر تحميل موديل Whisper. أول استخدام محتاج إنترنت أو مسار موديل محلي في SAFESHARE_WHISPER_MODEL.") from exc
    return _model


def select_beam(size):
    global _beam_size
    if size not in (1, 5):
        raise ValueError("Beam size must be 1 or 5")
    with _lock:
        _beam_size = size


def decode(model, audio, language, beam_size):
    kwargs = dict(language=language, vad_filter=True, beam_size=beam_size)
    kwargs["condition_on_previous_text"] = False
    if language == "mix":
        kwargs.update(language=None, multilingual=True)
    parts, _ = model.transcribe(io.BytesIO(audio), **kwargs)
    return " ".join(part.text.strip() for part in parts).strip()


def transcribe(audio, language):
    if not _lock.acquire(blocking=False):
        raise ValueError("في تسجيل بيتحوّل لنص دلوقتي. جرّب بعد شوية.")
    try:
        model = _get_model()
        started = time.perf_counter()
        try:
            result = decode(model, audio, language, _beam_size)
        except Exception as exc:
            raise ValueError("تعذّرت قراءة التسجيل. جرّب تسجّل جملة تانية.") from exc
        finally:
            print(f"[Voice] Whisper decode: {time.perf_counter()-started:.2f}s (beam={_beam_size})", flush=True)
        if not result:
            raise ValueError("التسجيل وصل بس مفيش كلام واضح. راجع الميكروفون المختار واتكلم أقرب منه.")
        return result
    finally:
        _lock.release()


def transcribe_handsfree(audio, language, phase):
    """Single-pass per utterance; confidence is a rejection heuristic, not proof."""
    if not _lock.acquire(blocking=False):
        raise ValueError("Voice recognizer busy. Try again.")
    started = time.perf_counter()
    try:
        model = _get_model()
        beam = _beam_size  # Wake recordings may contain a complete command; retain accuracy.
        kwargs = dict(language=None if language in ("auto", "mix") else language,
                      beam_size=beam, vad_filter=True, condition_on_previous_text=False,
                      vad_parameters={"min_silence_duration_ms": 400, "speech_pad_ms": 300})
        if language in ("auto", "mix"):
            kwargs["multilingual"] = True
        segments, info = model.transcribe(io.BytesIO(audio), **kwargs)
        parts = list(segments)
        text = " ".join(p.text.strip() for p in parts).strip()
        confident = bool(text and parts and all(
            p.avg_logprob >= -0.85 and p.no_speech_prob <= 0.55 and p.compression_ratio <= 2.4
            for p in parts))
        detected = getattr(info, "language", None)
        probability = getattr(info, "language_probability", None)
        return {"text": text, "confident": confident, "language": detected,
                "language_probability": probability,
                "decode_ms": round((time.perf_counter()-started)*1000)}
    except Exception as exc:
        raise ValueError("Could not recognize speech. Please try again.") from exc
    finally:
        print(f"[Voice] handsfree {phase}: {time.perf_counter()-started:.3f}s", flush=True)
        _lock.release()

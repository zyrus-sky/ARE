import json

try:
    from faster_whisper import WhisperModel
except ImportError:
    WhisperModel = None

def transcribe_audio(file_path: str, model_size: str = "base") -> str:
    """Transcribes an audio file using faster-whisper."""
    if WhisperModel is None:
        return json.dumps({
            "status": "error",
            "message": "faster-whisper not installed. Please install it with `pip install faster-whisper`"
        })
        
    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, info = model.transcribe(file_path, beam_size=5)
        
        transcript = ""
        for segment in segments:
            transcript += f"[{segment.start:.2f}s -> {segment.end:.2f}s] {segment.text}\n"
            
        return json.dumps({
            "status": "success",
            "language": info.language,
            "language_probability": info.language_probability,
            "transcript": transcript
        })
    except Exception as e:
        return json.dumps({
            "status": "error",
            "message": str(e)
        })

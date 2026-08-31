import json
import os

try:
    from pyannote.audio import Pipeline
except ImportError:
    Pipeline = None

def diarize_audio(file_path: str, hf_token: str = None) -> str:
    """Performs speaker diarization on an audio file."""
    if Pipeline is None:
        return json.dumps({
            "status": "error",
            "message": "pyannote.audio not installed. Please install it with `pip install pyannote.audio`"
        })
        
    token = hf_token or os.getenv("HF_TOKEN")
    if not token:
        return json.dumps({
            "status": "error",
            "message": "HuggingFace token required for pyannote.audio models."
        })
        
    try:
        pipeline = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-3.1",
            use_auth_token=token
        )
        diarization = pipeline(file_path)
        
        segments = []
        for turn, _, speaker in diarization.itertracks(yield_label=True):
            segments.append({
                "start": turn.start,
                "end": turn.end,
                "speaker": speaker
            })
            
        return json.dumps({
            "status": "success",
            "segments": segments
        })
    except Exception as e:
        return json.dumps({
            "status": "error",
            "message": str(e)
        })

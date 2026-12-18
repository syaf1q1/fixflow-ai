"""FR-52: clean a voice note or video's sound before it is written down, so a quiet voice or a noisy place still works.

ffmpeg (bundled with the imageio-ffmpeg package, or one on PATH) turns any voice note or video into 16 kHz mono speech:
- the video picture is dropped, only the sound is kept (also makes the upload much smaller);
- low rumble (fans, traffic, aircon) under 150 Hz and hiss over 7 kHz are cut: speech lives in between;
- a light noise reduction, then the loudness is evened out, so a whisper comes out as loud as a normal voice.
Tested on the resident's own recording made 20x quieter, buried in loud noise, and both (see docs/TESTING.md).
If ffmpeg is missing or fails, the original sound is used, exactly as before.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

CLEAN_FILTER = "highpass=f=150,lowpass=f=7000,afftdn=nr=10:nf=-30,loudnorm=I=-16:TP=-1.5:LRA=11"
TIMEOUT_SECONDS = 60


def ffmpeg() -> str | None:
    """The ffmpeg program: the one bundled with imageio-ffmpeg, else one on PATH, else None."""
    try:
        import imageio_ffmpeg  # noqa: PLC0415 - optional package

        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError):
        return shutil.which("ffmpeg")


def clean(audio: bytes, filename: str) -> bytes | None:
    """The cleaned speech as FLAC, or None (no ffmpeg, no sound track, or it failed): then the original is used."""
    program = ffmpeg()
    if program is None or os.getenv("AUDIO_CLEANUP", "on").strip().lower() == "off":
        return None
    suffix = Path(filename).suffix or ".ogg"
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / f"in{suffix}"  # a file, not a pipe: MP4 videos need to be read out of order
        source.write_bytes(audio)
        try:
            result = subprocess.run(
                [program, "-v", "error", "-nostdin", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000",
                 "-af", CLEAN_FILTER, "-f", "flac", "pipe:1"],
                capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            print(f"Warning: audio clean-up skipped ({type(error).__name__}).")
            return None
    if result.returncode != 0 or len(result.stdout) < 1000:  # failed, or no sound track (a silent video)
        return None
    return result.stdout

import re
from pathlib import Path

import torch
import torchaudio

from chatterbox.mtl_tts import ChatterboxMultilingualTTS


# ============================================================
# CONFIGURATION
# ============================================================

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

BASE_DIR = Path(__file__).resolve().parent.parent

CHECKPOINT = BASE_DIR / "t3_nepali_epoch_20.pt"

VOICES_DIR = Path(__file__).resolve().parent / "voices"

CUSTOM_VOICES_DIR = VOICES_DIR / "custom"

# Target maximum character length per chunk (prevents T3 attention drift while keeping full sentences intact)
MAX_CHUNK_CHARS = 280

# Natural breath pause between sentence chunks in seconds
PAUSE_DURATION_SEC = 0.08

# Edge fade duration in seconds to eliminate pops/abrupt cuts
FADE_DURATION_SEC = 0.005


# Make sure custom voice directory exists
CUSTOM_VOICES_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# PRESET VOICES
# ============================================================

VOICES = {
    "voice_01": VOICES_DIR / "voice_01.wav",
    "voice_02": VOICES_DIR / "voice_02.wav",
    "voice_03": VOICES_DIR / "voice_03.wav",
}


# ============================================================
# LOAD CHATTERBOX
# ============================================================

print("Loading Chatterbox...")

model = ChatterboxMultilingualTTS.from_pretrained(
    device=DEVICE
)

print("Base Chatterbox loaded.")


# ============================================================
# LOAD NEPALI CHECKPOINT
# ============================================================

print("Loading Nepali checkpoint...")

if not CHECKPOINT.exists():
    raise FileNotFoundError(
        f"Nepali checkpoint not found: {CHECKPOINT}"
    )


checkpoint = torch.load(
    CHECKPOINT,
    map_location="cpu",
    weights_only=True
)


# ============================================================
# CLEAN CHECKPOINT KEYS
# ============================================================

cleaned_state = {
    k.replace("patched_model.", "")
     .replace("model.", ""): v
    for k, v in checkpoint.items()
}


# ============================================================
# HANDLE VOCABULARY SIZE
# ============================================================

model_vocab_size = model.t3.hp.text_tokens_dict_size

checkpoint_vocab_size = cleaned_state[
    "text_emb.weight"
].shape[0]


print(
    f"Model vocabulary size: {model_vocab_size}"
)

print(
    f"Checkpoint vocabulary size: {checkpoint_vocab_size}"
)


if model_vocab_size != checkpoint_vocab_size:

    print(
        "Vocabulary mismatch detected. "
        "Resizing model vocabulary..."
    )

    model.t3.hp.text_tokens_dict_size = (
        checkpoint_vocab_size
    )

    model.t3.text_emb = torch.nn.Embedding(
        checkpoint_vocab_size,
        model.t3.hp.dim_model
    )


# ============================================================
# LOAD NEPALI WEIGHTS
# ============================================================

missing_keys, unexpected_keys = (
    model.t3.load_state_dict(
        cleaned_state,
        strict=False
    )
)


print(
    f"Missing keys: {len(missing_keys)}"
)

print(
    f"Unexpected keys: {len(unexpected_keys)}"
)


# ============================================================
# MOVE MODEL TO GPU / CPU
# ============================================================

model.t3 = model.t3.to(DEVICE)

model.s3gen.tokenizer = (
    model.s3gen.tokenizer.to(DEVICE)
)

model.ve = model.ve.to(DEVICE)


# ============================================================
# EVALUATION MODE
# ============================================================

model.t3.eval()

model.ve.eval()


print(
    f"Chatterbox Nepali model ready on {DEVICE}!"
)


# ============================================================
# GET VOICE PATH
# ============================================================

def get_voice_path(voice_id: str) -> Path:
    """Find the audio file associated with a voice ID."""

    if voice_id in VOICES:
        voice_path = VOICES[voice_id]
        if voice_path.exists():
            return voice_path
        raise FileNotFoundError(
            f"Preset voice file not found: {voice_path}"
        )

    custom_voice_path = (
        CUSTOM_VOICES_DIR
        / f"{voice_id}.wav"
    )

    if custom_voice_path.exists():
        return custom_voice_path

    raise FileNotFoundError(
        f"Voice '{voice_id}' not found."
    )


# ============================================================
# TEXT CHUNKING LOGIC FOR NEPALI
# ============================================================

def chunk_nepali_text(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """
    Splits long Nepali text into sentence-aware chunks without breaking words.
    
    Order of splitting preference:
    1. Sentence boundaries: Danda '।', double danda '॥', '?', '!', newlines
    2. Secondary boundaries: Comma ',', semicolon ';', dash '-', colon ':'
    3. Word boundaries: Spaces ' '
    """
    text = text.strip()
    if not text:
        return []

    # 1. Primary sentence split
    sentence_pattern = r'([।॥?!\n]+)'
    raw_parts = re.split(sentence_pattern, text)

    sentences = []
    curr = ""
    for part in raw_parts:
        if not part:
            continue
        curr += part
        if re.search(r'[।॥?!\n]', part):
            s = curr.strip()
            if s:
                sentences.append(s)
            curr = ""
    if curr.strip():
        sentences.append(curr.strip())

    # 2. Sub-split any sentences exceeding max_chars at secondary punctuation
    sub_chunks = []
    for sentence in sentences:
        if len(sentence) <= max_chars:
            sub_chunks.append(sentence)
        else:
            sec_parts = re.split(r'([,;,—\-]\s*)', sentence)
            sec_sub = ""
            for sp in sec_parts:
                if not sp:
                    continue
                if len(sec_sub) + len(sp) <= max_chars:
                    sec_sub += sp
                else:
                    if sec_sub.strip():
                        sub_chunks.append(sec_sub.strip())
                    sec_sub = sp
            if sec_sub.strip():
                sub_chunks.append(sec_sub.strip())

    # 3. Word boundary split for any remaining over-length chunks
    final_raw_chunks = []
    for chunk in sub_chunks:
        if len(chunk) <= max_chars:
            final_raw_chunks.append(chunk)
        else:
            words = chunk.split()
            w_sub = ""
            for w in words:
                if len(w_sub) + len(w) + 1 <= max_chars:
                    w_sub = f"{w_sub} {w}".strip()
                else:
                    if w_sub:
                        final_raw_chunks.append(w_sub)
                    w_sub = w
            if w_sub:
                final_raw_chunks.append(w_sub)

    # 4. Group short consecutive sentences up to max_chars
    grouped_chunks = []
    buffer = ""
    for chunk in final_raw_chunks:
        if not buffer:
            buffer = chunk
        elif len(buffer) + 1 + len(chunk) <= max_chars:
            buffer = f"{buffer} {chunk}"
        else:
            grouped_chunks.append(buffer)
            buffer = chunk
    if buffer:
        grouped_chunks.append(buffer)

    return grouped_chunks


# ============================================================
# GENERATE SPEECH (WITH AUTOMATIC LONG-TEXT CHUNKING)
# ============================================================

def generate_speech(
    text: str,
    output_path: Path,
    voice_id: str
) -> Path:
    """
    Generate Nepali speech using a selected voice. Automatically chunks long text
    into sentence-aware units to ensure clean, high-fidelity audio synthesis.
    """

    if not text or not text.strip():
        raise ValueError("Text cannot be empty.")

    text = text.strip()

    reference_audio = get_voice_path(voice_id)

    if not reference_audio.exists():
        raise FileNotFoundError(
            f"Voice file not found: {reference_audio}"
        )

    # 1. Chunk text into safe sentence units
    chunks = chunk_nepali_text(text, max_chars=MAX_CHUNK_CHARS)

    print(
        f"Generating speech for voice '{voice_id}' "
        f"({len(chunks)} chunk(s), {len(text)} total chars)"
    )

    if DEVICE == "cuda":
        torch.cuda.empty_cache()

    # 2. Encode voice conditionals ONCE for all chunks
    try:
        model.prepare_conditionals(str(reference_audio), exaggeration=0.5)
    except Exception as e:
        if DEVICE == "cuda":
            torch.cuda.empty_cache()
        raise RuntimeError(f"Failed to prepare voice reference embedding: {e}") from e

    # 3. Synthesize audio for each chunk
    raw_segments: list[torch.Tensor] = []

    for idx, chunk in enumerate(chunks, 1):
        print(f"Synthesizing chunk {idx}/{len(chunks)}: '{chunk}'")
        try:
            with torch.inference_mode():
                wav = model.generate(
                    text=chunk,
                    language_id="ne",
                    exaggeration=0.5,
                    temperature=0.8,
                    repetition_penalty=1.2,
                    top_p=0.95,
                )

            # Ensure 2D tensor of shape [1, num_samples]
            wav_cpu = wav.cpu()
            if wav_cpu.dim() == 1:
                wav_cpu = wav_cpu.unsqueeze(0)
            elif wav_cpu.dim() == 3:
                wav_cpu = wav_cpu.squeeze(0)

            raw_segments.append(wav_cpu)

        except Exception as e:
            print(f"TTS generation error on chunk {idx}/{len(chunks)}: {e}")
            raise RuntimeError(
                f"Speech synthesis failed on chunk {idx}/{len(chunks)}: '{chunk}' - Error: {e}"
            ) from e

    # 4. Smoothly concatenate audio with micro fade-in/fade-out & natural 80ms pause
    sr = model.sr
    fade_samples = int(sr * FADE_DURATION_SEC)
    pause_samples = int(sr * PAUSE_DURATION_SEC)

    fade_in = torch.linspace(0.0, 1.0, fade_samples).unsqueeze(0)
    fade_out = torch.linspace(1.0, 0.0, fade_samples).unsqueeze(0)
    pause = torch.zeros((1, pause_samples), dtype=torch.float32)

    processed_segments: list[torch.Tensor] = []
    num_chunks = len(raw_segments)

    for i, segment in enumerate(raw_segments):
        c = segment.clone()
        samples = c.shape[-1]

        # Apply micro fade-in to chunk start (except first chunk)
        if i > 0 and samples >= fade_samples:
            c[:, :fade_samples] *= fade_in

        # Apply micro fade-out to chunk end (except last chunk)
        if i < num_chunks - 1 and samples >= fade_samples:
            c[:, -fade_samples:] *= fade_out

        processed_segments.append(c)

        # Append short natural pause (80ms) between chunks
        if i < num_chunks - 1:
            processed_segments.append(pause)

    final_wav = torch.cat(processed_segments, dim=-1)

    # 5. Ensure output directory exists and save final WAV
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    torchaudio.save(
        str(output_path),
        final_wav,
        model.sr
    )

    if DEVICE == "cuda":
        torch.cuda.empty_cache()

    print(f"Speech generated successfully: {output_path} (Sample rate: {model.sr} Hz)")
    return output_path

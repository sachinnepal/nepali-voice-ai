"""Multi-tenant API for preset and consented cloned voices.

Run with ``uvicorn main:app --host 0.0.0.0 --port 8000`` from this folder.
The actual synthesis model lives in :mod:`tts_service`; this module owns the
platform concerns around access, voice records, and customer API keys.
"""

from __future__ import annotations

import hashlib
import time
import wave
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from typing import Annotated, Any
import uuid

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Security, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import APIKeyHeader
from fastapi.staticfiles import StaticFiles
from google import genai
from pydantic import BaseModel, Field

from tts_service import VOICES, generate_speech


load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "outputs"
CUSTOM_VOICES_DIR = BASE_DIR / "voices" / "custom"
VOICES_FILE = BASE_DIR / "voices" / "voices.json"
API_KEYS_FILE = BASE_DIR / "data" / "api_keys.json"
USERS_FILE = BASE_DIR / "data" / "users.json"
STATIC_DIR = BASE_DIR / "static"

MASTER_API_KEY = os.getenv("API_KEY")
if not MASTER_API_KEY:
    raise RuntimeError("API_KEY is not configured. Create .env with API_KEY=...")

MAX_REFERENCE_AUDIO_BYTES = 20 * 1024 * 1024
MAX_TEXT_CHARS = 5_000
CONSENT_VERSION = "2026-09-voice-cloning-v1"
ALLOWED_AUDIO_TYPES = {"audio/wav", "audio/x-wav", "audio/wave", "application/octet-stream"}

for directory in (OUTPUT_DIR, CUSTOM_VOICES_DIR, API_KEYS_FILE.parent, STATIC_DIR):
    directory.mkdir(parents=True, exist_ok=True)
if not VOICES_FILE.exists():
    VOICES_FILE.write_text("[]", encoding="utf-8")
if not API_KEYS_FILE.exists():
    API_KEYS_FILE.write_text("[]", encoding="utf-8")
if not USERS_FILE.exists():
    USERS_FILE.write_text("[]", encoding="utf-8")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_json(path: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError):
        return []


def save_json(path: Path, records: list[dict[str, Any]]) -> None:
    """Atomically replace a small local data file, so a partial write is never read."""
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def load_voices() -> list[dict[str, Any]]:
    return load_json(VOICES_FILE)


def save_voices(voices: list[dict[str, Any]]) -> None:
    save_json(VOICES_FILE, voices)


def load_users() -> list[dict[str, Any]]:
    return load_json(USERS_FILE)


def save_users(users: list[dict[str, Any]]) -> None:
    save_json(USERS_FILE, users)


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    if not salt:
        salt = secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hashed, salt


def key_hash(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def public_voice(voice: dict[str, Any]) -> dict[str, Any]:
    """Never expose local filenames or ownership metadata in the public API."""
    return {
        "id": voice["voice_id"],
        "name": voice["name"],
        "type": voice["type"],
        "created_at": voice.get("created_at"),
    }


api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


class AuthenticatedKey(BaseModel):
    id: str
    name: str
    is_master: bool = False
    plan_id: str = "starter"
    allowed_origins: list[str] = Field(default_factory=list)
    total_chars: int = 0
    total_requests: int = 0
    char_quota: int | None = None


def origin_is_allowed(request: Request, allowed_origins: list[str]) -> bool:
    """If empty or contains '*', allow all origins; otherwise check origin."""
    origin = request.headers.get("origin")
    if not origin or not allowed_origins or "*" in allowed_origins:
        return True
    return origin in allowed_origins


RATE_LIMIT_REQUESTS = 30  # 30 requests per minute
RATE_LIMIT_WINDOW_SECONDS = 60
_request_timestamps: dict[str, list[float]] = {}


def check_rate_limit(key_id: str) -> None:
    if key_id == "master":
        return
    now = time.time()
    timestamps = _request_timestamps.get(key_id, [])
    valid_timestamps = [t for t in timestamps if now - t < RATE_LIMIT_WINDOW_SECONDS]
    if len(valid_timestamps) >= RATE_LIMIT_REQUESTS:
        retry_after = int(RATE_LIMIT_WINDOW_SECONDS - (now - valid_timestamps[0]))
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded (30 requests/min). Please wait {max(1, retry_after)} seconds before trying again.",
        )
    valid_timestamps.append(now)
    _request_timestamps[key_id] = valid_timestamps


def verify_api_key(
    request: Request,
    supplied_key: Annotated[str | None, Security(api_key_header)],
) -> AuthenticatedKey:
    if not supplied_key:
        raise HTTPException(status_code=401, detail="Invalid or missing API key")

    if secrets.compare_digest(supplied_key, MASTER_API_KEY):
        return AuthenticatedKey(id="master", name="Platform administrator", is_master=True, char_quota=None)

    supplied_hash = key_hash(supplied_key)
    for record in load_json(API_KEYS_FILE):
        if record.get("revoked_at") is None and secrets.compare_digest(record.get("key_hash", ""), supplied_hash):
            allowed_origins = record.get("allowed_origins", [])
            if not origin_is_allowed(request, allowed_origins):
                raise HTTPException(status_code=403, detail="This API key is not allowed from this website origin")
            check_rate_limit(record["id"])
            return AuthenticatedKey(
                id=record["id"],
                name=record["name"],
                plan_id=record.get("plan_id", "starter"),
                allowed_origins=allowed_origins,
                total_chars=record.get("total_chars", 0),
                total_requests=record.get("total_requests", 0),
                char_quota=record.get("char_quota", 500),
            )

    raise HTTPException(status_code=401, detail="Invalid or missing API key")


def track_key_usage(key_id: str, char_count: int) -> None:
    """Increment key usage counts and update last_used_at timestamp."""
    if key_id == "master":
        return
    records = load_json(API_KEYS_FILE)
    for record in records:
        if record.get("id") == key_id:
            record["total_chars"] = record.get("total_chars", 0) + char_count
            record["total_requests"] = record.get("total_requests", 0) + 1
            record["last_used_at"] = utc_now()
            break
    save_json(API_KEYS_FILE, records)


def require_admin(auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]) -> AuthenticatedKey:
    if not auth.is_master:
        raise HTTPException(status_code=403, detail="Administrator API key required")
    return auth


def require_owned_voice(voice_id: str, auth: AuthenticatedKey) -> dict[str, Any] | None:
    """Return metadata for a valid custom voice; presets are returned as None."""
    if voice_id in VOICES:
        if not VOICES[voice_id].exists():
            raise HTTPException(status_code=404, detail="Preset voice file not found")
        return None

    for voice in load_voices():
        if voice.get("voice_id") == voice_id:
            if not auth.is_master and voice.get("owner_key_id") not in (None, auth.id):
                raise HTTPException(status_code=404, detail="Voice not found")
            if not (CUSTOM_VOICES_DIR / f"{voice_id}.wav").exists():
                raise HTTPException(status_code=404, detail="Voice audio is unavailable")
            return voice
    raise HTTPException(status_code=404, detail="Voice not found")


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    voice_id: str = Field(min_length=1, max_length=80)


class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str


class ChatSupportRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)
    voice_id: str = Field(min_length=1, max_length=80)
    history: list[ChatMessage] = Field(default_factory=list, max_length=50)
    gemini_api_key: str | None = Field(default=None)


class ChatSupportResponse(BaseModel):
    user_text: str
    response_text: str
    audio_url: str
    voice_id: str
    history: list[ChatMessage]


def query_gemini(user_text: str, history: list[ChatMessage], api_key: str | None = None) -> str:
    effective_key = api_key or os.getenv("GEMINI_API_KEY")
    if not effective_key:
        raise HTTPException(
            status_code=400,
            detail="Gemini API Key is required. Set GEMINI_API_KEY in .env or pass gemini_api_key in request body.",
        )
    client = genai.Client(api_key=effective_key)

    conversation = ""
    for msg in history:
        r = "Customer" if msg.role == "user" else "Agent"
        conversation += f"{r}: {msg.content}\n"
    conversation += f"Customer: {user_text}\n"

    prompt = f"""
You are a professional Nepali customer service agent.
You are having an ongoing conversation with a customer.
Remember the previous conversation and answer the customer's latest question consistently.

Rules:
- Respond naturally in fluent Nepali.
- Be polite, helpful, and professional.
- Keep the response short (2 to 4 sentences max) so it can be comfortably spoken aloud.
- Do not explain your reasoning or internal thought process.
- Do not state that you are an AI.
- Do not use unnecessary English words.

Conversation so far:
{conversation}

Agent:
"""
    candidate_models = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash-latest", "gemini-3.1-flash-lite"]
    last_error = None
    for model_name in candidate_models:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
            )
            if response and response.text:
                return response.text.strip()
        except Exception as error:
            last_error = error

    raise HTTPException(
        status_code=502, detail=f"Gemini AI response generation failed: {last_error}"
    )


class CreateAPIKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    allowed_origins: list[str] = Field(default_factory=list, max_length=20)
    char_quota: int = Field(default=100_000, ge=1_000, le=10_000_000)


class APIKeyCreated(BaseModel):
    id: str
    name: str
    key: str
    allowed_origins: list[str]
    char_quota: int
    created_at: str


cors_origins = [item.strip() for item in os.getenv("CORS_ALLOWED_ORIGINS", "").split(",") if item.strip()]

app = FastAPI(
    title="Nepali Voice Platform API",
    description=(
        "Consent-first Nepali text-to-speech API. Use preset voices or reference-audio "
        "voice cloning for voices you are authorized to use."
    ),
    version="2.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["X-API-Key", "Content-Type"],
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def landing_page() -> FileResponse:
    """The public landing page."""
    return FileResponse(STATIC_DIR / "landing.html")


@app.get("/auth", include_in_schema=False)
def auth_page() -> FileResponse:
    """The authentication page."""
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/v1/me")
def get_account_info(auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]) -> dict[str, Any]:
    """Get status and usage quotas for the active API key."""
    remaining = (
        None if auth.is_master or auth.char_quota is None
        else max(0, auth.char_quota - auth.total_chars)
    )
    return {
        "id": auth.id,
        "name": auth.name,
        "is_master": auth.is_master,
        "plan_id": auth.plan_id,
        "total_chars": auth.total_chars,
        "total_requests": auth.total_requests,
        "char_quota": auth.char_quota,
        "remaining_chars": remaining,
    }


@app.get("/v1/voices")
def get_voices(auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]) -> dict[str, list[dict[str, Any]]]:
    presets = [
        {"id": voice_id, "name": voice_id.replace("_", " ").title(), "type": "preset", "created_at": None}
        for voice_id, voice_path in VOICES.items()
        if voice_path.exists()
    ]
    custom = [
        public_voice(voice)
        for voice in load_voices()
        if (auth.is_master or voice.get("owner_key_id") in (None, auth.id))
        and (CUSTOM_VOICES_DIR / f"{voice.get('voice_id')}.wav").exists()
    ]
    return {"voices": presets + custom}


@app.post("/v1/voices", status_code=201)
async def upload_voice(
    auth: Annotated[AuthenticatedKey, Depends(verify_api_key)],
    voice: Annotated[UploadFile, File(description="A WAV recording of the consenting speaker")],
    name: Annotated[str, Form(min_length=1, max_length=80)],
    consent: Annotated[bool, Form(description="Must be true: you have the speaker's permission")],
    consent_text: Annotated[str, Form(min_length=10, max_length=1_000)],
) -> dict[str, Any]:
    """Create a clone from a WAV reference after the caller attests to speaker consent."""
    if not consent:
        raise HTTPException(status_code=422, detail="Explicit speaker consent is required to clone a voice")
    if not voice.filename or not voice.filename.lower().endswith(".wav"):
        raise HTTPException(status_code=400, detail="Only WAV files are supported")
    if voice.content_type and voice.content_type not in ALLOWED_AUDIO_TYPES:
        raise HTTPException(status_code=400, detail="Invalid audio file type")

    voice_id = f"voice_{uuid.uuid4().hex[:12]}"
    voice_path = CUSTOM_VOICES_DIR / f"{voice_id}.wav"
    bytes_written = 0
    try:
        with voice_path.open("wb") as destination:
            while chunk := await voice.read(1024 * 1024):
                bytes_written += len(chunk)
                if bytes_written > MAX_REFERENCE_AUDIO_BYTES:
                    raise HTTPException(status_code=413, detail="Reference audio must be 20 MB or smaller")
                destination.write(chunk)
        # Verify valid WAV format and duration using standard wave module
        try:
            with wave.open(str(voice_path), "rb") as wf:
                duration = wf.getnframes() / float(wf.getframerate())
                if duration < 1.0 or duration > 120.0:
                    raise HTTPException(
                        status_code=400,
                        detail="Reference audio duration must be between 1 and 120 seconds"
                    )
        except wave.Error as wave_err:
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid WAV audio file") from wave_err

    except HTTPException:
        voice_path.unlink(missing_ok=True)
        raise
    except OSError as error:
        voice_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail="Failed to save voice recording") from error
    finally:
        await voice.close()

    metadata = {
        "voice_id": voice_id,
        "name": name.strip(),
        "type": "custom",
        "owner_key_id": auth.id,
        "created_at": utc_now(),
        "consent": {
            "attested": True,
            "attestation": consent_text.strip(),
            "version": CONSENT_VERSION,
            "recorded_at": utc_now(),
        },
    }
    voices = load_voices()
    voices.append(metadata)
    save_voices(voices)
    return {"message": "Voice clone created", "voice": public_voice(metadata)}


@app.delete("/v1/voices/{voice_id}")
def delete_voice(voice_id: str, auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]) -> dict[str, str]:
    if voice_id in VOICES:
        raise HTTPException(status_code=400, detail="Preset voices cannot be deleted")
    require_owned_voice(voice_id, auth)
    (CUSTOM_VOICES_DIR / f"{voice_id}.wav").unlink(missing_ok=True)
    save_voices([voice for voice in load_voices() if voice.get("voice_id") != voice_id])
    return {"message": "Voice deleted", "voice_id": voice_id}


@app.get("/v1/outputs/{filename}")
def get_output_audio(filename: str) -> FileResponse:
    target_file = OUTPUT_DIR / filename
    if not target_file.exists() or not filename.endswith(".wav"):
        raise HTTPException(status_code=404, detail="Audio output not found")
    return FileResponse(target_file, media_type="audio/wav", filename="speech.wav")


@app.post("/v1/chat-support", response_model=ChatSupportResponse)
def chat_support_service(
    request: ChatSupportRequest, auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]
) -> ChatSupportResponse:
    """
    AI Customer Support endpoint:
    1. Query Gemini LLM with Nepali customer service prompt.
    2. Generate spoken Nepali audio response using selected preset/cloned voice.
    3. Return AI text response, playable audio URL, and updated context history.
    """
    require_owned_voice(request.voice_id.strip(), auth)

    # 1. Query Gemini LLM
    answer_text = query_gemini(request.text, request.history, request.gemini_api_key)

    char_count = len(answer_text)
    if not auth.is_master and auth.char_quota is not None:
        if auth.total_chars + char_count > auth.char_quota:
            raise HTTPException(
                status_code=429,
                detail=f"Character quota exceeded. ({auth.total_chars}/{auth.char_quota} chars used)",
            )

    # 2. Synthesize spoken Nepali audio
    file_id = f"{uuid.uuid4().hex}.wav"
    output_file = OUTPUT_DIR / file_id
    try:
        generate_speech(text=answer_text, output_path=output_file, voice_id=request.voice_id.strip())
    except Exception as error:
        print(f"Chat Support TTS Error: {error}")
        raise HTTPException(status_code=500, detail="Speech synthesis for customer response failed") from error

    track_key_usage(auth.id, char_count)

    # 3. Update conversation history
    updated_history = list(request.history)
    updated_history.append(ChatMessage(role="user", content=request.text))
    updated_history.append(ChatMessage(role="assistant", content=answer_text))

    return ChatSupportResponse(
        user_text=request.text,
        response_text=answer_text,
        audio_url=f"/v1/outputs/{file_id}",
        voice_id=request.voice_id.strip(),
        history=updated_history,
    )


@app.post("/v1/tts")
def text_to_speech(
    request: TTSRequest, auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]
) -> FileResponse:
    require_owned_voice(request.voice_id.strip(), auth)
    
    char_count = len(request.text.strip())
    if not auth.is_master and auth.char_quota is not None:
        if auth.total_chars + char_count > auth.char_quota:
            raise HTTPException(
                status_code=429,
                detail=f"Character quota exceeded. ({auth.total_chars}/{auth.char_quota} chars used)",
            )

    output_file = OUTPUT_DIR / f"{uuid.uuid4().hex}.wav"
    try:
        generate_speech(text=request.text, output_path=output_file, voice_id=request.voice_id.strip())
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except Exception as error:
        print(f"TTS ERROR: {error}")
        raise HTTPException(status_code=500, detail="Speech generation failed") from error

    track_key_usage(auth.id, char_count)
    return FileResponse(output_file, media_type="audio/wav", filename="speech.wav")


@app.post("/v1/admin/api-keys", response_model=APIKeyCreated, status_code=201)
def create_api_key(
    request: CreateAPIKeyRequest, _: Annotated[AuthenticatedKey, Depends(require_admin)]
) -> APIKeyCreated:
    """Issue a customer key. The plaintext key is shown exactly once in this response."""
    raw_key = f"nv_live_{secrets.token_urlsafe(32)}"
    record = {
        "id": f"key_{uuid.uuid4().hex[:12]}",
        "name": request.name.strip(),
        "key_hash": key_hash(raw_key),
        "allowed_origins": request.allowed_origins,
        "char_quota": request.char_quota,
        "total_chars": 0,
        "total_requests": 0,
        "created_at": utc_now(),
        "revoked_at": None,
    }
    records = load_json(API_KEYS_FILE)
    records.append(record)
    save_json(API_KEYS_FILE, records)
    return APIKeyCreated(key=raw_key, **{field: record[field] for field in ("id", "name", "allowed_origins", "char_quota", "created_at")})


@app.get("/v1/admin/api-keys")
def list_api_keys(_: Annotated[AuthenticatedKey, Depends(require_admin)]) -> dict[str, list[dict[str, Any]]]:
    records = load_json(API_KEYS_FILE)
    return {
        "api_keys": [
            {field: record.get(field) for field in ("id", "name", "allowed_origins", "char_quota", "total_chars", "total_requests", "created_at", "revoked_at", "last_used_at")}
            for record in records
        ]
    }


@app.delete("/v1/admin/api-keys/{key_id}")
def revoke_api_key(key_id: str, _: Annotated[AuthenticatedKey, Depends(require_admin)]) -> dict[str, str]:
    records = load_json(API_KEYS_FILE)
    for record in records:
        if record.get("id") == key_id:
            if record.get("revoked_at") is None:
                record["revoked_at"] = utc_now()
                save_json(API_KEYS_FILE, records)
            return {"message": "API key revoked", "key_id": key_id}
    raise HTTPException(status_code=404, detail="API key not found")


class UserRegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=100)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=6, max_length=100)


class UserLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=1, max_length=100)


@app.post("/v1/auth/register", status_code=201)
def register_user(request: UserRegisterRequest) -> dict[str, Any]:
    email = request.email.strip().lower()
    users = load_users()
    if any(u.get("email") == email for u in users):
        raise HTTPException(status_code=400, detail="User with this email already exists")

    user_id = f"usr_{uuid.uuid4().hex[:12]}"
    pass_hash, salt = hash_password(request.password)

    raw_key = f"nv_live_{secrets.token_urlsafe(32)}"
    key_record = {
        "id": f"key_{uuid.uuid4().hex[:12]}",
        "name": f"{request.name.strip()}'s Key",
        "key_hash": key_hash(raw_key),
        "owner_user_id": user_id,
        "allowed_origins": [],
        "char_quota": 500,
        "total_chars": 0,
        "total_requests": 0,
        "created_at": utc_now(),
        "revoked_at": None,
    }
    api_keys = load_json(API_KEYS_FILE)
    api_keys.append(key_record)
    save_json(API_KEYS_FILE, api_keys)

    user_record = {
        "id": user_id,
        "email": email,
        "name": request.name.strip(),
        "password_hash": pass_hash,
        "salt": salt,
        "api_key_id": key_record["id"],
        "raw_api_key": raw_key,
        "created_at": utc_now(),
    }
    users.append(user_record)
    save_users(users)

    return {
        "message": "Registration successful",
        "user": {"id": user_id, "email": email, "name": request.name.strip()},
        "api_key": raw_key,
    }


@app.post("/v1/auth/login")
def login_user(request: UserLoginRequest) -> dict[str, Any]:
    email = request.email.strip().lower()
    users = load_users()
    user = next((u for u in users if u.get("email") == email), None)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    expected_hash, _ = hash_password(request.password, user["salt"])
    if not secrets.compare_digest(expected_hash, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    api_keys = load_json(API_KEYS_FILE)
    user_key = next((k for k in api_keys if k.get("id") == user.get("api_key_id") and k.get("revoked_at") is None), None)

    raw_key = user.get("raw_api_key")
    if not user_key or not raw_key:
        raw_key = f"nv_live_{secrets.token_urlsafe(32)}"
        new_key_record = {
            "id": f"key_{uuid.uuid4().hex[:12]}",
            "name": f"{user['name']}'s Key",
            "key_hash": key_hash(raw_key),
            "owner_user_id": user["id"],
            "allowed_origins": [],
            "char_quota": 500,
            "total_chars": 0,
            "total_requests": 0,
            "created_at": utc_now(),
            "revoked_at": None,
        }
        api_keys.append(new_key_record)
        save_json(API_KEYS_FILE, api_keys)
        user["api_key_id"] = new_key_record["id"]
        user["raw_api_key"] = raw_key
        save_users(users)

    return {
        "message": "Login successful",
        "user": {"id": user["id"], "email": user["email"], "name": user["name"]},
        "api_key": raw_key,
    }


class UpgradeQuotaRequest(BaseModel):
    plan_id: str | None = None
    topup_chars: int | None = None


@app.get("/v1/billing/packages")
def get_billing_packages() -> dict[str, Any]:
    return {
        "plans": [
            {
                "id": "starter",
                "name": "Starter",
                "price": "$0",
                "char_quota": 500,
                "rate_limit": "30 req/min",
                "features": ["500 Characters", "Standard Preset Voices", "Voice Cloning"],
            },
            {
                "id": "pro",
                "name": "Pro Studio",
                "price": "$19/mo",
                "char_quota": 500_000,
                "rate_limit": "60 req/min",
                "features": ["500k Characters", "Priority Synthesis", "Unlimited Voice Cloning"],
            },
            {
                "id": "business",
                "name": "Enterprise",
                "price": "$49/mo",
                "char_quota": 2_500_000,
                "rate_limit": "300 req/min",
                "features": ["2.5 Million Chars", "Dedicated Support", "Custom Model Finetuning"],
            },
        ],
        "topups": [
            {"id": "topup_100k", "name": "+100,000 Chars", "price": "$5", "chars": 100_000},
            {"id": "topup_500k", "name": "+500,000 Chars", "price": "$20", "chars": 500_000},
        ],
    }


@app.post("/v1/billing/upgrade")
def upgrade_quota(
    request: UpgradeQuotaRequest, auth: Annotated[AuthenticatedKey, Depends(verify_api_key)]
) -> dict[str, Any]:
    if auth.is_master:
        return {"message": "Master key has unlimited quota", "char_quota": None}

    records = load_json(API_KEYS_FILE)
    target_key = next((k for k in records if k.get("id") == auth.id), None)
    if not target_key:
        raise HTTPException(status_code=404, detail="API key record not found")

    new_quota = target_key.get("char_quota", 500)

    if request.plan_id == "pro":
        new_quota = max(new_quota, 500_000)
        target_key["plan_id"] = "pro"
    elif request.plan_id == "business":
        new_quota = max(new_quota, 2_500_000)
        target_key["plan_id"] = "business"
    elif request.plan_id == "starter":
        new_quota = max(new_quota, 500)
        target_key["plan_id"] = "starter"

    if request.topup_chars:
        new_quota += request.topup_chars

    target_key["char_quota"] = new_quota
    save_json(API_KEYS_FILE, records)

    return {
        "message": "Quota upgraded successfully!",
        "char_quota": new_quota,
        "remaining_chars": max(0, new_quota - target_key.get("total_chars", 0)),
    }


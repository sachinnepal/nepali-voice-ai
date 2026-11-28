# Nepali Voice Platform API

This is the API layer for a text-to-speech SaaS built on the Nepali Chatterbox model. Customers can select a preset voice or create a private reference-audio clone, then generate WAV audio from their own site.

Voice cloning must only be used for the speaker's own voice or a voice for which the customer has documented permission. The clone endpoint requires a consent attestation and records it with the voice.

## Start locally

```bash
cd voice_api
cp .env.example .env
# set a long API_KEY in .env
PYTHONPATH=../chatterbox-nepali/src uvicorn main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000` for the local dashboard, or `http://localhost:8000/docs` for the interactive API specification. Paste the platform `API_KEY` from `.env` into the dashboard to manage local keys and voices. The dashboard retains that key only for the current browser tab; do not expose this admin dashboard publicly.

## Platform workflow

1. The platform owner uses the admin key in `.env` to create a customer API key with a character quota.
2. A customer calls `GET /v1/me` to inspect key status, character usage, and quota limits.
3. A customer calls `GET /v1/voices` to select a preset, or uploads a WAV reference to `POST /v1/voices` with a consent attestation.
4. The customer's website sends text and `voice_id` to `POST /v1/tts`; the response is a WAV file, and character quota is updated.

Customer keys can access only their own cloned voices and the platform's preset voices. Keys are stored as hashes and can be revoked. The plaintext customer key is returned only once at creation time.

## Create a customer key (platform admin)

```bash
curl -X POST http://localhost:8000/v1/admin/api-keys \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"name":"Acme website","char_quota":100000,"allowed_origins":["https://acme.example"]}'
```

Save the returned `key` in the customer's server-side environment variables. Do not place it in browser JavaScript, where visitors could steal it.

## Check account usage and quotas

```bash
curl -X GET http://localhost:8000/v1/me \
  -H "X-API-Key: $CUSTOMER_KEY"
```

## Clone a voice

```bash
curl -X POST http://localhost:8000/v1/voices \
  -H "X-API-Key: $CUSTOMER_KEY" \
  -F 'name=My approved narrator' \
  -F 'consent=true' \
  -F 'consent_text=I confirm I own this voice or have the speaker’s written permission.' \
  -F 'voice=@reference.wav;type=audio/wav'
```

Only valid WAV files (1 to 120 seconds, up to 20 MB) are accepted. Keep the resulting `voice.id`.

## Delete a custom voice clone

```bash
curl -X DELETE http://localhost:8000/v1/voices/$VOICE_ID \
  -H "X-API-Key: $CUSTOMER_KEY"
```

## Generate speech from a website backend

```js
const response = await fetch("https://api.your-domain.com/v1/tts", {
  method: "POST",
  headers: {
    "Content-Type": "application/json",
    "X-API-Key": process.env.NEPALI_VOICE_API_KEY,
  },
  body: JSON.stringify({ text: "नमस्ते संसार", voice_id: "voice_01" }),
});
if (!response.ok) throw new Error(await response.text());
const audio = Buffer.from(await response.arrayBuffer());
// Return `audio` from your site's own protected endpoint or store it in object storage.
```

For a production launch, move the JSON data and WAV files to a database and private object storage, run synthesis through a job queue, add customer login/billing/rate limits, and set a retention/deletion policy.

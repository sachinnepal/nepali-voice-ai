import json
import os
import subprocess

import torch
import torchaudio
from google import genai
from chatterbox.mtl_tts import ChatterboxMultilingualTTS


# ============================================================
# CONFIG
# ============================================================

DEVICE = "cuda" if torch.cuda.is_available() else "cpu"

CHECKPOINT = "/home/cyrus/nepali-chatterbox/t3_nepali_epoch_20.pt"

REFERENCE_AUDIO = (
    "/home/cyrus/nepali-chatterbox/"
    "chatterbox-nepali/samples/my_reference.wav"
)

HISTORY_FILE = "chat_history.json"
OUTPUT_FILE = "customer_response.wav"


# ============================================================
# GEMINI
# ============================================================

client = genai.Client()


# ============================================================
# CHAT HISTORY
# ============================================================

def load_history():

    if os.path.exists(HISTORY_FILE):

        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)

    return []


def save_history(history):

    with open(
        HISTORY_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            history,
            f,
            ensure_ascii=False,
            indent=2
        )


chat_history = load_history()


# ============================================================
# GEMINI RESPONSE
# ============================================================

def ask_gemini(question):

    conversation = ""

    for message in chat_history:

        role = message["role"]
        content = message["content"]

        if role == "user":
            conversation += f"Customer: {content}\n"

        elif role == "assistant":
            conversation += f"Agent: {content}\n"

    conversation += f"Customer: {question}\n"

    prompt = f"""
You are a professional Nepali customer service agent.

You are having an ongoing conversation with a customer.

Remember the previous conversation and answer the customer's
latest question consistently.

Rules:
- Respond naturally in Nepali.
- Be polite and professional.
- Keep the response suitable for spoken conversation.
- Keep it reasonably short.
- Do not explain your reasoning.
- Do not say that you are an AI.
- Do not use unnecessary English.

Conversation so far:

{conversation}

Agent:
"""

    try:
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt
        )
    except Exception:
        response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=prompt
        )

    return response.text.strip()


# ============================================================
# CHATTERBOX
# ============================================================

print(f"Using device: {DEVICE}")

print("Loading Chatterbox...")

model = ChatterboxMultilingualTTS.from_pretrained(
    DEVICE
)

print("Loading Nepali checkpoint...")

checkpoint = torch.load(
    CHECKPOINT,
    map_location="cpu",
    weights_only=True
)

cleaned_state = {
    k.replace("patched_model.", "").replace("model.", ""): v
    for k, v in checkpoint.items()
}

current_vocab_size = (
    model.t3.hp.text_tokens_dict_size
)

checkpoint_vocab_size = (
    cleaned_state["text_emb.weight"].shape[0]
)

print(
    f"Current vocabulary: {current_vocab_size}"
)

print(
    f"Checkpoint vocabulary: {checkpoint_vocab_size}"
)


if current_vocab_size != checkpoint_vocab_size:

    print(
        f"Resizing vocabulary: "
        f"{current_vocab_size} → {checkpoint_vocab_size}"
    )

    model.t3.resize_text_embeddings(
        checkpoint_vocab_size
    )

    model.t3.load_state_dict(
        cleaned_state,
        strict=False
    )

else:

    model.t3.load_state_dict(
        cleaned_state,
        strict=False
    )


model.t3.to(DEVICE).eval()
model.s3gen.tokenizer.to(DEVICE)
model.ve.to(DEVICE)

print("Nepali Chatterbox loaded!")


# ============================================================
# GENERATE VOICE
# ============================================================

def generate_voice(text):

    with torch.inference_mode():

        wav = model.generate(
            text=text,
            language_id="ne",
            audio_prompt_path=REFERENCE_AUDIO,
            exaggeration=0.5,
            temperature=0.8,
            repetition_penalty=1.2,
            top_p=0.95
        )

    torchaudio.save(
        OUTPUT_FILE,
        wav,
        model.sr
    )

    return OUTPUT_FILE


# ============================================================
# PLAY AUDIO
# ============================================================

def play_audio(filename):

    try:

        subprocess.run(
            ["ffplay", "-nodisp", "-autoexit", filename],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

    except FileNotFoundError:

        print(
            "\n⚠️ ffplay is not installed."
        )

        print(
            "Install it with:"
        )

        print(
            "sudo apt install ffmpeg"
        )


# ============================================================
# SHOW PREVIOUS HISTORY
# ============================================================

if chat_history:

    print("\n================================")
    print("Previous conversation")
    print("================================")

    for message in chat_history:

        if message["role"] == "user":
            print(f"Customer: {message['content']}")

        else:
            print(f"Agent: {message['content']}")


# ============================================================
# CUSTOMER SERVICE LOOP
# ============================================================

print("\n================================")
print("🇳🇵 Nepali AI Customer Service")
print("================================")

print("Type 'exit' to end the conversation.")
print("Type 'clear' to delete chat history.\n")


while True:

    question = input("Customer: ").strip()

    # --------------------------------------------------------
    # EXIT
    # --------------------------------------------------------

    if question.lower() == "exit":

        print("\nConversation ended.")
        break


    # --------------------------------------------------------
    # CLEAR HISTORY
    # --------------------------------------------------------

    if question.lower() == "clear":

        chat_history = []

        save_history(chat_history)

        print("\n🗑️ Chat history cleared.\n")

        continue


    # --------------------------------------------------------
    # EMPTY INPUT
    # --------------------------------------------------------

    if not question:

        continue


    # --------------------------------------------------------
    # GEMINI
    # --------------------------------------------------------

    print("\n🤖 Gemini is thinking...")

    answer = ask_gemini(question)

    print("\nAgent:")
    print(answer)


    # --------------------------------------------------------
    # SAVE CONVERSATION
    # --------------------------------------------------------

    chat_history.append({
        "role": "user",
        "content": question
    })

    chat_history.append({
        "role": "assistant",
        "content": answer
    })

    save_history(chat_history)


    # --------------------------------------------------------
    # CHATTERBOX
    # --------------------------------------------------------

    print("\n🎙️ Generating voice...")

    output = generate_voice(answer)

    print(
        f"🔊 Playing: {output}"
    )


    # --------------------------------------------------------
    # AUTO PLAY
    # --------------------------------------------------------

    play_audio(output)

    print("\n--------------------------------\n")
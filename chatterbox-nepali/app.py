import torch
import torchaudio
import gradio as gr

from chatterbox.mtl_tts import ChatterboxMultilingualTTS


DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
CHECKPOINT = "/home/cyrus/nepali-chatterbox/t3_nepali_epoch_20.pt"


print(f"Device: {DEVICE}")
print("Loading Chatterbox...")

model = ChatterboxMultilingualTTS.from_pretrained(DEVICE)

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

current_vocab_size = model.t3.hp.text_tokens_dict_size
checkpoint_vocab_size = cleaned_state["text_emb.weight"].shape[0]

print(
    f"Current vocabulary: {current_vocab_size}"
)

print(
    f"Checkpoint vocabulary: {checkpoint_vocab_size}"
)

if current_vocab_size != checkpoint_vocab_size:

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

print("Nepali model loaded!")


def generate_speech(reference_audio, text):

    if reference_audio is None:
        raise gr.Error("Please upload a reference WAV file.")

    if not text.strip():
        raise gr.Error("Please enter Nepali text.")

    print(f"Generating: {text}")

    with torch.inference_mode():

        wav = model.generate(
            text,
            language_id="ne",
            audio_prompt_path=reference_audio,
            exaggeration=0.5,
            temperature=0.8,
            repetition_penalty=1.2,
            top_p=0.95,
        )

    output_path = "generated_nepali.wav"

    torchaudio.save(
        output_path,
        wav,
        model.sr
    )

    return output_path


with gr.Blocks(title="Nepali Voice AI") as app:

    gr.Markdown(
        """
        # 🇳🇵 Nepali Voice AI

        ### Nepali Text-to-Speech & Voice Cloning

        Upload a short reference voice and enter Nepali text.
        """
    )

    reference_audio = gr.Audio(
        label="Reference Voice",
        type="filepath"
    )

    text = gr.Textbox(
        label="Nepali Text",
        placeholder="नमस्ते, तपाईंलाई कस्तो छ?",
        lines=5
    )

    generate_button = gr.Button(
        "🎙️ Generate Speech",
        variant="primary"
    )

    output_audio = gr.Audio(
        label="Generated Speech",
        type="filepath"
    )

    generate_button.click(
        fn=generate_speech,
        inputs=[
            reference_audio,
            text
        ],
        outputs=output_audio
    )


if __name__ == "__main__":
    app.launch()
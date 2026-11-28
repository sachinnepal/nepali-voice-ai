import argparse
import torch
import torchaudio

from chatterbox.mtl_tts import ChatterboxMultilingualTTS


def main():
    parser = argparse.ArgumentParser(
        description="Standalone Nepali Chatterbox TTS Tester"
    )

    parser.add_argument(
        "--checkpoint",
        type=str,
        required=True,
        help="Path to Nepali T3 checkpoint (.pt or .safetensors)"
    )

    parser.add_argument(
        "--text",
        type=str,
        required=True,
        help="Nepali text to synthesize"
    )

    parser.add_argument(
        "--ref_audio",
        type=str,
        required=True,
        help="Path to reference audio"
    )

    parser.add_argument(
        "--output",
        type=str,
        default="test_sample.wav",
        help="Output WAV path"
    )

    parser.add_argument(
        "--device",
        type=str,
        default="cpu",
        help="Device: cpu or cuda"
    )

    parser.add_argument(
        "--temperature",
        type=float,
        default=0.8,
        help="Sampling temperature"
    )

    parser.add_argument(
        "--repetition_penalty",
        type=float,
        default=1.2,
        help="Repetition penalty"
    )

    parser.add_argument(
        "--top_p",
        type=float,
        default=0.95,
        help="Top-p sampling"
    )

    args = parser.parse_args()

    # ---------------------------------------------------------
    # 1. Load base Chatterbox model
    # ---------------------------------------------------------

    print(f"Loading Chatterbox on {args.device}...")

    model_wrapper = ChatterboxMultilingualTTS.from_pretrained(
        args.device
    )

    print("Base Chatterbox loaded successfully.")

    # ---------------------------------------------------------
    # 2. Load Nepali checkpoint
    # ---------------------------------------------------------

    print(f"Loading Nepali checkpoint: {args.checkpoint}")

    if args.checkpoint.endswith(".safetensors"):
        from safetensors.torch import load_file

        resume_state = load_file(
            args.checkpoint,
            device="cpu"
        )

    else:
        resume_state = torch.load(
            args.checkpoint,
            map_location="cpu",
            weights_only=True
        )

    # ---------------------------------------------------------
    # 3. Clean checkpoint keys
    # ---------------------------------------------------------

    cleaned_state = {
        k.replace("patched_model.", "").replace("model.", ""): v
        for k, v in resume_state.items()
    }

    # ---------------------------------------------------------
    # 4. Check vocabulary sizes
    # ---------------------------------------------------------

    current_vocab_size = (
        model_wrapper.t3.hp.text_tokens_dict_size
    )

    checkpoint_vocab_size = (
        cleaned_state["text_emb.weight"].shape[0]
    )

    print(
        f"Current model vocabulary: {current_vocab_size}"
    )

    print(
        f"Checkpoint vocabulary: {checkpoint_vocab_size}"
    )

    # ---------------------------------------------------------
    # 5. Resize model if vocabulary sizes differ
    # ---------------------------------------------------------

    if current_vocab_size != checkpoint_vocab_size:

        print(
            f"Resizing T3 vocabulary: "
            f"{current_vocab_size} -> {checkpoint_vocab_size}"
        )

        model_wrapper.t3.resize_text_embeddings(
            checkpoint_vocab_size
        )

        model_wrapper.t3.load_state_dict(
            cleaned_state,
            strict=False
        )

        # Restore original vocabulary size
        model_wrapper.t3.resize_text_embeddings(
            current_vocab_size
        )

        print("Checkpoint loaded with vocabulary resize.")

    else:

        model_wrapper.t3.load_state_dict(
            cleaned_state,
            strict=False
        )

        print("Checkpoint loaded successfully.")

    # ---------------------------------------------------------
    # 6. Move models to device
    # ---------------------------------------------------------

    model_wrapper.t3.to(args.device).eval()

    model_wrapper.s3gen.tokenizer.to(args.device)

    model_wrapper.ve.to(args.device)

    # ---------------------------------------------------------
    # 7. Generate Nepali speech
    # ---------------------------------------------------------

    print()
    print("========================================")
    print("Generating Nepali speech...")
    print("========================================")
    print(f"Text: {args.text}")
    print(f"Reference: {args.ref_audio}")
    print()

    with torch.inference_mode():

        try:

            val_wav = model_wrapper.generate(
                args.text,
                language_id="ne",
                audio_prompt_path=args.ref_audio,
                exaggeration=0.5,
                temperature=args.temperature,
                repetition_penalty=args.repetition_penalty,
                top_p=args.top_p
            )

            # -------------------------------------------------
            # 8. Save output
            # -------------------------------------------------

            torchaudio.save(
                args.output,
                val_wav,
                model_wrapper.sr
            )

            duration = (
                val_wav.shape[1] / model_wrapper.sr
            )

            print()
            print("========================================")
            print("✅ SUCCESS")
            print("========================================")
            print(f"Output: {args.output}")
            print(f"Sample rate: {model_wrapper.sr} Hz")
            print(f"Duration: {duration:.2f} seconds")

        except Exception as e:

            print()
            print("========================================")
            print("❌ GENERATION ERROR")
            print("========================================")
            print(e)


if __name__ == "__main__":
    main()
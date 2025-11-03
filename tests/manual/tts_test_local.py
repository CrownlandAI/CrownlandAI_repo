from dotenv import load_dotenv
load_dotenv(dotenv_path="config/.env")

from backend.core.tts import generate_tts_audio

text = "This is a test message from Crownland AI."
persona = "Altman"

audio = generate_tts_audio(text, persona)

print(f"[TEST] Audio length: {len(audio)} bytes")
with open("tts_test_output.mp3", "wb") as f:
    f.write(audio)

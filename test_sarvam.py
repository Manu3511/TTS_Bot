import os
import requests
import json
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

key = os.getenv("SARVAM_API_KEY")

if not key or key == "your_sarvam_api_key_here":
    print("❌ ERROR: SARVAM_API_KEY is not set correctly in your .env file.")
else:
    # Print first and last few characters of the key safely for verification
    safe_key = f"{key[:5]}...{key[-5:]}" if len(key) > 10 else "too short"
    print(f"🔑 Loaded API Key: {safe_key}")

url = "https://api.sarvam.ai/text-to-speech"
headers = {
    "api-subscription-key": key,
    "Content-Type": "application/json"
}
language = os.getenv("TTS_LANGUAGE_CODE", "ml-IN")
speaker = os.getenv("TTS_SPEAKER", "kavitha")
model = os.getenv("TTS_MODEL", "bulbul:v3")
pace = float(os.getenv("TTS_PACE", "1.0"))

payload = {
    "text": "ഹലോ, സുഖമാണോ?",
    "target_language_code": language,
    "speaker": speaker,
    "model": model,
    "pace": pace,
    "output_audio_codec": "mp3"
}

try:
    print("📡 Sending request to Sarvam AI TTS API...")
    response = requests.post(url, json=payload, headers=headers, timeout=10)
    print(f"📊 HTTP Status Code: {response.status_code}")
    
    try:
        data = response.json()
        if response.status_code == 200:
            if "audios" in data and len(data["audios"]) > 0:
                print("✅ SUCCESS: Received audio data from Sarvam AI!")
                print(f"🎵 Audio count: {len(data['audios'])}")
                print(f"📏 Base64 Length: {len(data['audios'][0])} characters")
            else:
                print("⚠️ Warning: Request succeeded, but response structure is missing the 'audios' key.")
                print(json.dumps(data, indent=2, ensure_ascii=False))
        else:
            print("❌ ERROR: Sarvam API returned an error:")
            print(json.dumps(data, indent=2, ensure_ascii=False))
    except json.JSONDecodeError:
        print("❌ ERROR: Failed to parse response as JSON. Raw response content:")
        print(response.text)
        
except Exception as e:
    print(f"💥 Exception occurred: {e}")

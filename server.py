# SERVER.PY

import os
import io
import base64
import hashlib
import requests
import urllib.parse
import traceback
from urllib.parse import unquote
from fastapi import FastAPI, Request, BackgroundTasks
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from datetime import datetime
from dotenv import load_dotenv

from sheets import log_sheet, state_sheet

# =========================
# LOAD ENV
# =========================

load_dotenv()

app = FastAPI()

# =========================
# DEBUG LOGGER
# =========================

def log_debug(message: str):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] {message}\n"
    print(log_line.strip())
    try:
        with open("server_debug.log", "a", encoding="utf-8") as f:
            f.write(log_line)
    except Exception as e:
        print(f"Error writing debug log: {e}")

# =========================
# BASE URL
# =========================

BASE_URL = os.getenv("BASE_URL")

# =========================
# LLM & STT CONFIGURATIONS
# =========================

GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
STT_LANGUAGE_CODE = os.getenv("STT_LANGUAGE_CODE", "en-IN")

# =========================
# SARVAM AI & TTS CONFIGS
# =========================

SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")
TTS_LANGUAGE_CODE = os.getenv("TTS_LANGUAGE_CODE", "en-IN")
TTS_SPEAKER = os.getenv("TTS_SPEAKER", "shubh")
TTS_MODEL = os.getenv("TTS_MODEL", "bulbul:v3")
TTS_PACE = float(os.getenv("TTS_PACE", "1.0"))
USE_NATIVE_TTS = os.getenv("USE_NATIVE_TTS", "FALSE").strip().upper() == "TRUE"

# =========================
# STATIC FILES SETUP
# =========================

os.makedirs("static/audio", exist_ok=True)
app.mount("/static", StaticFiles(directory="static"), name="static")

# =========================
# SESSION MANAGEMENT (IN-MEMORY)
# =========================

answered_calls = set()
call_dispositions = {}

# Active call sessions keyed by CallUUID
sessions = {}

# Pre-generated greeting sessions keyed by phone number
pre_generated_sessions = {}

# =========================
# HELPERS
# =========================

def normalize_phone(number):
    if not number:
        return None
    number = unquote(number)
    number = number.replace("+", "").strip()
    if number.startswith("91") and len(number) == 12:
        number = number[2:]
    return number


def extract_value(decoded_body, key):
    if f"{key}=" in decoded_body:
        return decoded_body.split(f"{key}=")[1].split("&")[0]
    return None


def save_disposition(call_uuid, main_disposition, sub_disposition):
    call_dispositions[call_uuid] = {
        "main": main_disposition,
        "sub": sub_disposition
    }


def load_system_prompt(name: str, campaign: str) -> str:
    try:
        with open("system_prompt.txt", "r", encoding="utf-8") as f:
            template = f.read()
        return template.format(name=name, campaign=campaign)
    except Exception as e:
        log_debug(f"Error loading system prompt template: {e}")
        return f"You are a helpful screening assistant. Candidate Name: {name}, Campaign: {campaign}."


def get_tts_audio_url(text: str, filename_prefix: str = "tts") -> str:
    if not text:
        return ""

    clean_text = text.strip()
    if clean_text.startswith("http://") or clean_text.startswith("https://"):
        return clean_text

    # Generate a global cache filename based solely on the MD5 of the text content
    text_hash = hashlib.md5(clean_text.encode('utf-8')).hexdigest()
    filename = f"tts_{text_hash}.mp3"

    filepath = os.path.join("static", "audio", filename)
    public_url = f"{BASE_URL}/static/audio/{filename}"

    if os.path.exists(filepath):
        log_debug(f"[TTS CACHE HIT] Served: {filename}")
        return public_url

    try:
        log_debug(f"[TTS GENERATION] Converting: '{text[:30]}...' to {filename}")
        url = "https://api.sarvam.ai/text-to-speech"
        headers = {
            "api-subscription-key": SARVAM_API_KEY,
            "Content-Type": "application/json"
        }
        payload = {
            "text": text,
            "target_language_code": TTS_LANGUAGE_CODE,
            "speaker": TTS_SPEAKER,
            "model": TTS_MODEL,
            "pace": TTS_PACE,
            "output_audio_codec": "mp3"
        }

        response = requests.post(url, json=payload, headers=headers, timeout=10)
        if response.status_code == 200:
            data = response.json()
            if "audios" in data and len(data["audios"]) > 0:
                audio_base64 = data["audios"][0]
                audio_bytes = base64.b64decode(audio_base64)

                with open(filepath, "wb") as f:
                    f.write(audio_bytes)
                log_debug(f"[TTS CACHE MISS] Generated and saved: {filename}")
                return public_url
            else:
                log_debug("ERROR: Sarvam response missing 'audios'")
        else:
            log_debug(f"ERROR calling Sarvam TTS: {response.status_code} - {response.text}")
    except Exception as e:
        log_debug(f"EXCEPTION in Sarvam TTS generation: {e}")

    return ""


def get_play_or_speak_xml(text: str, filename_prefix: str = "tts") -> str:
    """
    Generates a TwiML/Vobiz element. If USE_NATIVE_TTS is True, returns <Speak>text</Speak>.
    Otherwise, attempts Sarvam TTS and falls back to Speak if it fails.
    """
    if USE_NATIVE_TTS:
        log_debug(f"[NATIVE TTS] Using native Vobiz TTS Speak for: '{text[:30]}...'")
        return f"<Speak>{text}</Speak>"

    audio_url = get_tts_audio_url(text, filename_prefix)
    if audio_url:
        return f"<Play>{audio_url}</Play>"
    else:
        log_debug(f"[TTS FALLBACK] Sarvam failed. Falling back to Vobiz native TTS Speak for: '{text[:30]}...'")
        return f"<Speak>{text}</Speak>"


def generate_llm_response(session_key: str, user_input: str = None, is_silence: bool = False) -> str:
    session = sessions.get(session_key) or pre_generated_sessions.get(session_key)
    if not session:
        return "Hello. Session context is missing."

    history = session["history"]
    name = session["name"]
    campaign = session["campaign"]

    system_instruction = load_system_prompt(name, campaign)

    if is_silence:
        history.append({
            "role": "user",
            "content": "[System Note: The candidate stayed silent. Prompt them to speak, or say goodbye if they seem to have hung up.]"
        })
    elif user_input:
        history.append({
            "role": "user",
            "content": user_input
        })

    # Prepare OpenAI/Groq message payload
    messages = [{"role": "system", "content": system_instruction}] + history

    # Call Groq API via direct REST request
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {GROQ_API_KEY}",
        "Content-Type": "application/json"
    }
    payload = {
        "model": GROQ_MODEL,
        "messages": messages,
        "temperature": 0.7,
        "max_tokens": 150
    }

    try:
        log_debug(f"[GROQ REQUEST] Call/Phone: {session_key}, Input: {user_input if not is_silence else '<SILENCE>'}")
        response = requests.post(url, headers=headers, json=payload, timeout=10)
        if response.status_code == 200:
            data = response.json()
            response_text = data["choices"][0]["message"]["content"].strip()
            log_debug(f"[GROQ RESPONSE] Call/Phone: {session_key}, Output: '{response_text}'")
            
            # Save response to history
            history.append({
                "role": "assistant",
                "content": response_text
            })
            return response_text
        else:
            log_debug(f"Groq API error: {response.status_code} - {response.text}")
            return "I'm sorry, I am having trouble connecting to my service."
    except Exception as e:
        log_debug(f"Exception calling Groq API: {e}")
        return "I'm sorry, I had trouble processing that request."


def transcribe_audio(audio_url: str) -> str:
    """Downloads recording from Vobiz and transcribes it using Groq Whisper API"""
    try:
        log_debug(f"[STT DOWNLOAD] Fetching recording from: {audio_url}")
        headers = {
            "X-Auth-ID": os.getenv("VOBIZ_AUTH_ID"),
            "X-Auth-Token": os.getenv("VOBIZ_AUTH_TOKEN")
        }
        res = requests.get(audio_url, headers=headers, timeout=10)
        if res.status_code != 200:
            log_debug(f"Failed to download audio file: {res.status_code}")
            return ""
            
        audio_bytes = res.content
        log_debug(f"[STT DOWNLOAD SUCCESS] Downloaded {len(audio_bytes)} bytes")
        
        # Send to Groq Whisper API
        url = "https://api.groq.com/openai/v1/audio/transcriptions"
        headers = {
            "Authorization": f"Bearer {GROQ_API_KEY}"
        }
        # Determine filename and content-type based on URL
        filename = "recording.wav"
        content_type = "audio/wav"
        if ".mp3" in audio_url.lower():
            filename = "recording.mp3"
            content_type = "audio/mpeg"

        files = {
            "file": (filename, audio_bytes, content_type)
        }
        data = {
            "model": "whisper-large-v3"
        }
        
        log_debug("[STT TRANSCRIPTION] Sending audio to Groq Whisper...")
        response = requests.post(url, headers=headers, files=files, data=data, timeout=15)
        if response.status_code == 200:
            result = response.json()
            transcript = result.get("text", "").strip()
            log_debug(f"[STT TRANSCRIPTION SUCCESS] Transcript: '{transcript}'")
            return transcript
        else:
            log_debug(f"Groq Whisper error: {response.status_code} - {response.text}")
            return ""
    except Exception as e:
        log_debug(f"Exception transcribing audio: {e}")
        return ""


# =========================
# PRE-GENERATE ROUTE (LATENCY OPTIMIZATION)
# =========================

@app.get("/pre-generate")
async def pre_generate(name: str, campaign: str, phone: str):
    try:
        phone_number = normalize_phone(phone)
        log_debug(f"\n\n---> PRE-GENERATE TRIGGERED FOR {phone_number}")

        # Initialize the pre-generated session
        pre_generated_sessions[phone_number] = {
            "history": [],
            "name": name,
            "campaign": campaign,
            "phone": phone_number,
            "silence_count": 0
        }
        
        # Seed history to get dynamic greeting
        pre_generated_sessions[phone_number]["history"].append({
            "role": "user",
            "content": "Please greet me and start the screening call."
        })

        # Call LLM to generate greeting
        greeting_text = generate_llm_response(phone_number)
        
        clean_text = greeting_text.replace("[HANGUP]", "").strip()
        
        # Pre-generate TTS URL
        audio_url = get_tts_audio_url(clean_text, f"greet_{phone_number}")
        pre_generated_sessions[phone_number]["greeting_audio_url"] = audio_url
        
        log_debug(f"[PRE-GENERATE COMPLETED] Greeting: '{clean_text[:30]}...', Audio: {audio_url}")
        return {"status": "pre-generated"}
    except Exception as e:
        tb = traceback.format_exc()
        log_debug(f"EXCEPTION in /pre-generate: {e}\n{tb}")
        return {"status": "error", "message": str(e)}


# =========================
# ANSWER ROUTE
# =========================

@app.post("/answer")
async def answer_call(request: Request):
    try:
        body = await request.body()
        decoded_body = body.decode()

        log_debug(f"\n\n---> ANSWER ROUTE TRIGGERED. Payload: {decoded_body}")

        # Extract query parameters passed by caller.py
        campaign = request.query_params.get("campaign", "General")
        name = request.query_params.get("name", "Candidate")

        phone_number = extract_value(decoded_body, "To")
        phone_number = normalize_phone(phone_number)
        call_uuid = extract_value(decoded_body, "CallUUID")

        log_debug(f"Normalized Phone: {phone_number}, CallUUID: {call_uuid}")

        # Mark call as answered
        if call_uuid:
            answered_calls.add(call_uuid)

        # Check if there is a pre-generated session for this phone number
        pre_session = pre_generated_sessions.pop(phone_number, None)
        
        if pre_session:
            log_debug(f"[PRE-GENERATE HIT] Using pre-generated session for {phone_number}")
            sessions[call_uuid] = pre_session
            audio_url = pre_session.get("greeting_audio_url")
            
            # Determine if greeting had hangup
            last_msg = pre_session["history"][-1]["content"] if pre_session["history"] else ""
            has_hangup = "[HANGUP]" in last_msg
            clean_text = last_msg.replace("[HANGUP]", "").strip()
        else:
            log_debug(f"[PRE-GENERATE MISS] Generating greeting on the fly for {phone_number}")
            if call_uuid:
                # Initialize a new session
                sessions[call_uuid] = {
                    "history": [],
                    "name": name,
                    "campaign": campaign,
                    "phone": phone_number,
                    "silence_count": 0
                }
                
                # Seed conversation history
                sessions[call_uuid]["history"].append({
                    "role": "user",
                    "content": "Please greet me and start the screening call."
                })

            # Call LLM to generate initial greeting on the fly
            greeting_text = generate_llm_response(call_uuid)
            has_hangup = "[HANGUP]" in greeting_text
            clean_text = greeting_text.replace("[HANGUP]", "").strip()
            
            # Generate TTS URL
            audio_url = get_tts_audio_url(clean_text, f"greet_{call_uuid[:8]}")

        audio_xml = f"<Play>{audio_url}</Play>" if audio_url else f"<Speak>{clean_text}</Speak>"

        if has_hangup:
            sessions.pop(call_uuid, None)
            xml_response = f"""
<Response>
    {audio_xml}
    <Hangup/>
</Response>
"""
        else:
            # Tell Vobiz to play the audio and then record the user's speech
            # Set timeout to 1 second of silence before finishing the recording
            xml_response = f"""
<Response>
    {audio_xml}
    <Record
        action="{BASE_URL}/speech_recorded"
        method="POST"
        maxLength="15"
        timeout="1"
        playBeep="true"
        fileFormat="mp3" />
</Response>
"""

        log_debug(f"XML Response:\n{xml_response}")
        return Response(content=xml_response, media_type="application/xml")
        
    except Exception as e:
        tb = traceback.format_exc()
        log_debug(f"EXCEPTION in /answer: {e}\n{tb}")
        return Response(content="<Response><Hangup/></Response>", media_type="application/xml")

# =========================
# SPEECH RECORDED ROUTE (DYNAMIC STT/LLM/TTS FLOW)
# =========================

@app.post("/speech_recorded")
async def speech_recorded(request: Request, background_tasks: BackgroundTasks):
    try:
        body = await request.body()
        decoded_body = body.decode()

        log_debug(f"\n\n---> SPEECH RECORDED Webhook. Payload: {decoded_body}")

        call_uuid = extract_value(decoded_body, "CallUUID")
        recording_url = extract_value(decoded_body, "RecordFile")
        phone_number = extract_value(decoded_body, "To")
        phone_number = normalize_phone(phone_number)

        session = sessions.get(call_uuid)
        if not session:
            log_debug(f"Error: Session {call_uuid} not found in speech_recorded database!")
            return Response(content="<Response><Hangup/></Response>", media_type="application/xml")

        # 1. Download and Transcribe Audio using Groq Whisper API
        speech_result = ""
        if recording_url:
            recording_url = urllib.parse.unquote(recording_url)
            speech_result = transcribe_audio(recording_url)

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        # 2. Check for Silence (If Whisper output is blank)
        if not speech_result:
            session["silence_count"] += 1
            log_debug(f"Silence detected! Silence count: {session['silence_count']}/3")
            
            if session["silence_count"] >= 3:
                # Hang up after 3 silences
                goodbye_text = "I haven't heard from you in a while, so I will end the call. Goodbye!"
                audio_xml = get_play_or_speak_xml(goodbye_text, f"goodbye_{call_uuid[:8]}")

                # Log timeout closure to Sheets in background
                background_tasks.add_task(
                    log_sheet.append_row,
                    [
                        phone_number,
                        "CONNECTED",
                        "TIMEOUT_CLOSURE",
                        timestamp,
                        session["campaign"]
                    ]
                )

                xml_response = f"""
<Response>
    {audio_xml}
    <Hangup/>
</Response>
"""
                sessions.pop(call_uuid, None)
                log_debug(f"XML Response (Timeout closure):\n{xml_response}")
                return Response(content=xml_response, media_type="application/xml")

            # Call LLM to get dynamic nudge text for silence
            response_text = generate_llm_response(call_uuid, is_silence=True)
        else:
            # Speech detected, reset silence count
            session["silence_count"] = 0

            # Log user transcript to Sheets in background
            background_tasks.add_task(
                log_sheet.append_row,
                [
                    phone_number,
                    "CONNECTED",
                    f"USER: {speech_result[:100]}",
                    timestamp,
                    session["campaign"]
                ]
            )

            # Generate next LLM model turn
            response_text = generate_llm_response(call_uuid, user_input=speech_result)

        has_hangup = "[HANGUP]" in response_text
        clean_text = response_text.replace("[HANGUP]", "").strip()

        # Log bot response to Sheets in background
        background_tasks.add_task(
            log_sheet.append_row,
            [
                phone_number,
                "CONNECTED",
                f"BOT: {clean_text[:100]}",
                timestamp,
                session["campaign"]
            ]
        )

        # 3. Generate dynamic TTS or native Speak XML
        text_hash = hashlib.md5(clean_text.encode('utf-8')).hexdigest()[:8]
        audio_xml = get_play_or_speak_xml(clean_text, f"reply_{call_uuid[:8]}_{text_hash}")

        if has_hangup:
            sessions.pop(call_uuid, None)
            xml_response = f"""
<Response>
    {audio_xml}
    <Hangup/>
</Response>
"""
            save_disposition(call_uuid, "CONNECTED", "COMPLETED")
        else:
            # Return new response and prompt Vobiz to record another turn
            xml_response = f"""
<Response>
    {audio_xml}
    <Record
        action="{BASE_URL}/speech_recorded"
        method="POST"
        maxLength="15"
        timeout="1"
        playBeep="true"
        fileFormat="mp3" />
</Response>
"""

        log_debug(f"XML Response:\n{xml_response}")
        return Response(content=xml_response, media_type="application/xml")
        
    except Exception as e:
        tb = traceback.format_exc()
        log_debug(f"EXCEPTION in /speech_recorded: {e}\n{tb}")
        return Response(content="<Response><Hangup/></Response>", media_type="application/xml")

# =========================
# HANGUP ROUTE
# =========================

@app.post("/hangup")
async def hangup(request: Request):
    try:
        body = await request.body()
        decoded_body = body.decode()

        log_debug(f"\n\n---> HANGUP WEBHOOK. Payload: {decoded_body}")

        payload_lower = decoded_body.lower()
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        phone_number = extract_value(decoded_body, "To")
        phone_number = normalize_phone(phone_number)
        call_uuid = extract_value(decoded_body, "CallUUID")

        session = sessions.get(call_uuid)
        campaign = session["campaign"] if session else "General"

        log_debug(f"Hangup session phone: {phone_number}, UUID: {call_uuid}")

        # Clean up session
        sessions.pop(call_uuid, None)

        if call_uuid in call_dispositions:
            existing = call_dispositions[call_uuid]
            log_debug(f"[HANGUP IGNORED] Final disposition already exists: {existing['sub']}")
        else:
            main_disposition = None
            sub_disposition = None

            if "callstatus=busy" in payload_lower:
                main_disposition = "NOT_CONNECTED"
                sub_disposition = "BUSY"
            elif "callstatus=failed" in payload_lower:
                main_disposition = "NOT_CONNECTED"
                sub_disposition = "FAILED"
            elif "callstatus=completed" in payload_lower:
                if call_uuid in answered_calls:
                    main_disposition = "CONNECTED"
                    sub_disposition = "CALL_DISCONNECTED"

            if sub_disposition:
                save_disposition(call_uuid, main_disposition, sub_disposition)
                try:
                    log_sheet.append_row([
                        phone_number,
                        main_disposition,
                        sub_disposition,
                        timestamp,
                        campaign
                    ])
                    log_debug(f"[FINAL DISPOSITION SAVED] {main_disposition} | {sub_disposition}")
                except Exception as e:
                    log_debug(f"ERROR SAVING FINAL DISPOSITION TO SHEET: {e}")

        # Free dialing line
        try:
            state_sheet.update(
                range_name="A2:B2",
                values=[["FALSE", ""]]
            )
            log_debug("[LINE FREED]")
        except Exception as e:
            log_debug(f"ERROR FREEING LINE: {e}")

        return {"message": "hangup received"}
        
    except Exception as e:
        tb = traceback.format_exc()
        log_debug(f"EXCEPTION in /hangup: {e}\n{tb}")
        return {"message": "error"}
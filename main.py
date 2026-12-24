from dotenv import load_dotenv
import os
import uuid
import logging
import yaml
from livekit import agents
from livekit.agents import AgentSession, Agent, RoomInputOptions
from livekit.agents import BackgroundAudioPlayer, AudioConfig, BuiltinAudioClip
from livekit.agents import JobContext, WorkerOptions, cli, RoomInputOptions
from livekit.plugins import (
    openai,
    cartesia,
    deepgram,
    silero,
    google
)
from livekit.plugins import noise_cancellation
from flask import Flask, jsonify, request, make_response
from flask_cors import CORS 
from livekit import api

load_dotenv()

# ----------------- Logging & Environment -----------------
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
# Silence all other libraries
for name in logging.root.manager.loggerDict.keys():
    if name != "jac-qatar-assistant":
        logging.getLogger(name).setLevel(logging.WARNING)

# Your app logger
logger = logging.getLogger("jac-qatar-assistant")
logger.setLevel(logging.INFO)

LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY")
LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET")

if not LIVEKIT_API_KEY or not LIVEKIT_API_SECRET:
    raise RuntimeError("LIVEKIT_API_KEY and LIVEKIT_API_SECRET must be set as environment variables.")

os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = "accounts_key.json"

# ----------------- Load Prompt from YAML -----------------
def load_prompt_from_yaml(file_path="prompt.yaml"):
    """Load the assistant prompt from a YAML file."""
    try:
        with open(file_path, 'r', encoding='utf-8') as file:
            config = yaml.safe_load(file)
            return config.get('prompt', '')
    except FileNotFoundError:
        logger.error(f"Prompt file '{file_path}' not found. Using default prompt.")
        return "You are a helpful assistant for JAC Motors Qatar, operated by Mannai Corporation, the official JAC dealer in Qatar."
    except Exception as e:
        logger.error(f"Error loading prompt from YAML: {e}")
        return "You are a helpful assistant for JAC Motors Qatar, operated by Mannai Corporation, the official JAC dealer in Qatar."

# Load the prompt
ASSISTANT_PROMPT = load_prompt_from_yaml()
logger.info("Prompt loaded successfully from prompt.yaml")

# ---------------- Flask app for token generation ----------------
flask_app = Flask(__name__)
CORS(flask_app, resources={r"*": {"origins": "*"}})

@flask_app.route('/getToken', methods=['GET', 'OPTIONS'])
def get_token():
    if request.method == 'OPTIONS':
        response = make_response()
        response.headers['Access-Control-Allow-Origin'] = '*'
        response.headers['Access-Control-Allow-Methods'] = 'GET,OPTIONS'
        response.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization'
        return response

    identity = request.args.get('identity', f"user-{uuid.uuid4()}")
    name = request.args.get('name', "User")
    room_name = request.args.get('room')
    if not room_name:
        room_name = f"room-{uuid.uuid4().hex[:8]}"

    token = api.AccessToken(LIVEKIT_API_KEY, LIVEKIT_API_SECRET) \
        .with_identity(identity) \
        .with_name(name) \
        .with_grants(api.VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=True,
            can_subscribe=True,
            can_publish_data=True
        ))
    jwt = token.to_jwt()

    response = jsonify({
        "room": room_name,
        "token": jwt
    })
    response.headers['Access-Control-Allow-Origin'] = '*'
    return response

LANGUAGE_SETTINGS = {
    "english": {
        "tts": google.TTS(
            voice_name="en-US-Neural2-C",
            language="en-US",
        ),
    },
    "arabic": {
        "tts": google.TTS(
            voice_name="ar-XA-Chirp3-HD-Erinome",
            language="ar-XA",
        ),
    }
}

class Assistant(Agent):
    def __init__(self, language="english") -> None:
        # Use the comprehensive prompt from YAML file
        super().__init__(instructions=ASSISTANT_PROMPT)
        self.language = language

    async def handle_language_switch(self, text: str, session: AgentSession):
        text_lower = text.lower()
        if "arabic" in text_lower:
            target = "arabic"
        elif "english" in text_lower:
            target = "english"
        else:
            return  # no change
        if target == self.language:
            return  # already that language
        # update language
        self.language = target
        # Keep the same comprehensive prompt (it handles both languages)
        # Just update session TTS
        session.tts = LANGUAGE_SETTINGS[target]["tts"]
        # let user know
        await session.say(
            f"Language switched to {target.capitalize()}.",
            allow_interruptions=True
        )



async def entrypoint(ctx: agents.JobContext):
    # An audio player with automated ambient and thinking sounds
    background_audio = BackgroundAudioPlayer(
        ambient_sound=AudioConfig(BuiltinAudioClip.OFFICE_AMBIENCE, volume=1.5),
        thinking_sound=[
            AudioConfig(BuiltinAudioClip.KEYBOARD_TYPING, volume=0.8),
            AudioConfig(BuiltinAudioClip.KEYBOARD_TYPING2, volume=0.7),
        ],
    )

    session = AgentSession(
        # stt=deepgram.STT(model="nova-3", language="multi"), #no need if using realtime llm
        # llm=openai.LLM(model="gpt-4o-mini"),
        llm=openai.realtime.RealtimeModel(modalities=["text"]),
        # tts=cartesia.TTS(voice="28ca2041-5dda-42df-8123-f58ea9c3da00"),
        # tts=cartesia.TTS(model="sonic-2", language="hi", voice="28ca2041-5dda-42df-8123-f58ea9c3da00"),
        tts=google.TTS(
            voice_name="ar-XA-Chirp3-HD-Erinome",
            language="ar-XA",
        ),
        vad=silero.VAD.load(),
        # turn_detection=MultilingualModel(), #cannot be used if using realtime llm, use vad instead.
        preemptive_generation=True, #add: allows the agent to begin generating a response before the user's end of turn is committed
    )

    await session.start(
        room=ctx.room,
        agent=Assistant(),
        room_input_options=RoomInputOptions(
            # For telephony applications, use `BVCTelephony` instead for best results
            noise_cancellation=noise_cancellation.BVCTelephony(), 
        ),
    )

    await background_audio.start(room=ctx.room, agent_session=session)

    # await session.generate_reply(
    #     instructions="Greet the user and offer your assistance."
    # )

    await session.say(
        "Hello! Welcome to JAC Motors Qatar. I'm Acmevoice, your AI assistant. Would you like to continue in Arabic or English",
        allow_interruptions=True, #cannot be false if using realtime llm
    )

if __name__ == "__main__":
    import threading

    def run_flask():
        try:
            from waitress import serve
            serve(flask_app, host="0.0.0.0", port=int(os.getenv("FLASK_PORT", 8036)))
        except ImportError:
            flask_app.run(host="0.0.0.0", port=int(os.getenv("FLASK_PORT", 8036)))

    threading.Thread(target=run_flask, daemon=True).start()

    room_name = os.getenv("ROOM_NAME", "jac-qatar-room")
    agent_identity = os.getenv("AGENT_IDENTITY", f"jac-qatar-{uuid.uuid4().hex[:8]}")

    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint 
        )
    )
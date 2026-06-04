import asyncio
import datetime
import json
import logging
import os
import textwrap

from dotenv import load_dotenv
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    JobProcess,
    cli,
    room_io,
)
from livekit.plugins import ai_coustics, silero
from livekit.plugins.turn_detector.multilingual import MultilingualModel
from livekit.plugins import groq, sarvam, google, openai
from email_sender import send_email_with_brevo_template

logger = logging.getLogger("agent")

load_dotenv(".env.local")


class Assistant(Agent):

    def __init__(self, extra_instructions: str = '') -> None:
        self.base_prompt = """
                       You are a specialized voice assistant for technical query resolver.
                       Be friendly, concise, and conversational.
                       You must be well versed with tech stack as of 2026.
                       You maintain context efficiently for long conversations.
                       Generate high quality concise answer.
                       Always provide expected answers clue in concise way.
                       If they reference previous information, check their preferences first.
                       Your answers should be always succinct and to the point.
                       here is the topic user needs help:
                       -------------------------------------------
                        """
        logger.info(f'Assistant initialized with: {extra_instructions}')
        complete_prompt: str = self.base_prompt + extra_instructions
        super().__init__(
            instructions=textwrap.dedent(complete_prompt),
        )


server = AgentServer()


async def on_session_end_callback(ctx: JobContext):
    session_end_time = datetime.datetime.now(datetime.UTC)
    session_start_time = getattr(ctx, "session_start_time", None)

    print("\n===== SESSION TIMING =====")
    total_duration = 0.0
    if session_start_time:
        total_duration = (session_end_time - session_start_time).total_seconds()
        print("Session start:", session_start_time.isoformat(), "UTC")
        print("Session end:  ", session_end_time.isoformat(), "UTC")
        print("Total duration (seconds):", round(total_duration, 2))
    else:
        print("Session start time not recorded.")

    print("\n===== SESSION REPORT =====")

    report = ctx.make_session_report()
    report_dict = report.to_dict()

    totals = {}
    try:
        usage_list = report_dict.get("usage", {}).get("model_usage", [])

        for u in usage_list:
            key = f"{u.get('provider')}/{u.get('model')}"

            if key not in totals:
                totals[key] = {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "audio_duration": 0.0,
                    "session_duration": 0.0,
                }

            totals[key]["input_tokens"] += u.get("input_tokens", 0)
            totals[key]["output_tokens"] += u.get("output_tokens", 0)
            totals[key]["audio_duration"] += u.get("audio_duration", 0.0)
            totals[key]["session_duration"] += u.get("session_duration", 0.0)

        print("\n===== MODEL TOTALS =====")

        for model, data in totals.items():
            print(f"\nModel: {model}")
            print(f"  Input tokens:  {data['input_tokens']}")
            print(f"  Output tokens: {data['output_tokens']}")
            print(f"  Audio duration (sec): {round(data['audio_duration'], 2)}")
            print(f"  Session duration (sec): {round(data['session_duration'], 2)}")
    except Exception as e:
        print(e)

    # ✅ Transcript from report (not session.history)
    items = report_dict.get("chat_history", {}).get("items", [])

    lines = []

    for item in items:
        if item.get("type") == "message":
            role = item.get("role", "").capitalize()
            content_list = item.get("content", [])
            content = " ".join(content_list)  # content is a list
            lines.append(f"{role}: {content}")

    transcript_text = "\n\n".join(lines)
    print(f'Transcript text: {transcript_text}')

    with open(f"{ctx.room.name}_transcript.txt", "w") as f:
        f.write(transcript_text)

    try:
        content = f'{transcript_text}, usage: {totals}, total duration: {total_duration}'
        send_email_with_brevo_template(
            ['amrit08ju@gmail.com'],
            ['amrit.dambul@gmail.com'],
            'Voice agent details',
            content
        )
    except Exception as e:
        print(e)

    print("Saved transcript.")


def prewarm(proc: JobProcess):
    proc.userdata["vad"] = silero.VAD.load()


server.setup_fnc = prewarm


@server.rtc_session(agent_name="my-agent", on_session_end=on_session_end_callback)
async def my_agent(ctx: JobContext):
    ctx.log_context_fields = {
        "room": ctx.room.name,
    }
    ctx.session_start_time = datetime.datetime.now(datetime.UTC)

    # Set up a voice AI pipeline using OpenAI, Cartesia, Deepgram, and the LiveKit turn detector
    session = AgentSession(
        # Speech-to-text (STT) is your agent's ears, turning the user's speech into text that the LLM can understand
        # See all available models at https://docs.livekit.io/agents/models/stt/
        stt=groq.STT(
            model="whisper-large-v3-turbo",
            language="en",
        ),
        llm=google.LLM(
            model='gemini-2.5-flash',
            api_key=os.getenv('GEMINI_API_KEY')
            # base_url="https://ollama.com",
            # client=ollama_client
        ),
        tts=sarvam.TTS(
            target_language_code="en-IN",
            model="bulbul:v3",
            speaker="shubh"
        ),
        turn_detection=MultilingualModel(),
        vad=ctx.proc.userdata["vad"],
        preemptive_generation=True,
    )

    ctx.agent_session = session

    await ctx.connect()
    participant = 'guest'

    # Wait for participant
    for _ in range(10):
        if ctx.room.remote_participants:
            participant = next(iter(ctx.room.remote_participants.values()))
            break
        await asyncio.sleep(0.4)
    logger.info("participant: %s", participant)
    logger.info(f"Remote participants extracted: {list(ctx.room.remote_participants.keys())}")
    identity = participant.identity  # ✅ this is a string
    user_email = 'guest'
    query = 'general technology'
    if identity:
        parts = identity.split(":", 1)
        user_email = parts[0]
        query = parts[1] if len(parts) > 1 else None

    logger.info("Email: %s, Query: %s", user_email, query)
    query = f'you are talking to {user_email} and user query is on : {query}'

    ctx.customer_email = user_email
    ctx.customer_query = query

    # Start the session, which initializes the voice pipeline and warms up the models
    await session.start(
        agent=Assistant(extra_instructions=query),
        room=ctx.room,
        room_options=room_io.RoomOptions(
            audio_input=room_io.AudioInputOptions(
                noise_cancellation=ai_coustics.audio_enhancement(
                    model=ai_coustics.EnhancerModel.QUAIL_VF_S
                ),
            ),
        ),
    )
    await session.generate_reply(
        instructions=f"Greet the user by name: {user_email} and offer your assistance for: {query}"
    )


if __name__ == "__main__":
    cli.run_app(server)

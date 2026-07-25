from langchain_core.messages import HumanMessage, SystemMessage

from creative_director_prompts import CREATIVE_DIRECTOR_SYSTEM_PROMPT
from video_creative_director_prompts import VIDEO_CREATIVE_DIRECTOR_SYSTEM_PROMPT
from utils.llm import invoke_llm


def _is_reel(user_intent: dict) -> bool:
    content_type = (user_intent.get("content_type") or "").lower()
    return "reel" in content_type


def build_user_context(user_intent: dict) -> str:
    """
    Convert the structured user intent into a readable creative brief
    for a static image (post/story/carousel).
    """

    additional_context = user_intent.get("additional_context") or []

    if additional_context:
        additional_context = "\n".join(
            f"- {item}" for item in additional_context
        )
    else:
        additional_context = "None"

    return f"""
Campaign:
{user_intent.get("campaign")}

Content Type:
{user_intent.get("content_type")}

Language Style:
{user_intent.get("language_style")}

Design Preference:
{user_intent.get("design_preference")}

Additional Context:
{additional_context}
"""


def build_video_user_context(user_intent: dict) -> str:
    """
    Convert the structured user intent into a readable creative brief
    for an Instagram Reel, including the reel-specific fields.
    """

    additional_context = user_intent.get("additional_context") or []

    if additional_context:
        additional_context = "\n".join(
            f"- {item}" for item in additional_context
        )
    else:
        additional_context = "None"

    return f"""
Campaign:
{user_intent.get("campaign")}

Content Type:
Instagram Reel (short vertical video ad)

Language Style:
{user_intent.get("language_style")}

Design Preference:
{user_intent.get("design_preference")}

Reel Hook (first 1-2 seconds):
{user_intent.get("reel_hook") or "Not specified — use your best creative judgement for a strong hook."}

Voiceover Preference:
{user_intent.get("voiceover_preference") or "Not specified."}

Target Duration:
{user_intent.get("video_length_seconds") or 8} seconds

Additional Context:
{additional_context}
"""


def creative_director(state):

    print("\n🎨 Creative Director running...\n")

    user_intent = state["user_intent"]
    is_reel = _is_reel(user_intent)

    if is_reel:
        creative_brief = build_video_user_context(user_intent)
        system_prompt = VIDEO_CREATIVE_DIRECTOR_SYSTEM_PROMPT
    else:
        creative_brief = build_user_context(user_intent)
        system_prompt = CREATIVE_DIRECTOR_SYSTEM_PROMPT

    if state["edit_request"]:

        creative_brief += f"""

    This is a {"video" if is_reel else "image"} editing request.

    Original Prompt:
    {state["final_prompt"]}

    Requested Changes:
    {state["edit_request"]}

    Keep everything else unchanged unless required by the requested modification.
    """

    response = invoke_llm(
        [
            SystemMessage(
                content=system_prompt
            ),
            HumanMessage(content=creative_brief),
        ]
    )

    return {
        "final_prompt": response.text
    }
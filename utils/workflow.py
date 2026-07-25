FIELD_REGISTRY = {
    "campaign": {
        "instruction": "Ask the user what campaign, feature, or idea they want to promote."
    },
    "content_type": {
        "instruction": "Ask whether they want a post, reel, story, or carousel."
    },
    "language_style": {
        "instruction": "Ask what writing style they want. For example, Ootsav's usual Hinglish, plain English, professional, casual, etc."
    },
    "design_preference": {
        "instruction": "Ask about any design preferences like colors, illustrations, realism, typography, layout, mood, or reference style."
    }
}

REQUIRED_FIELDS = list(FIELD_REGISTRY.keys())

# Extra questions asked ONLY when the user wants a reel, since a good
# reel ad needs a hook, a voiceover decision, and a target length that a
# static post doesn't.
REEL_FIELD_REGISTRY = {
    "reel_hook": {
        "instruction": (
            "Ask what should happen in the first 1-2 seconds of the reel to "
            "grab a scrolling viewer's attention — a bold visual, a surprising "
            "action, a question, or anything they have in mind as the opening hook."
        )
    },
    "voiceover_preference": {
        "instruction": (
            "Ask if they want a voiceover in the reel, and if so, in what "
            "language or style — for example English, Hindi, a Hinglish mix, "
            "or no voiceover / text only."
        )
    },
    "video_length_seconds": {
        "instruction": (
            "Ask how long they want the reel to be — 8 seconds for something "
            "quick and punchy, or 15 seconds for a bit more story."
        )
    },
}

REEL_REQUIRED_FIELDS = list(REEL_FIELD_REGISTRY.keys())

# Combined lookup used when building the instruction text for whichever
# field is currently missing, regardless of which registry it came from.
COMBINED_FIELD_REGISTRY = {**FIELD_REGISTRY, **REEL_FIELD_REGISTRY}


def _is_reel(user_intent: dict) -> bool:
    content_type = (user_intent.get("content_type") or "").lower()
    return "reel" in content_type


def get_required_fields(user_intent: dict) -> list[str]:
    """
    Base fields are always required. Reel-specific fields are only
    required once content_type is known to be a reel — before that,
    we don't yet know to ask for them.
    """

    fields = list(REQUIRED_FIELDS)

    if _is_reel(user_intent):
        fields += REEL_REQUIRED_FIELDS

    return fields


def get_missing_fields(user_intent: dict) -> list[str]:
    """
    Return all required fields that are still missing.
    """

    missing = []

    for field in get_required_fields(user_intent):

        if not user_intent.get(field):
            missing.append(field)

    return missing

def get_next_missing_field(user_intent: dict) -> dict | None:
    """
    Return information about the next field that needs to be collected.
    """

    missing = get_missing_fields(user_intent)

    if not missing:
        return None

    field = missing[0]

    return {
        "field": field,
        "instruction": COMBINED_FIELD_REGISTRY[field]["instruction"]
    }

def is_ready_to_generate(user_intent: dict) -> bool:
    """
    Check whether we have collected all required information.
    """

    return len(get_missing_fields(user_intent)) == 0

def get_workflow_instruction(state, user_intent):

    stage = state["conversation_stage"]

    # Stage 1
    if stage == "collecting_required_fields":

        missing = get_missing_fields(user_intent)

        if missing:

            field = missing[0]

            return {
                "stage": stage,
                "field": field,
                "instruction": COMBINED_FIELD_REGISTRY[field]["instruction"]
            }

        return {
            "stage": "collecting_additional_context"
        }

    # Stage 2
    elif stage == "collecting_additional_context":

        return {
            "stage": stage
        }

    # Stage 3
    elif stage == "ready_to_generate":

        return {
            "stage": stage
        }
from langchain_core.messages import AIMessage, SystemMessage

from prompts import (
    BRAIN_SYSTEM_PROMPT,
    INTENT_EXTRACTION_PROMPT,
    REVIEW_INTENT_PROMPT,
)

from utils.llm import (
    invoke_llm,
    extract_user_intent,
    extract_review_intent,
)

from utils.workflow import (
    get_missing_fields,
    is_ready_to_generate,
    get_workflow_instruction
)
from utils.graph_runner import run_creative_workflow
from utils.image_generation import extract_job_id, generation_succeeded

from config import MAX_IMAGE_REFERENCE_IMAGES, MAX_VIDEO_REFERENCE_IMAGES

# -------------------------------------------------------
# Intent Extraction
# -------------------------------------------------------

def extract_intent(messages):
    """
    Extract structured user intent from the conversation.
    """

    response = extract_user_intent(
        [SystemMessage(content=INTENT_EXTRACTION_PROMPT)] + messages
    )

    return response.model_dump()


def classify_review(messages):
    """
    Classify what the user wants to do after
    an image has been generated.
    """

    response = extract_review_intent(
        [
            SystemMessage(content=REVIEW_INTENT_PROMPT),
            messages[-1],
        ]
    )

    return response


def update_conversation_stage(current_stage: str, intent: dict) -> str:
    """
    Determine the next conversation stage based on the
    current stage and the extracted user intent.
    """

    if current_stage == "collecting_required_fields":

        if len(get_missing_fields(intent)) == 0:
            return "collecting_additional_context"

        return current_stage

    if current_stage == "collecting_additional_context":

        if intent.get("additional_context") is not None:
            return "ready_to_generate"

        return current_stage

    return current_stage



# -------------------------------------------------------
# Brain Response Generation
# -------------------------------------------------------

def build_system_messages(workflow_instruction):
    """
    Build the system messages that guide the Brain.
    """

    system_messages = [BRAIN_SYSTEM_PROMPT]

    stage = workflow_instruction["stage"]

    if stage == "collecting_required_fields":

      system_messages.append(
          SystemMessage(
              content=f"""
                The only missing information is:

                {workflow_instruction["field"]}

                Instruction:

                {workflow_instruction["instruction"]}

                Ask exactly ONE natural follow-up question.

                Do not ask about anything else.
                """
          )
      )
    elif stage == "collecting_additional_context":

      system_messages.append(
          SystemMessage(
              content="""
              All required information has been collected.

              Ask ONE final question.

              Ask if the user has any additional ideas,
              references,
              creative inspirations,
              or anything else they would like the Creative Director to know.

              If they say "No", accept it and do not ask anything further.
              """
          )
      )

    elif stage == "ready_to_generate":

      system_messages.append(
          SystemMessage(
              content="""
              All information has been collected.

              Do NOT ask any more questions.

              Tell the user you're starting the creative generation process.

              Do NOT generate prompts or content yourself.
              """
          )
      )
    return system_messages


def think(messages, workflow_instruction):
    """
    Generate the Brain's conversational reply.
    """

    response = invoke_llm(
        build_system_messages(workflow_instruction) + messages
    )

    return AIMessage(content=response.text)



def handle_collection(
    messages,
    intent,
    stage,
    workflow_instruction,
):
    """
    Handle the normal conversational data collection flow.
    """

    reply = think(
        messages,
        workflow_instruction,
    )

    return {
        "messages": [reply],
        "user_intent": intent,
        "conversation_stage": stage,
    }


def _is_reel(intent: dict) -> bool:
    content_type = (intent.get("content_type") or "").lower()
    return "reel" in content_type


def handle_generation(intent, reference_images=None, on_prompt_ready=None):
    """
    Run the Creative Graph and prepare the state
    for image/video review.

    on_prompt_ready, if given, is forwarded to run_creative_workflow and
    fires with the Creative Director's prompt as soon as it's ready,
    before generation itself finishes (see utils/graph_runner.py).
    """

    reference_images = reference_images or []

    cap = MAX_VIDEO_REFERENCE_IMAGES if _is_reel(intent) else MAX_IMAGE_REFERENCE_IMAGES
    if len(reference_images) > cap:
        print(f"Note: trimming reference images to the supported limit of {cap}.")
        reference_images = reference_images[:cap]

    creative_result = run_creative_workflow(
        user_intent=intent,
        reference_images=reference_images,
        on_prompt_ready=on_prompt_ready,
    )

    if creative_result.get("generation_error"):

        reply = AIMessage(
            content=(
                "Sorry, I couldn't generate that this time.\n\n"
                f"Error: {creative_result['generation_error']}\n\n"
                "Please try again in a moment."
            )
        )

        # NOTE: previously this spread a bare `**state` here, but this
        # function never received the conversation `state` as a
        # parameter — it only had `intent` and `reference_images`. That
        # `state` name resolved to the *module* `state` (from a stray
        # `import state` at the top of this file), and spreading a
        # module with ** raises a TypeError. Since LangGraph only
        # updates the keys a node actually returns (everything else in
        # the conversation state is left untouched), the fix is simply
        # to return just the key that changed.
        return {
            "messages": [reply],
        }

    print("\nCreative Workflow Result\n")
    print(creative_result)

    generated_images = creative_result.get("generated_images", [])
    generated_videos = creative_result.get("generated_videos", [])

    succeeded = (
        generation_succeeded(generated_videos, "_video_urls")
        if _is_reel(intent)
        else generation_succeeded(generated_images, "_image_urls")
    )

    if succeeded:
        reply = AIMessage(
            content=(
                "Your creative has been generated successfully!\n\n"
                "Take a look at it and let me know if you'd like to make any changes."
            )
        )
    else:
        reply = AIMessage(
            content=(
                "This one didn't finish generating in the time I waited for it — "
                "it may still complete in the background. Please check your "
                "Higgsfield dashboard in a few minutes, or ask me to try again."
            )
        )

    return {
        "messages": [reply],
        "user_intent": intent,
        "conversation_stage": "reviewing_image",

        "generated_images": generated_images,
        "generated_videos": generated_videos,
        "final_prompt": creative_result["final_prompt"],

        # The initial-collection reference images have now been used —
        # clear them so a stale upload doesn't silently resurface on a
        # later edit. Any NEW image the user attaches during review will
        # populate this fresh (for images: combined with the generated
        # image as the base reference; for reels: used as-is).
        "reference_images": [],
    }


def handle_review(state, on_prompt_ready=None):
    """
    Handle the image/video review stage.
    """

    review = classify_review(state["messages"])

    print("\nReview Intent\n")
    print(review)

    if review.action == "accept":

        reply = AIMessage(
            content=(
                "Awesome! 🎉\n\n"
                "I'm glad you liked it.\n"
                "You can now download it.\n\n"
                "Whenever you're ready, we can also start a brand new creative."
            )
        )

        return {
            **state,
            "messages": [reply],
        }

    if review.action == "restart":

        reply = AIMessage(
            content=(
                "Sounds good! Let's start fresh.\n\n"
                "What would you like to create today?"
            )
        )

        return {
            "messages": [reply],
            "user_intent": {},
            "conversation_stage": "collecting_required_fields",
            "final_prompt": "",
            "generated_images": [],
            "generated_videos": [],
            "reference_images": [],
        }

    if review.action == "edit":

        if not review.edit_request:
            # The user wants to change something but hasn't said what
            # yet (e.g. "can I ask for a change?"). Ask instead of
            # guessing and burning a generation on nothing concrete —
            # stay in reviewing_image so their next message is treated
            # as the edit request itself.
            reply = AIMessage(
                content="Sure! What would you like to change?"
            )

            return {
                **state,
                "messages": [reply],
            }

        user_intent = state["user_intent"]
        is_reel = _is_reel(user_intent)

        if is_reel:
            # Reels: chaining a prior *video* job id back in as an
            # "image" role reference doesn't make sense for these
            # models. Instead, just re-use the same original reference
            # image (if the user provided one), or let a newly uploaded
            # one (attached during this review turn) take its place.
            reference_images = state.get("reference_images", [])[:MAX_VIDEO_REFERENCE_IMAGES]

        else:
            # Images: use the most recently generated image as the base
            # reference for the edit (this is the actual fix — the
            # previous version passed the whole result dict here, which
            # would have crashed the moment someone tried to edit).
            reference_images = []

            for generated in state.get("generated_images", []):
                job_id = extract_job_id(generated)
                if job_id:
                    reference_images.append(f"job:{job_id}")
                    break  # only need the latest one as the base reference

            # Allow the user to ALSO attach a new image at edit time,
            # up to the overall cap.
            new_uploads = state.get("reference_images", [])
            remaining_slots = max(MAX_IMAGE_REFERENCE_IMAGES - len(reference_images), 0)
            reference_images += new_uploads[:remaining_slots]

        creative_result = run_creative_workflow(
            user_intent=user_intent,
            reference_images=reference_images,
            edit_request=review.edit_request,
            final_prompt=state["final_prompt"],
            on_prompt_ready=on_prompt_ready,
        )

        if creative_result.get("generation_error"):

            reply = AIMessage(
                content=(
                    "Sorry, I couldn't update that this time.\n\n"
                    f"Error: {creative_result['generation_error']}\n\n"
                    "Please try again in a moment."
                )
            )

            return {
                **state,
                "messages": [reply],
            }

        generated_images = creative_result.get("generated_images", state.get("generated_images", []))
        generated_videos = creative_result.get("generated_videos", state.get("generated_videos", []))

        succeeded = (
            generation_succeeded(generated_videos, "_video_urls")
            if is_reel
            else generation_succeeded(generated_images, "_image_urls")
        )

        if succeeded:
            reply = AIMessage(
                content=(
                    "I've updated it based on your feedback.\n\n"
                    "Take a look and let me know if you'd like to make any more changes."
                )
            )
        else:
            reply = AIMessage(
                content=(
                    "This update didn't finish generating in the time I waited for it — "
                    "it may still complete in the background. Please check your "
                    "Higgsfield dashboard in a few minutes, or ask me to try again."
                )
            )

        return {
            "messages": [reply],
            "generated_images": generated_images,
            "generated_videos": generated_videos,
            "final_prompt": creative_result["final_prompt"],
            # Consumed — clear so a stale upload doesn't linger into the
            # next edit round.
            "reference_images": [],
        }


# -------------------------------------------------------
# Main Brain Node
# -------------------------------------------------------

def brain(state, on_prompt_ready=None):
    """
    on_prompt_ready is an optional callback(prompt: str) forwarded down
    into the creative workflow (see run_creative_workflow) so a caller
    like server.py can be notified of the Creative Director's prompt
    the moment it's ready, ahead of the final generated image/video.
    It's ignored entirely by the CLI (graphs/conversation_graph.py),
    which just calls brain(state) with the default of None.
    """

    messages = state["messages"]

    intent = extract_intent(messages)

    stage = update_conversation_stage(
        state["conversation_stage"],
        intent,
    )

    workflow_instruction = get_workflow_instruction(
        {
            **state,
            "conversation_stage": stage,
        },
        intent,
    )

    if stage == "ready_to_generate":
        return handle_generation(
            intent,
            state.get("reference_images", []),
            on_prompt_ready=on_prompt_ready,
        )

    if stage == "reviewing_image":
        return handle_review(state, on_prompt_ready=on_prompt_ready)

    return handle_collection(
        messages,
        intent,
        stage,
        workflow_instruction,
    )
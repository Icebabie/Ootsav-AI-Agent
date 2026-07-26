from graphs.creative_graph import creative_graph


def run_creative_workflow(
    user_intent: dict,
    reference_images: list[str] | None = None,
    edit_request: str | None = None,
    final_prompt: str = "",
    on_prompt_ready=None,
):
    """
    Execute creative_graph with initial state.

    on_prompt_ready, if given, is called exactly once with the Creative
    Director's final_prompt (a str) as soon as it's produced — i.e.
    right after the creative_director node finishes, but BEFORE the
    much slower image/video generator node starts.

    This lets a caller (e.g. the web UI in server.py) show the prompt to
    the user while generation is still running, instead of only finding
    out about it once everything is already done. It's implemented by
    streaming the graph's state after every node ("stream_mode=values")
    rather than only awaiting the final .invoke() result, and firing the
    callback the first time we see final_prompt populated while
    generated_images/generated_videos are still empty (i.e. right
    between creative_director and the generator node).
    """

    if reference_images is None:
        reference_images = []

    initial_state = {
        "user_intent": user_intent,
        "final_prompt": final_prompt,
        "generated_images": [],
        "generated_videos": [],
        "reference_images": reference_images,
        "edit_request": edit_request,
    }

    # What we started with — "" for a fresh generation, the previous
    # prompt for an edit request. Used below so on_prompt_ready fires
    # only once the Creative Director has actually produced a NEW
    # prompt, not immediately with the stale one still sitting in
    # initial_state (which stream_mode="values" yields as its very
    # first item, before creative_director has even run — confirmed
    # with a standalone LangGraph streaming test).
    original_prompt = final_prompt

    prompt_sent = False
    final_state = initial_state

    for state_update in creative_graph.stream(initial_state, stream_mode="values"):
        final_state = state_update

        current_prompt = state_update.get("final_prompt")
        prompt_changed = bool(current_prompt) and current_prompt != original_prompt

        if (
            on_prompt_ready is not None
            and not prompt_sent
            and prompt_changed
            and not state_update.get("generated_images")
            and not state_update.get("generated_videos")
        ):
            on_prompt_ready(current_prompt)
            prompt_sent = True

    return final_state
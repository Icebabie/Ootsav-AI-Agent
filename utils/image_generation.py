#utils/image_generation.py

import asyncio
from pprint import pprint

from utils.higgsfield_mcp_client import _extract_result_data, higgsfield_mcp

from config import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_IMAGE_QUALITY,
    DEFAULT_IMAGE_RESOLUTION,
    REFERENCE_MEDIA_ROLE,
)

# Confirmed via models_explore(action="get", model_id="gpt_image_2").
# If DEFAULT_IMAGE_MODEL ever changes, re-run that lookup — this list is
# model-specific and generate_image will reject anything not on it.
SUPPORTED_ASPECT_RATIOS = {"1:1", "4:3", "3:4", "16:9", "9:16", "3:2", "2:3"}

# Statuses that mean the job is done, one way or another. If the real
# server uses different wording, the printed poll output below will show
# it — add it here.
TERMINAL_STATUSES = {"completed", "failed", "ip_detected", "error", "cancelled"}

# Safety net: max number of polls and the delay used if the server
# doesn't tell us how long to wait (poll_after_seconds).
MAX_POLL_ROUNDS = 15
DEFAULT_POLL_DELAY_SECONDS = 4


def get_aspect_ratio(content_type: str) -> str:
    """
    Returns the appropriate aspect ratio based on the Instagram content
    type, constrained to what gpt_image_2 actually supports (no 4:5).
    """

    content_type = content_type.lower()

    if "story" in content_type:
        return "9:16"

    if "reel" in content_type:
        return "9:16"

    # gpt_image_2 has no 4:5 — 3:4 is the closest supported portrait
    # ratio for both regular posts and carousels.
    return "3:4"


def extract_job_id(generation_result_item) -> str | None:
    """
    Given ONE item from generate_image()'s/generate_video()'s result
    list (a dict like {"jobId": ..., "generation": {...}, ...}), pull out
    its job id as a plain string.

    This exists because nodes/brain.py's edit-request flow needs to pass
    a previously generated image back in as a reference (via the
    "job:<uuid>" convention _resolve_reference_media understands) — and
    the result list holds full result dicts, not bare id strings. Passing
    those dicts straight through as if they were reference-image strings
    was a real bug (item.startswith(...) on a dict would crash).
    """
    if not isinstance(generation_result_item, dict):
        return None

    job_id = generation_result_item.get("jobId")
    if job_id:
        return job_id

    generation = generation_result_item.get("generation")
    if isinstance(generation, dict):
        return generation.get("id")

    return None


async def _resolve_reference_media(item: str) -> str:
    """
    Turn one reference-image entry into a media_id/job_id usable in
    generate_image's `medias[].value`.

    Accepts:
      - "job:<uuid>"     -> a previous generation's job_id, used as-is
                            (this is the "edit the image I just made"
                            case — no upload needed at all)
      - "http(s)://..."  -> media_import_url
      - local file path  -> media_upload -> PUT bytes -> media_confirm
    """
    if item.startswith("job:"):
        return item.removeprefix("job:")

    if item.startswith("http://") or item.startswith("https://"):
        return await higgsfield_mcp.import_url(item)

    return await higgsfield_mcp.upload_local_file(item)


def _find_job_ids(data) -> list[str]:
    """
    generate_image's response shape isn't documented in the input
    schema (only inputSchema is exposed via list_tools), so this walks
    the response looking for anything that looks like a job id, under
    any of the common key names. The raw response is printed either way
    so you can see exactly what came back and adjust if needed.

    Skips "notice"/"preset" keys entirely — Higgsfield sometimes returns
    a preset_recommendation notice instead of a job, which carries its
    own unrelated "id" field (the preset's id, not a job id). Walking
    into it caused a real bug: polling job_status on a preset id for the
    full timeout window since it was never a real job.

    Also skips "medias" — confirmed via a live run with a reference
    image: the submit response echoes the reference image back under
    params.medias[].data.id (the media_id, not a job id). Without this
    skip, that media_id got treated as a second "job", polled 15 times
    to a timeout, and cluttered generated_images with a bogus
    {"jobId": <media_id>, "status": "timed_out_after_polling"} entry
    alongside the real, successful result.
    """
    found = []
    keys_of_interest = {"jobId", "job_id", "id"}
    skip_keys = {"notice", "preset", "medias"}

    def _walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in skip_keys:
                    continue
                if key in keys_of_interest and isinstance(value, str):
                    found.append(value)
                else:
                    _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)

    _walk(data)
    return found


async def _poll_job(
    job_id: str,
    max_rounds: int = MAX_POLL_ROUNDS,
    default_delay: int = DEFAULT_POLL_DELAY_SECONDS,
) -> dict:
    """
    Polls job_status until the job reaches a terminal status (or we give
    up after max_rounds). The real response nests everything under
    data["generation"]["status"] (confirmed from a live run) rather than
    a top-level "status" key, so we check both to be safe.

    max_rounds/default_delay are parameterized so video generation (which
    takes much longer — ~60-180s per the docs) can reuse this with a
    longer budget instead of duplicating the polling logic.
    """
    for round_num in range(1, max_rounds + 1):
        status_result = await higgsfield_mcp.call_tool(
            "job_status", {"jobId": job_id, "sync": True}
        )
        data = _extract_result_data(status_result)
        generation = data.get("generation") if isinstance(data.get("generation"), dict) else data
        status = str(generation.get("status", "")).lower()

        print(f"  poll {round_num}/{max_rounds} — status={status or '(none)'}")

        if status in TERMINAL_STATUSES:
            return data

        if not status and "raw_text" in data:
            # Got something back that isn't the normalized shape at all
            # (likely an error) — no point keep polling that.
            return data

        delay = data.get("poll_after_seconds") or default_delay
        await asyncio.sleep(delay)

    return {"jobId": job_id, "status": "timed_out_after_polling"}


def _find_urls(data) -> list[str]:
    """
    Fallback URL scan: scans for any string value that looks like an
    http(s) URL, anywhere in the data. Used only when the authoritative
    shape _extract_primary_url() expects isn't present — see that
    function for why it's preferred.
    """
    found = []

    def _walk(node):
        if isinstance(node, dict):
            for value in node.values():
                _walk(value)
        elif isinstance(node, list):
            for item in node:
                _walk(item)
        elif isinstance(node, str) and node.startswith(("http://", "https://")):
            found.append(node)

    _walk(data)
    return found


def _extract_primary_url(data: dict) -> str | None:
    """
    Pull out THE one URL that actually points at the finished
    image/video, instead of every http(s)-looking string anywhere in
    the completed job (which is what _find_urls() does, and which was
    the real cause of the frontend showing nothing / the wrong thing —
    a completed job's data also contains reference-image URLs, a small
    "_min.webp" thumbnail, etc., all mixed in together).

    Confirmed from a real completed job's raw output: the actual result
    lives at generation.results.rawUrl (with a smaller generation.
    results.minUrl thumbnail alongside it — intentionally NOT used
    here). Falls back to the old blind scan only if that exact shape
    isn't there, since Higgsfield's output schema isn't formally
    documented and could differ for other models.
    """
    generation = data.get("generation") if isinstance(data.get("generation"), dict) else data
    results = generation.get("results") if isinstance(generation, dict) else None

    if isinstance(results, dict):
        raw_url = results.get("rawUrl") or results.get("raw_url") or results.get("url")
        if raw_url:
            return raw_url

    urls = _find_urls(data)
    return urls[0] if urls else None


def generation_succeeded(results, url_key: str) -> bool:
    """
    Check whether a generate_image()/generate_video() result list
    actually finished successfully, rather than assuming it did.

    This exists because the brain previously always said "generated
    successfully" regardless of outcome — including when a job timed
    out after polling (status stuck at "timed_out_after_polling") or
    came back as an unresolved notice (e.g. a preset recommendation with
    no job at all). Callers should use this before telling the user
    their image/video is ready.

    url_key is "_image_urls" or "_video_urls" (the convenience key
    _generate_image_async/_generate_video_async attach when a result URL
    was found).
    """
    if not results:
        return False

    for item in results:
        if not isinstance(item, dict):
            continue

        if item.get(url_key):
            return True

        generation = item.get("generation") if isinstance(item.get("generation"), dict) else item
        status = str(generation.get("status", "")).lower()
        if status == "completed":
            return True

    return False


async def _generate_image_async(
    prompt: str,
    content_type: str,
    reference_images: list[str] | None = None,
):
    """
    Generate image(s) via the Higgsfield MCP server:
      1. resolve any reference images to media_ids / job_ids
      2. call generate_image
      3. poll job_status until the job(s) finish
      4. return the final result(s)
    """

    if reference_images is None:
        reference_images = []

    aspect_ratio = get_aspect_ratio(content_type)
    if aspect_ratio not in SUPPORTED_ASPECT_RATIOS:
        raise ValueError(
            f"Aspect ratio {aspect_ratio!r} isn't supported by "
            f"{DEFAULT_IMAGE_MODEL!r}. Supported: {sorted(SUPPORTED_ASPECT_RATIOS)}"
        )

    print("\n==============================")
    print("IMAGE GENERATION (Higgsfield MCP)")
    print("==============================")
    print(f"Model            : {DEFAULT_IMAGE_MODEL}")
    print(f"Aspect Ratio     : {aspect_ratio}")
    print(f"Resolution       : {DEFAULT_IMAGE_RESOLUTION}")
    print(f"Quality          : {DEFAULT_IMAGE_QUALITY}")
    print(f"Reference Images : {len(reference_images)}")
    print("==============================\n")

    medias = []
    for item in reference_images:
        print(f"Resolving reference: {item}")
        media_value = await _resolve_reference_media(item)
        medias.append({"value": media_value, "role": REFERENCE_MEDIA_ROLE})
        print(f"   -> {media_value}")

    params = {
        "model": DEFAULT_IMAGE_MODEL,
        "prompt": prompt,
        "aspect_ratio": aspect_ratio,
        "resolution": DEFAULT_IMAGE_RESOLUTION,
        "quality": DEFAULT_IMAGE_QUALITY,
    }

    if medias:
        params["medias"] = medias

    print("\nGeneration Params")
    pprint(params)
    print()

    try:
        submit_data = await higgsfield_mcp.generate_image(
            model=params["model"],
            prompt=params["prompt"],
            aspect_ratio=params["aspect_ratio"],
            medias=medias or None,
            resolution=DEFAULT_IMAGE_RESOLUTION,
            quality=DEFAULT_IMAGE_QUALITY,
        )

        print("Raw submit response")
        pprint(submit_data)
        print()

        job_ids = _find_job_ids(submit_data)

        if not job_ids:
            print(
                "Couldn't find a job id in the response above — "
                "returning the raw submit response as-is. Inspect the "
                "printed shape above and adjust _find_job_ids() if needed."
            )
            return submit_data

        results = []
        for job_id in job_ids:
            print(f"\nPolling job {job_id}...")
            final = await _poll_job(job_id)
            primary_url = _extract_primary_url(final)
            if primary_url:
                final["_image_urls"] = [primary_url]
            results.append(final)

        print("\nGeneration Finished\n")
        print("Final Result(s)")
        pprint(results)
        print()

        return results

    except Exception as e:
        print("\nImage generation failed.\n")
        print(e)
        raise


def generate_image(
    prompt: str,
    content_type: str,
    reference_images: list[str] | None = None,
):
    """
    Sync wrapper around the async MCP call, so existing LangGraph nodes
    (which call this synchronously) don't need to change.
    """

    return asyncio.run(
        _generate_image_async(prompt, content_type, reference_images)
    )
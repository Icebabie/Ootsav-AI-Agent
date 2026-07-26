#utils/video_generation.py

"""
Video/reel generation via the Higgsfield MCP server, mirroring
utils/image_generation.py's pattern (submit -> poll -> resolve URL).

IMPORTANT — before relying on this in production:
Sora 2 is confirmed NOT available in Higgsfield's MCP model catalog
(models_explore(action="search", query="sora", type="video") returned
zero results in testing). DEFAULT_VIDEO_MODEL in config.py is a
provisional pick (kling3_0_turbo) based on generate_video's own tool
description, not yet confirmed against that model's actual schema.
Run `python -m utils.higgsfield_mcp_client` and check the
models_explore(action="get", model_id=...) output for kling3_0_turbo,
kling3_0, seedance_2_0, and marketing_studio_video (and search for
"veo") before treating duration/role defaults here as final.
"""

import asyncio
from pprint import pprint

from utils.higgsfield_mcp_client import _extract_result_data, higgsfield_mcp
from utils.image_generation import (
    _resolve_reference_media,
    _find_job_ids,
    _extract_primary_url,
    _poll_job,
)

from config import (
    DEFAULT_VIDEO_MODEL,
    DEFAULT_VIDEO_ASPECT_RATIO,
    DEFAULT_REEL_DURATION_SECONDS,
    VIDEO_REFERENCE_MEDIA_ROLE,
    MAX_VIDEO_REFERENCE_IMAGES,
)

# Video jobs take much longer than images (docs: image ~10-20s, video
# ~60-180s), so poll with a longer budget than the image module uses.
MAX_VIDEO_POLL_ROUNDS = 40
DEFAULT_VIDEO_POLL_DELAY_SECONDS = 6


async def _generate_video_async(
    prompt: str,
    reference_image: str | None = None,
    duration_seconds: int | None = None,
):
    """
    Generate a reel/video via the Higgsfield MCP server:
      1. resolve the single reference image (if any) to a media_id/job_id
      2. call generate_video
      3. poll job_status until the job finishes
      4. return the final result
    """

    if duration_seconds is None:
        duration_seconds = DEFAULT_REEL_DURATION_SECONDS

    print("\n==============================")
    print("VIDEO GENERATION (Higgsfield MCP)")
    print("==============================")
    print(f"Model            : {DEFAULT_VIDEO_MODEL}")
    print(f"Aspect Ratio     : {DEFAULT_VIDEO_ASPECT_RATIO}")
    print(f"Duration         : {duration_seconds}s")
    print(f"Reference Image  : {'yes' if reference_image else 'none'}")
    print("==============================\n")

    medias = []
    if reference_image:
        print(f"Resolving reference: {reference_image}")
        media_value = await _resolve_reference_media(reference_image)
        medias.append({"value": media_value, "role": VIDEO_REFERENCE_MEDIA_ROLE})
        print(f"   -> {media_value}")

    params = {
        "model": DEFAULT_VIDEO_MODEL,
        "prompt": prompt,
        "aspect_ratio": DEFAULT_VIDEO_ASPECT_RATIO,
        "duration": duration_seconds,
    }

    if medias:
        params["medias"] = medias

    print("\nGeneration Params")
    pprint(params)
    print()

    try:
        submit_result = await higgsfield_mcp.call_tool(
            "generate_video", {"params": params}
        )
        submit_data = _extract_result_data(submit_result)

        print("Raw submit response")
        pprint(submit_data)
        print()

        # Higgsfield sometimes recognizes the prompt as matching one of
        # its own style presets and returns a *recommendation* instead of
        # submitting a job — e.g.:
        #   {"notice": {"type": "preset_recommendation",
        #                "data": {"preset": {"id": ...},
        #                         "retry_literal_with": {"declined_preset_id": ...}}}}
        # This isn't a job at all. The previous version didn't check for
        # this, so its generic job-id scanner picked up the *preset's*
        # "id" field and polled job_status on it for 40 rounds until it
        # timed out — since that id was never a real job. Detect this
        # notice explicitly and retry once, asking the server to
        # generate literally instead of using the preset.
        notice = submit_data.get("notice") if isinstance(submit_data, dict) else None
        if isinstance(notice, dict) and notice.get("type") == "preset_recommendation":
            declined_preset_id = (
                notice.get("data", {})
                .get("retry_literal_with", {})
                .get("declined_preset_id")
            )
            print(
                f"Server suggested a style preset instead of generating "
                f"literally (declined_preset_id={declined_preset_id}). "
                f"Retrying once, asking it to generate literally."
            )

            if declined_preset_id:
                params["declined_preset_id"] = declined_preset_id

            submit_result = await higgsfield_mcp.call_tool(
                "generate_video", {"params": params}
            )
            submit_data = _extract_result_data(submit_result)

            print("Raw submit response (after declining the preset)")
            pprint(submit_data)
            print()

        job_ids = _find_job_ids(submit_data)

        if not job_ids:
            print(
                "Couldn't find a job id in the response above — "
                "returning the raw submit response as-is. Inspect the "
                "printed shape above. If this looks like a validation "
                "error, it likely means DEFAULT_VIDEO_MODEL, the "
                "aspect ratio, or the medias[].role in config.py doesn't "
                "match what this model actually accepts — re-run "
                "`python -m utils.higgsfield_mcp_client` to confirm."
            )
            return submit_data

        results = []
        for job_id in job_ids:
            print(f"\nPolling video job {job_id}...")
            final = await _poll_job(
                job_id,
                max_rounds=MAX_VIDEO_POLL_ROUNDS,
                default_delay=DEFAULT_VIDEO_POLL_DELAY_SECONDS,
            )
            primary_url = _extract_primary_url(final)
            if primary_url:
                final["_video_urls"] = [primary_url]
            results.append(final)

        print("\nVideo Generation Finished\n")
        print("Final Result(s)")
        pprint(results)
        print()

        return results

    except Exception as e:
        print("\nVideo generation failed.\n")
        print(e)
        raise


def generate_video(
    prompt: str,
    reference_images: list[str] | None = None,
    duration_seconds: int | None = None,
):
    """
    Sync wrapper around the async MCP call, so the LangGraph node can
    call this the same way it calls generate_image().

    reference_images is accepted as a list (matching the image module's
    convention) but capped to MAX_VIDEO_REFERENCE_IMAGES (1) — these
    image-to-video models only take a single reference image. Anything
    beyond the first is dropped, with a printed warning.
    """

    reference_images = reference_images or []

    if len(reference_images) > MAX_VIDEO_REFERENCE_IMAGES:
        print(
            f"Note: video generation only supports "
            f"{MAX_VIDEO_REFERENCE_IMAGES} reference image(s); "
            f"ignoring {len(reference_images) - MAX_VIDEO_REFERENCE_IMAGES} extra."
        )

    reference_image = reference_images[0] if reference_images else None

    return asyncio.run(
        _generate_video_async(prompt, reference_image, duration_seconds)
    )
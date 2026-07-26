from utils.video_generation import generate_video
from utils.helpers import get_brand_reference_image
from config import MAX_VIDEO_REFERENCE_IMAGES


def video_generator(state):
    try:
        print("\n🎬 Video Generator running...\n")

        reference_images = state.get("reference_images", [])
        is_edit = bool(state.get("edit_request"))

        if not is_edit:
            # First generation only — see nodes/image_generator.py for
            # why edits don't also get the raw brand image.
            brand_reference = get_brand_reference_image()
            if brand_reference and brand_reference not in reference_images:
                reference_images = [brand_reference] + reference_images

        if len(reference_images) > MAX_VIDEO_REFERENCE_IMAGES:
            print(f"Note: trimming reference images to {MAX_VIDEO_REFERENCE_IMAGES} for video generation.")
            reference_images = reference_images[:MAX_VIDEO_REFERENCE_IMAGES]

        result = generate_video(
            prompt=state["final_prompt"],
            reference_images=reference_images,
            duration_seconds=state["user_intent"].get("video_length_seconds"),
        )

        return {
            "generated_videos": result
        }
    except Exception as e:
        print(f"Error occurred while generating video: {e}")
        return {
            "generated_videos": [],
            "generation_error": str(e)
        }
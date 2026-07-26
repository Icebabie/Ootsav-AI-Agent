from utils.image_generation import generate_image
from utils.helpers import get_brand_reference_image
from config import MAX_IMAGE_REFERENCE_IMAGES


def image_generator(state):
    try:
        print("\n🖼 Image Generator running...\n")

        reference_images = state.get("reference_images", [])
        is_edit = bool(state.get("edit_request"))

        if not is_edit:
            # First generation only — an edit already has the previously
            # generated image passed in as its reference (see
            # nodes/brain.py's handle_review), so stacking the raw brand
            # image on top of that would just confuse the edit about
            # what it's actually editing.
            brand_reference = get_brand_reference_image()
            if brand_reference and brand_reference not in reference_images:
                reference_images = [brand_reference] + reference_images

        if len(reference_images) > MAX_IMAGE_REFERENCE_IMAGES:
            print(f"Note: trimming reference images to {MAX_IMAGE_REFERENCE_IMAGES}.")
            reference_images = reference_images[:MAX_IMAGE_REFERENCE_IMAGES]

        result = generate_image(
            prompt=state["final_prompt"],
            content_type=state["user_intent"]["content_type"],
            reference_images=reference_images,
        )

        return {
            "generated_images": result
        }
    except Exception as e:
        print(f"Error occurred while generating image: {e}")
        return {
            "generated_images": [],
            "generation_error": str(e)
        }
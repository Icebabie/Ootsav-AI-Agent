from utils.image_generation import generate_image
from config import MAX_IMAGE_REFERENCE_IMAGES


def image_generator(state):
    try:
        print("\n🖼 Image Generator running...\n")

        reference_images = state.get("reference_images", [])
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
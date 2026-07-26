#utils/helpers.py

"""
Small shared helpers. Currently just the hardcoded "brand reference
image" lookup — see config.BRAND_REFERENCE_IMAGE_PATH for how to set
which file this points to.
"""

from config import BRAND_REFERENCE_IMAGE_PATH


def get_brand_reference_image() -> str | None:
    """
    Return the path (as a string) to the hardcoded brand reference
    image, or None if the file hasn't been placed there yet.
    """
    if BRAND_REFERENCE_IMAGE_PATH.is_file():
        return str(BRAND_REFERENCE_IMAGE_PATH)
    return None
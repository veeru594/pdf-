import anthropic

from app.config import settings
from app.models import AIImageResult, RawPDFData

_client = None

def get_client():
    global _client
    if _client is None:
        if not settings.anthropic_api_key or settings.anthropic_api_key == "your_api_key_here":
            raise ValueError("ANTHROPIC_API_KEY is not set in .env file.")
        _client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    return _client


def analyze_images(raw: RawPDFData) -> AIImageResult:
    """No API call — image metadata from the raw PDF extraction. Visual scoring
    happens in native_scorer's single Claude call, which sees the rendered pages."""
    imgs = raw.images
    images_available = bool(raw.rendered_pages)

    return AIImageResult(
        logo_assessment="present" if imgs.has_logo else "absent",
        logo_note=f"Logo detected at {imgs.logo_position}" if imgs.has_logo else "No raster logo extracted",
        signature_assessment="present" if imgs.has_signature else "absent",
        signature_note=f"Signature detected at {imgs.signature_position}" if imgs.has_signature else "No raster signature extracted",
        stamp_assessment="present" if imgs.has_stamp else "absent",
        images_available=images_available,
        reasoning=(
            f"Page renders available for visual analysis ({len(raw.rendered_pages)} pages)."
            if images_available
            else "No rendered pages — conservative scores will apply."
        ),
    )

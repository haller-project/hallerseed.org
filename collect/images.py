"""
    Reception of an uploaded photo: checks that it is an image, applies its
    orientation to the pixels, and re-encodes it without any metadata (EXIF,
    GPS, XMP, ICC, comments) before anything is written to disk.
"""
import io
import warnings

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from . import config

register_heif_opener()
Image.MAX_IMAGE_PIXELS = config.MAX_PIXELS
warnings.simplefilter("error", Image.DecompressionBombWarning)

FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "HEIF", "AVIF"}
JPEG_QUALITY = 92


class NotAnImage(ValueError):
    """The upload is not a usable photo; the message is shown to the user."""


def source_megapixels(data: bytes) -> float | None:
    """
        Resolution of the photo as taken, in megapixels, rounded (whole
        megapixels from 1 up, one decimal below): the pixel size recorded in
        the EXIF block when there is one (a browser or an app may have
        reduced the image since), else the size of the image. Nothing else
        is read from the metadata.
    """
    try:
        image = Image.open(io.BytesIO(data))
        w, h = image.size
        exif = image.getexif().get_ifd(0x8769)
        ew, eh = exif.get(0xA002), exif.get(0xA003)
        if isinstance(ew, int) and isinstance(eh, int) and w * h < ew * eh <= config.MAX_PIXELS:
            w, h = ew, eh
    except Exception:
        return None
    mpx = w * h / 1e6
    return float(round(mpx)) if mpx >= 1 else round(mpx, 1)


def clean(data: bytes) -> tuple[bytes, Image.Image]:
    """
        Returns the photo re-encoded as JPEG without metadata, upright, and the
        same image in grayscale reduced for the engine.
    """
    if len(data) > config.MAX_UPLOAD_BYTES:
        raise NotAnImage("The file is too large (30 MB at most).")
    try:
        image = Image.open(io.BytesIO(data))
        if image.format not in FORMATS:
            raise NotAnImage("Unsupported file type: send a JPEG, PNG, WebP or HEIC photo.")
        if image.width * image.height > config.MAX_PIXELS:
            raise Image.DecompressionBombError("too many pixels")
        image.load()
        image = ImageOps.exif_transpose(image)
    except NotAnImage:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise NotAnImage("The image is too large (60 megapixels at most).")
    except Exception:
        raise NotAnImage("This file could not be read as an image.")
    if min(image.size) < config.MIN_SIDE:
        raise NotAnImage("The image is too small to be read.")

    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    # A new image carries the pixels only: no metadata can follow
    pixels = Image.new(image.mode, image.size)
    pixels.paste(image)
    del image
    out = io.BytesIO()
    pixels.save(out, "JPEG", quality=JPEG_QUALITY)

    gray = pixels.convert("L")
    del pixels
    scale = config.READ_LONG_SIDE / max(gray.size)
    if scale < 1:
        gray = gray.resize((round(gray.width * scale), round(gray.height * scale)), Image.LANCZOS)
    return out.getvalue(), gray

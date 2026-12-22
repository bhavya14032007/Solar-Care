"""Validated media upload helper supporting Supabase Storage and local dev media fallback."""

import io
import uuid
from pathlib import Path
import requests
from PIL import Image, UnidentifiedImageError
from django.conf import settings
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from rest_framework.exceptions import ValidationError


ALLOWED_IMAGE_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def validate_and_read_image(uploaded_file) -> tuple[bytes, str, str]:
    """Validate uploaded image size and magic-header format using Pillow."""
    if uploaded_file is None:
        raise ValidationError({"image": "An image file is required."})

    if uploaded_file.size > settings.MAX_UPLOAD_IMAGE_BYTES:
        raise ValidationError({"image": "Image file size must not exceed 10 MB."})

    raw_bytes = uploaded_file.read()
    if not raw_bytes:
        raise ValidationError({"image": "Uploaded image file is empty."})

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img_format_check:
            fmt = (img_format_check.format or "").upper()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValidationError({"image": "Invalid or corrupted image file."}) from exc

    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError(
            {"image": "Unsupported image format. Please upload JPEG, PNG, or WEBP."}
        )

    ext = ALLOWED_IMAGE_FORMATS[fmt]
    mime_type = f"image/{'jpeg' if ext == 'jpg' else ext}"
    return raw_bytes, ext, mime_type


def upload_validated_image(uploaded_file, folder: str, request=None) -> tuple[str, bytes, str]:
    """Store validated image in Supabase Storage (when configured) or local MEDIA_ROOT."""
    raw_bytes, ext, mime_type = validate_and_read_image(uploaded_file)
    filename = f"{folder.strip('/')}/{uuid.uuid4().hex}.{ext}"

    if settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY:
        bucket = settings.SUPABASE_STORAGE_BUCKET
        upload_url = f"{settings.SUPABASE_URL}/storage/v1/object/{bucket}/{filename}"
        headers = {
            "Authorization": f"Bearer {settings.SUPABASE_SERVICE_ROLE_KEY}",
            "apikey": settings.SUPABASE_SERVICE_ROLE_KEY,
            "Content-Type": mime_type,
            "x-upsert": "true",
        }
        resp = requests.post(upload_url, headers=headers, data=raw_bytes, timeout=20)
        if resp.status_code in (200, 201):
            public_url = f"{settings.SUPABASE_URL}/storage/v1/object/public/{bucket}/{filename}"
            return public_url, raw_bytes, mime_type

    saved_path = default_storage.save(filename, ContentFile(raw_bytes))
    rel_url = f"{settings.MEDIA_URL.rstrip('/')}/{saved_path.lstrip('/')}"
    if request is not None:
        return request.build_absolute_uri(rel_url), raw_bytes, mime_type
    return rel_url, raw_bytes, mime_type

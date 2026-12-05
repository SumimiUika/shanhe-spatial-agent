"""Per-task uploads and locally produced crops."""

import hashlib
from pathlib import Path
import re


UPLOAD_CROP = re.compile(r"upload-crop-([0-9a-f]{32})-([0-9a-f]{16})")


def upload_artifact_path(asset_id, uploads):
    if not UPLOAD_CROP.fullmatch(asset_id):
        return None
    path = Path(uploads) / (asset_id + ".png")
    return path if path.is_file() else None


def crop_upload(source, bbox):
    from PIL import Image

    path = Path(source)
    if len(bbox) != 4 or not (0 <= bbox[0] < bbox[2] <= 1 and 0 <= bbox[1] < bbox[3] <= 1):
        raise ValueError("Crop needs normalized pixel bounds within [0, 1].")
    if not re.fullmatch(r"[0-9a-f]{32}", path.stem):
        raise ValueError("Upload has an invalid task identifier.")
    token = hashlib.sha256(repr(bbox).encode()).hexdigest()[:16]
    asset_id = "upload-crop-" + path.stem + "-" + token
    target = path.with_name(asset_id + ".png")
    with Image.open(path) as original:
        pixels = [round(value * side) for value, side in zip(bbox, (original.width, original.height) * 2)]
        if pixels[0] >= pixels[2] or pixels[1] >= pixels[3]:
            raise ValueError("Crop is smaller than a pixel.")
        if not target.is_file():
            pending = target.with_suffix(".stage")
            original.crop(pixels).save(pending, "PNG")
            pending.replace(target)
    return {"asset_id": asset_id, "parent_id": "uploaded-image", "bbox_normalized": bbox, "bbox_pixels": pixels}

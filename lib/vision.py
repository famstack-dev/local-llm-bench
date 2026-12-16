"""
Image support for vision scenarios.

A vision turn names an image file (PNG, JPG or PDF). This module encodes it
as a base64 data URL and wraps it in the OpenAI vision message format. A PDF
is first converted to PNG with the macOS tool sips, and the PNG is cached in
the temp directory.
"""

import base64
import os
import subprocess
import sys
import tempfile

MIME_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg"}


def load_image_as_base64(image_path):
    """Load an image file and return a base64 data URL for the OpenAI vision API."""
    if image_path.lower().endswith(".pdf"):
        image_path = _convert_pdf_to_png(image_path)

    ext = os.path.splitext(image_path)[1].lower()
    mime = MIME_TYPES.get(ext.lstrip("."), "image/png")

    with open(image_path, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    return f"data:{mime};base64,{b64}"


def _convert_pdf_to_png(pdf_path):
    """Convert a PDF to PNG using macOS sips. Returns the PNG path."""
    png_path = os.path.join(tempfile.gettempdir(), "llm-bench-" + os.path.basename(pdf_path) + ".png")
    if os.path.exists(png_path):
        return png_path  # Already converted
    try:
        subprocess.run(
            ["sips", "-s", "format", "png", pdf_path, "--out", png_path],
            capture_output=True, check=True,
        )
    except (subprocess.SubprocessError, FileNotFoundError) as e:
        print(f"  Warning: Could not convert PDF to PNG: {e}", file=sys.stderr)
        print("  Install sips (macOS built-in) or pre-convert PDFs to PNG.", file=sys.stderr)
        raise
    return png_path


def build_vision_message(text, image_data_url):
    """Build an OpenAI vision-format message with text and image."""
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": text},
            {"type": "image_url", "image_url": {"url": image_data_url}},
        ],
    }

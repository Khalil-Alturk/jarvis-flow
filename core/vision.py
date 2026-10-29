"""
Smart Jarvis - Screen understanding
-----------------------------------
Screenshots plus a Gemini vision model, used by the `look_at_screen` and
`click_on_screen` tools.

Gemini returns boxes as [ymin, xmin, ymax, xmax] normalized to 0-1000, so
coordinates are independent of the (downscaled) image we upload. The process
is made DPI-aware at startup (see main.py) so screenshot pixels and mouse
coordinates are the same physical pixels.
"""

import io
import json
import logging

from google.genai import types

from core.gemini_client import generate_content, response_text

logger = logging.getLogger(__name__)

MAX_UPLOAD_WIDTH = 1600


def capture_screen():
    """Returns (jpeg_bytes, (width, height)) of the primary screen."""
    import pyautogui

    shot = pyautogui.screenshot()
    size = shot.size
    if shot.width > MAX_UPLOAD_WIDTH:
        shot = shot.resize((MAX_UPLOAD_WIDTH, int(shot.height * MAX_UPLOAD_WIDTH / shot.width)))
    buf = io.BytesIO()
    shot.convert("RGB").save(buf, format="JPEG", quality=80)
    return buf.getvalue(), size


class Vision:
    def __init__(self, config):
        self.config = config

    def _ask(self, image: bytes, prompt: str, json_mode: bool = False) -> str:
        cfg = types.GenerateContentConfig(temperature=0.0)
        if json_mode:
            cfg.response_mime_type = "application/json"
        response = generate_content(
            self.config.gemini_api_key,
            self.config.get("assistant.vision_model", "gemini-3.6-flash"),
            [types.Part.from_bytes(data=image, mime_type="image/jpeg"), prompt],
            cfg,
            fallback_model=self.config.get("assistant.fallback_model"),
            timeout=float(self.config.get("assistant.request_timeout", 15.0)) + 10,
        )
        return response_text(response)

    def look(self, question: str) -> str:
        image, _ = capture_screen()
        prompt = (question or "Describe what is on the screen.") + \
            "\nAnswer concisely, as if speaking to the user. Mention specific names, titles and numbers you can read."
        return self._ask(image, prompt)

    def locate(self, target: str) -> tuple[int, int] | None:
        """Finds `target` on screen and returns its center in screen pixels, or None."""
        image, (width, height) = capture_screen()
        prompt = (
            f'Find the UI element the user means by: "{target}".\n'
            'Return JSON: {"found": true, "box_2d": [ymin, xmin, ymax, xmax]} with coordinates normalized to 0-1000, '
            'or {"found": false} if it is not visible.'
        )
        text = self._ask(image, prompt, json_mode=True)
        try:
            data = json.loads(text.strip().removeprefix("```json").removesuffix("```"))
        except ValueError:
            logger.warning(f"Vision returned non-JSON: {text[:200]}")
            return None
        if isinstance(data, list):
            data = data[0] if data else {}
        box = data.get("box_2d") or data.get("box")
        if not data.get("found", bool(box)) or not box or len(box) != 4:
            return None
        ymin, xmin, ymax, xmax = (float(v) for v in box)
        x = int((xmin + xmax) / 2 / 1000 * width)
        y = int((ymin + ymax) / 2 / 1000 * height)
        return x, y

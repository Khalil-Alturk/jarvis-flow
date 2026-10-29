"""
Example Smart Jarvis plugin.

Any `plugins/*.py` file with a `register(toolbox)` function is loaded at
startup. Each tool you add becomes available to the assistant: Gemini sees
its name, description and parameter schema and calls it when appropriate.
Return a short string describing the outcome; raise `ActionError` to report
a failure the assistant should relay to the user.
"""

import random

from core.hands import ActionError


def register(toolbox):
    def roll_dice(sides: int = 6, count: int = 1) -> str:
        if not (2 <= sides <= 1000 and 1 <= count <= 20):
            raise ActionError("I can roll 1 to 20 dice with 2 to 1000 sides.")
        rolls = [random.randint(1, sides) for _ in range(count)]
        return f"Rolled {rolls} (total {sum(rolls)})."

    toolbox.add(
        "roll_dice",
        "Roll one or more dice.",
        {
            "type": "object",
            "properties": {
                "sides": {"type": "integer", "description": "Sides per die (default 6)."},
                "count": {"type": "integer", "description": "Number of dice (default 1)."},
            },
        },
        roll_dice,
    )

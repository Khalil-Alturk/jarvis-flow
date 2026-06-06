def register_plugin():
    return {
        "name": "example_system_control",
        "description": "Handles basic system commands like volume control.",
        "intents": ["set_volume", "mute"]
    }

def execute(intent: dict):
    """
    Called by Hands when the Brain routes an intent to this plugin.
    """
    print(f"Example Plugin executing intent: {intent}")

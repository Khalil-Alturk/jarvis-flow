"""
Smart Jarvis - Runtime wiring
-----------------------------
Builds every backend component, connects them, and owns their lifecycle.
The GUI receives this object and talks to the backend only through it.

    jarvis = Jarvis(config)
    jarvis.start()     # opens the mic, starts wake word, dictation, browser bridge
    ...
    jarvis.shutdown()
"""

import logging

from core.audio import AudioHub
from core.brain import Brain
from core.browser_bridge import BrowserBridge
from core.dictation import Dictation
from core.ear import Ear
from core.hands import Hands
from core.learning import CorrectionLearner
from core.memory import Memory
from core.mouth import Mouth
from core.scenarios import ScenarioManager
from core.state import AppState
from core.stt import SpeechToText
from core.timer_manager import TimerManager
from core.tools import ToolBox
from core.vision import Vision

logger = logging.getLogger(__name__)


class Jarvis:
    def __init__(self, config, app_state: AppState | None = None, scenarios: ScenarioManager | None = None):
        self.config = config
        self.state = app_state or AppState()
        self.scenarios = scenarios or ScenarioManager()

        self.audio = AudioHub(config)
        self.stt = SpeechToText(config)
        self.mouth = Mouth(config)
        self.hands = Hands()
        self.memory = Memory()
        self.timers = TimerManager(mouth=self.mouth, app_state=self.state)
        self.bridge = BrowserBridge()
        self.vision = Vision(config)
        self.toolbox = ToolBox(self.hands, self.timers, self.memory, bridge=self.bridge, vision=self.vision,
                               scenarios=self.scenarios, mouth=self.mouth)
        self.toolbox.load_plugins()
        self.brain = Brain(config, self.toolbox, self.mouth, self.state, scenarios=self.scenarios, memory=self.memory)
        self.learner = CorrectionLearner(config, self.state)
        self.ear = Ear(config, self.audio, self.stt, self.brain, self.state, self.mouth)
        self.dictation = Dictation(config, self.audio, self.stt, self.hands, self.state,
                                   brain=self.brain, mouth=self.mouth, learner=self.learner)
        self.ear.blocked = lambda: self.dictation.is_recording

    def start(self):
        logger.info("Starting Smart Jarvis backend...")
        if not self.config.gemini_api_key:
            self.state.notify_event("error", "No Gemini API key set. Open Settings and add one.")
        self.audio.start()
        self.bridge.start()
        self.ear.start()
        self.dictation.start()
        if self.state.status == "Starting":
            self.state.status = "Idle"
        logger.info("Smart Jarvis is ready.")

    def talk(self):
        """Starts a voice command without the wake word."""
        self.ear.trigger()

    def run_text_command(self, text: str):
        """Runs a typed command through the same pipeline as a spoken one (blocking)."""
        return self.brain.process_command(text)

    def shutdown(self):
        logger.info("Shutting down...")
        from core import cursor_fx

        for step in (self.dictation.stop, self.ear.stop, self.mouth.stop, self.audio.stop, self.bridge.stop,
                     cursor_fx.restore_cursor):
            try:
                step()
            except Exception as e:
                logger.debug(f"Shutdown step failed: {e}")

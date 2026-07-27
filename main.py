"""
Smart Jarvis - Main Application Entry Point
--------------------------------------------
This module serves as the primary entry point for the Smart Jarvis voice assistant.
It loads configuration, initializes the core backend services in a background thread,
and starts the CustomTkinter-based Graphical User Interface (GUI) on the main thread.
"""

import logging
from dotenv import load_dotenv
import threading

# Configure system-wide logging format
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Load environment variables from default locations
load_dotenv()
load_dotenv("config/.env")

# Import system modules
from core.ear import Ear
from core.brain import Brain
from core.hands import Hands
from core.memory import Memory
from core.mouth import Mouth
from core.server import start_server_thread
from core.state import AppState
from core.scenarios import ScenarioManager
from core.config_loader import Config
from gui.app import App

def run_backend(app_state, scenario_manager, config):
    """
    Initializes and runs the Jarvis backend components.
    
    This function is executed inside a daemon thread to prevent blocking
    the GUI loop. It sets up the speech engine, wake-word detector,
    hands automation library, local text-to-speech, and begins listening.
    
    Parameters:
        app_state (AppState): Thread-safe system status manager.
        scenario_manager (ScenarioManager): Manager for custom execution sequences.
        config (Config): Configuration manager reading from settings.yaml.
    """
    logger.info("Initializing Jarvis Flow Backend...")
    
    # Initialize Core Modules
    memory = Memory(config=config)
    
    from core.timer_manager import TimerManager
    timer_manager = TimerManager(app_state=app_state)
    
    hands = Hands(timer_manager=timer_manager)
    mouth = Mouth()
    
    # Pass mouth reference to timer_manager for spoken expiry alerts
    timer_manager.mouth = mouth
    
    # Initialize the LLM intent processing engine
    brain = Brain(
        memory=memory,
        hands=hands,
        mouth=mouth,
        app_state=app_state,
        scenario_manager=scenario_manager,
        config=config
    )
    
    # Initialize Speech-To-Text engines
    from core.whisper_engine import WhisperEngine
    whisper_engine = WhisperEngine(config=config, app_state=app_state)
    
    # Initialize continuous wake word listener
    ear = Ear(brain=brain, app_state=app_state, config=config, whisper_engine=whisper_engine)
    
    # Initialize hotkey dictation system (Ctrl+Alt)
    from core.whisperflow import WhisperFlow
    whisper_flow = WhisperFlow(app_state=app_state, config=config, whisper_engine=whisper_engine, brain=brain)
    
    # Start the WebSockets bridge server for Chrome DOM manipulation
    start_server_thread()
    
    logger.info("Jarvis Flow is now listening...")
    try:
        ear.start_listening()
    except Exception as e:
        logger.error(f"Backend stopped due to an error: {e}")

def main():
    """
    Main application setup and startup.
    
    Loads configuration settings, creates system status objects,
    spawns the backend daemon thread, and kicks off the GUI on the main thread.
    """
    logger.info("Starting Jarvis Flow GUI...")
    
    # Initialize thread-safe configuration and global app state
    app_state = AppState()
    scenario_manager = ScenarioManager()
    config = Config()
    
    # Start the backend services in a background daemon thread
    backend_thread = threading.Thread(
        target=run_backend,
        args=(app_state, scenario_manager, config),
        daemon=True
    )
    backend_thread.start()
    
    # Initialize and execute GUI main loop (must run on the main thread)
    app = App(app_state, scenario_manager, config)
    
    def on_closing():
        logger.info("Initiating graceful shutdown...")
        import os
        app.destroy()
        os._exit(0)
        
    app.protocol("WM_DELETE_WINDOW", on_closing)
    app.mainloop()

if __name__ == "__main__":
    main()

"""
Smart Jarvis - Speech-To-Text Engine
------------------------------------
This module manages audio transcription. It implements a unified `WhisperEngine`
capable of routing audio files or raw PCM buffers to:
1. Local `faster-whisper` (utilizing C++ and optimized ONNX runtimes).
2. Cloud OpenAI Whisper API.
3. Cloud Deepgram Nova-2 API (optimized for high speed and low latency).
It also listens to configuration changes to reload local models on demand.
"""

import logging
import threading
import os
import tempfile
from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)

class WhisperEngine:
    """
    WhisperEngine abstracts STT providers. Subscribes to settings callbacks
    to rebuild model resources when the local model configuration updates.
    """
    
    def __init__(self, config, app_state=None):
        """
        Initializes the WhisperEngine and sets up the observer subscription.
        
        Parameters:
            config (Config): Configuration settings loader.
            app_state (AppState): Global status manager.
        """
        self.config = config
        self.app_state = app_state
        self.model = None
        self.current_model_name = None
        self.is_loading = False
        
        # Cache API clients to avoid SSL handshake overhead
        self._openai_client = None
        self._openai_key = None
        self._deepgram_client = None
        self._deepgram_key = None
        
        # Subscribe to reload engine resources when settings edit
        self.config.subscribe(self._on_config_change)
        self.reload_model()

    def _on_config_change(self):
        """
        Triggered when configuration is updated. Checks if local model sizing
        has altered and commands a rebuild.
        """
        if self.config.whisper_mode == "local" and self.config.whisper_model != self.current_model_name:
            self.reload_model()

    def reload_model(self):
        """
        Loads the local Faster-Whisper model in a background thread to prevent GUI lockups.
        """
        if self.config.whisper_mode != "local":
            self.model = None
            self.current_model_name = None
            return

        model_name = self.config.whisper_model
        
        def _load():
            self.is_loading = True
            if self.app_state:
                self.app_state.status = f"Loading Faster-Whisper ({model_name})..."
                
            logger.info(f"Loading Faster-Whisper local model: {model_name}...")
            try:
                # device="auto" utilizes CUDA GPU acceleration if available, otherwise CPU.
                self.model = WhisperModel(model_name, device="auto", compute_type="default")
                self.current_model_name = model_name
                logger.info(f"Successfully loaded Faster-Whisper {model_name}.")
                if self.app_state:
                    self.app_state.status = "Idle"
            except Exception as e:
                logger.error(f"Failed to load Faster-Whisper model {model_name}: {e}")
                if self.app_state:
                    self.app_state.status = "Model Load Failed"
            finally:
                self.is_loading = False

        # Run model builder asynchronously
        threading.Thread(target=_load, daemon=True).start()

    def _get_language_arg(self) -> str | None:
        """
        Helper returning the ISO-639-1 language code (e.g. 'en') based on configurations.
        
        Returns:
            str: 2-letter language code or None.
        """
        langs = self.config.whisper_languages
        if not langs or "auto" in langs:
            return None
        if len(langs) == 1:
            lang = langs[0].lower()
            mapping = {"english": "en", "arabic": "ar", "french": "fr", "spanish": "es", "german": "de"}
            return mapping.get(lang, lang[:2])
        return None

    def transcribe_file(self, filepath: str) -> str:
        """
        Transcribes an audio WAV file using the configured STT mode.
        
        Parameters:
            filepath (str): Path to WAV file on disk.
            
        Returns:
            str: Transcribed text output, or empty string.
        """
        if self.is_loading:
            logger.warning("Local Whisper model is currently loading, cannot transcribe yet.")
            return ""

        # Validate minimum duration to avoid OpenAI 400 Bad Request
        import wave
        try:
            with wave.open(filepath, 'r') as wav_f:
                frames = wav_f.getnframes()
                rate = wav_f.getframerate()
                duration = frames / float(rate)
                if duration < 0.1:
                    logger.warning(f"Audio file is too short ({duration:.2f}s). Minimum is 0.1s. Skipping API call.")
                    return ""
        except Exception as e:
            logger.warning(f"Failed to check audio duration for {filepath}: {e}")

        mode = self.config.whisper_mode
        
        # 1. API TRANSCRIPTION (OPENAI WHISPER)
        if mode == "openai_api":
            import openai
            api_key = self.config.whisper_api_key or os.environ.get("OPENAI_API_KEY")
            if not api_key:
                logger.error("OpenAI API key missing for Whisper.")
                return ""
                
            if not self._openai_client or self._openai_key != api_key:
                self._openai_client = openai.OpenAI(api_key=api_key)
                self._openai_key = api_key
            client = self._openai_client

            try:
                with open(filepath, "rb") as audio_file:
                    kwargs = {"model": "whisper-1"}
                    lang_arg = self._get_language_arg()
                    if lang_arg:
                        kwargs["language"] = lang_arg
                        
                    transcript = client.audio.transcriptions.create(
                        file=audio_file,
                        **kwargs
                    )
                    return transcript.text.strip()
            except Exception as e:
                logger.error(f"OpenAI Whisper API failed: {e}")
                return ""

        # 2. API TRANSCRIPTION (DEEPGRAM NOVA-2)
        elif mode == "deepgram_api":
            from deepgram import DeepgramClient
            api_key = self.config.deepgram_api_key or os.environ.get("DEEPGRAM_API_KEY")
            if not api_key:
                logger.error("Deepgram API key missing.")
                return ""
                
            if not self._deepgram_client or self._deepgram_key != api_key:
                self._deepgram_client = DeepgramClient(api_key=api_key)
                self._deepgram_key = api_key
            deepgram = self._deepgram_client

            try:
                with open(filepath, "rb") as audio_file:
                    buffer_data = audio_file.read()

                options = {
                    "model": "nova-2",
                    "smart_format": True
                }
                
                lang_arg = self._get_language_arg()
                if lang_arg:
                    options["language"] = lang_arg
                else:
                    options["detect_language"] = True

                # Transcribe using Deepgram REST Client
                response = deepgram.listen.v1.media.transcribe_file(
                    request=buffer_data,
                    **options
                )
                return response.results.channels[0].alternatives[0].transcript.strip()
                
            except Exception as e:
                logger.error(f"Deepgram Nova-2 API failed: {e}")
                return ""
        
        # 3. LOCAL TRANSCRIPTION (FASTER-WHISPER ONNX RUNTIME)
        else:
            if not self.model:
                logger.error("Local Faster-Whisper model is not loaded.")
                return ""
                
            try:
                kwargs = {}
                lang_arg = self._get_language_arg()
                if lang_arg:
                    kwargs["language"] = lang_arg
                    
                # C++ optimization allows high-speed local translation
                segments, info = self.model.transcribe(filepath, beam_size=5, **kwargs)
                text = "".join([segment.text for segment in segments])
                return text.strip()
            except Exception as e:
                logger.error(f"Local Faster-Whisper transcription failed: {e}")
                return ""

    def transcribe_audio_data(self, audio_data: bytes, sample_rate: int = 16000) -> str:
        """
        Helper method to transcribe raw PCM audio buffers by saving them
        to a temporary WAV file first.
        
        Parameters:
            audio_data (bytes): Raw 16-bit PCM mono bytes.
            sample_rate (int): Audio sample rate.
            
        Returns:
            str: Transcribed text outcome.
        """
        import soundfile as sf
        import numpy as np
        
        # Parse byte array to 16-bit integer array
        audio_np = np.frombuffer(audio_data, dtype=np.int16)
        
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            temp_path = f.name
            
        try:
            sf.write(temp_path, audio_np, sample_rate)
            return self.transcribe_file(temp_path)
        finally:
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except:
                    pass

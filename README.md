# Smart Jarvis

Smart Jarvis is a voice assistant and push-to-talk dictation tool for Windows. Say "Hey Jarvis" to open apps and websites, control media and windows, set timers, look at your screen, or drive your browser. Hold a hotkey to dictate text into any app.

Everything runs on your PC except the AI calls, which go to Google's Gemini API (and optionally Deepgram for speech recognition). Gemini handles the assistant, speech-to-text, text-to-speech and screen understanding.

## Features

- **Wake word.** openWakeWord listens locally for "Hey Jarvis". Command audio is only sent to the speech service after the wake word, or when you press Talk.
- **Voice and typed commands.** Commands go through Gemini function calling over a set of tools. A local fast path handles common phrases such as "pause", "volume up" or "what time is it" without a network round trip.
- **Push-to-talk dictation.** Hold Ctrl+Alt in any app, speak, release. The text is transcribed and pasted into the focused field, and your clipboard is restored afterwards.
- **Dictation cleanup.** Instant local formatting (snippets, a custom dictionary, capitalization), or smart formatting where Gemini rewrites the text in prose, code or custom style.
- **Learns from your corrections.** If you fix a misheard word in the text field within 15 seconds, the fix can be added to your dictionary. Guardrails reject rewrites and unrelated words.
- **Browser control.** A Chrome extension lets the assistant read pages, click, type, scroll and manage tabs.
- **Scenarios.** Save multi-step automations (speak, wait, open an app, type, click, media keys, shortcuts) and run them by name.
- **Timers and alarms, and long-term memory.** "Remember that my sister is called Sara" is saved to a local file and used in later conversations.
- **Plugins.** Drop a Python file into `plugins/` to add your own tools.
- **Windows packaging.** A standalone build and an installer script that adds Start Menu and Desktop shortcuts and an optional sign-in start.

## Requirements

- Windows 10 or 11
- Python 3.10 or newer. On Python 3.10 the Gemini SDK is pinned below 2.34, because newer versions require Python 3.11.
- A microphone
- An internet connection
- A Gemini API key from Google AI Studio: https://aistudio.google.com/apikey
- Google Chrome, only if you want browser control

## Quick start

1. Get the code and open a terminal in the project folder.

2. Create a virtual environment and install the dependencies:

   ```bat
   python -m venv .venv
   .venv\Scripts\activate
   python -m pip install -r requirements.txt
   ```

3. Add your API key. Either paste it into Settings in the app, or create `config/.env` with this line:

   ```
   GEMINI_API_KEY=your-key-here
   ```

4. Start the app:

   ```bat
   python main.py
   ```

5. Check that everything is set up correctly:

   ```bat
   python main.py --diagnose
   ```

   The command prints one line per check and exits with code 1 if a required check fails.

To run without the window (Ctrl+C quits), use `python main.py --no-gui`. Add `--verbose` for debug logging.

## Using Smart Jarvis

**Wake word.** Say "Hey Jarvis", pause briefly, then say your command. The default wake word is `hey_jarvis`, and you can turn it off in Settings. If the wake-word model fails to load, the app logs an error and voice commands still work through the Talk button.

**Talk button.** Starts one command without the wake word.

**Typed commands.** Type into the command box on the Dashboard. Typed commands go through the same pipeline as spoken ones.

**Dictation.** Click into any text field, hold **Ctrl+Alt**, speak, and release. Press **Esc** while holding to cancel. The hotkey is set by `dictation.hotkey` (see Configuration).

Example commands:

| Say | What happens |
|---|---|
| "What time is it?" | Answered locally from the fast path |
| "Pause the music" / "Volume up" | Sends the media key |
| "Open Spotify" | Opens the app by name, searching the Start Menu |
| "Open YouTube" | Opens youtube.com |
| "Search YouTube for lo-fi beats" | Opens YouTube search results |
| "Set a timer for ten minutes" | Starts a countdown; the chime plays and the label is spoken |
| "Set an alarm for 7:30" | Sets an alarm for the next 07:30 |
| "Minimize this window" | Minimizes the active window |
| "Remember that my dog is named Max" | Saves the fact for later conversations |
| "What's on my screen?" | Takes a screenshot and answers from it |
| "Click the blue Send button" | Finds the button on screen and clicks it |
| "Read this page" | Reads the current browser tab (needs the extension) |
| "Run \<scenario name\>" | Runs a scenario you defined |

## Browser extension

The extension lets the assistant act inside Chrome.

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Click **Load unpacked** and select the `extension` folder in this project.
3. Keep Smart Jarvis running. The extension connects to the app at `ws://127.0.0.1:5050`.

The bridge listens on 127.0.0.1 only and accepts connections only from browser extensions, so web pages cannot connect to it.

After you update the project, open `chrome://extensions` and click the reload icon on Jarvis Connector.

## Configuration

Settings are stored in `config/settings.yaml`. The app writes this file itself when you save from the Settings page, and it is git-ignored. The annotated reference is `config/settings.yaml.example`.

| Section | What it controls |
|---|---|
| `gemini` | Gemini API key. `GEMINI_API_KEY` or `GOOGLE_API_KEY` in the environment or `config/.env` also work. |
| `assistant` | Models, fallback model, request timeout, thinking level, spoken replies, conversation length, extra instructions |
| `stt` | Speech-to-text provider (`gemini` or `deepgram`), models, language, how long to wait for the last words |
| `tts` | Voice output: `windows` (offline Windows voices, the default), `gemini` (neural voices), or `none` |
| `audio` | Microphone to use |
| `wake_word` | Wake word on or off, model, sensitivity threshold, timeouts |
| `dictation` | Hotkey, formatting (`instant` or `smart`), style (`prose`, `code` or `custom`), custom dictionary, correction learning, clipboard restore |
| `memory` | Use the saved facts on or off |

Default models:

| Purpose | Setting | Default |
|---|---|---|
| Assistant | `assistant.model` | `gemini-3.6-flash` |
| Assistant fallback | `assistant.fallback_model` | `gemini-3.5-flash-lite` |
| Vision (screen) | `assistant.vision_model` | `gemini-3.6-flash` |
| Streaming speech-to-text | `stt.gemini_live_model` | `gemini-3.5-transcribe-live` |
| Batch speech-to-text | `stt.gemini_batch_model` | `gemini-3.5-transcribe` |
| Gemini text-to-speech (optional) | `tts.gemini_model` | `gemini-3.8-flash-lite-tts` |

Deepgram Nova-3 is available as an alternative speech-to-text provider. Set `stt.provider: deepgram` and provide `DEEPGRAM_API_KEY` (or `stt.deepgram_api_key`).

If a settings file from Jarvis Flow v2 is found, it is migrated on first run. See "Upgrading from Jarvis Flow" below.

Long-term memory is stored in `config/memory.json`, which is also git-ignored.

## What the assistant can do

These are the tools the model can call. Plugins can add more.

| Area | Tools |
|---|---|
| Apps and web | `open_app`, `open_website`, `web_search` (Google, YouTube, Maps, Images) |
| Media and windows | `media_control`, `window_control`, `list_windows` |
| Input | `type_text`, `press_keys` |
| Time | `set_timer`, `set_alarm`, `list_timers`, `cancel_timers` |
| Memory | `remember`, `forget` |
| Screen (Gemini vision) | `look_at_screen`, `click_on_screen` |
| Browser (extension) | `browser_get_page`, `browser_click`, `browser_type`, `browser_scroll`, `browser_read`, `browser_tabs` |
| Automations | `run_scenario` |

## Privacy

- **Sent to Google (Gemini):** command audio while a command or dictation is being transcribed, the resulting text, the tool results the assistant reads, and screenshots when you ask it to look at or click something on screen. If you select Deepgram for speech-to-text, command audio goes to Deepgram instead.
- **Stays on your PC:** wake-word detection, settings, memory facts, scenarios, and logs.
- **Logs** in `logs/jarvis.log` include your commands and tool arguments. Share them with care.
- **Secrets:** your API keys live in `config/settings.yaml` or `config/.env`. Both are git-ignored. Do not commit them.

## Troubleshooting

Start with the health check:

```bat
python main.py --diagnose
```

Each check prints OK, WARN or FAIL with a plain-language explanation. The log file is `logs/jarvis.log`, and `--verbose` adds debug detail.

| Symptom | Likely cause and fix |
|---|---|
| "No Gemini API key set" | Add the key in Settings, or put `GEMINI_API_KEY=...` in `config/.env`. |
| Key rejected | The key is wrong or was revoked. Create a new one at https://aistudio.google.com/apikey. |
| "... is not available to this key (retired or misspelled)" | The model ID is retired or mistyped. Known retired IDs are upgraded automatically on startup. For others, set the current ID in `assistant.model` or the matching setting. |
| "Rate limit or quota reached" (429) | The request is retried with backoff, then sent to `assistant.fallback_model`. If all models are limited, wait a moment or check your Gemini quota. |
| "No microphone could be opened" | Windows is blocking microphone access. Go to Settings > Privacy & security > Microphone and allow desktop apps to use the microphone. |
| Microphone level is silent | The input is muted, or a different device is selected. Check the device in Windows Sound settings and `audio.microphone`. |
| Holding Ctrl+Alt types unexpected characters, or dictation does not start | On some keyboard layouts (including many international layouts), Ctrl+Alt is AltGr. Change `dictation.hotkey`, for example to `ctrl+shift` or `f9`. |
| Dictation does nothing in an app | If the target window runs as administrator, Windows does not let a normal app type into it. Run Smart Jarvis as administrator too, or dictate into a different window. |
| Browser extension "Not connected" | Load the `extension` folder (Developer mode, Load unpacked). Make sure Chrome is running and Smart Jarvis is running. After an update, click reload on the extension. |
| "Smart Jarvis is already running" | Only one instance can run at a time. Close the running copy first. |

## Architecture

```
 Microphone
     |
 AudioHub   one capture for everything, 16 kHz mono, 80 ms blocks
     |                                      |
 Ear: wake word "hey jarvis"            Dictation: hold Ctrl+Alt
 (openWakeWord, local)                  (pynput hotkey, Esc cancels)
     |                                      |
 Streaming STT  (Gemini Live or Deepgram; the provider's VAD ends the utterance)
     |                                      |
     |                       batch STT fallback if streaming fails or is empty
     |                                      |
 Brain                                  Instant formatting (local)
   1. scenario trigger?                 or smart formatting (Gemini)
   2. local fast path?                       |
   3. Gemini function calling           paste into the focused app
      over the ToolBox                  (clipboard restored)
     |                                      |
 Tools: apps, web, media, windows,      CorrectionLearner
 typing, timers, memory, screen,        (UI Automation, watches for 15 s)
 browser, scenarios, plugins
     |
 Reply: spoken (Mouth) and shown in the GUI
```

Module map:

| Module | Role |
|---|---|
| `main.py` | Entry point. Flags, logging, single-instance check, GUI or `--no-gui` |
| `core/runtime.py` | Builds and connects all components; start and shutdown |
| `core/audio.py` | `AudioHub`: opens the microphone once and shares it |
| `core/audio_devices.py` | Lists input devices |
| `core/ear.py` | Wake word and command capture; `trigger()` backs the Talk button |
| `core/dictation.py` | Push-to-talk: hotkey, streaming STT, paste with clipboard restore |
| `core/stt/` | `__init__.py` (facade with fallback), `base.py` (session interface), `gemini_live.py`, `deepgram_live.py`, `batch.py` |
| `core/brain.py` | Routes commands (scenarios, fast path, Gemini function calling); smart dictation formatting |
| `core/fast_path.py` | Exact local phrases that skip the model |
| `core/tools.py` | `ToolBox`: every action as a tool; loads plugins |
| `core/hands.py` | Windows automation: apps, windows, media keys, typing, shortcuts |
| `core/vision.py` | Screenshots and Gemini vision for look and click |
| `core/browser_bridge.py` | Local WebSocket server (127.0.0.1:5050) for the extension |
| `core/scenarios.py` | Scenario storage and execution (`config/scenarios.json`) |
| `core/timer_manager.py` | Timers and alarms on one scheduler thread |
| `core/memory.py` | Long-term facts (`config/memory.json`) |
| `core/mouth.py` | Text-to-speech: Windows SAPI, Gemini TTS, or none |
| `core/local_formatter.py` | Instant formatting: snippets, dictionary, capitalization |
| `core/learning.py` | Learns corrections from the text field via UI Automation |
| `core/gemini_client.py` | Shared Gemini client: retries, fallback model, readable errors |
| `core/config_loader.py` | Settings schema (`DEFAULTS`), dotted access, migration, retired-model upgrades |
| `core/state.py` | Thread-safe state and events shared with the GUI |
| `core/diagnostics.py` | Health checks (`--diagnose`) |
| `core/sound_fx.py`, `core/cursor_fx.py` | Sound effects and cursor feedback |
| `gui/` | CustomTkinter interface |
| `extension/` | Chrome extension (Manifest V3) |
| `plugins/` | Your extra tools |
| `installer/setup_windows.py`, `install.bat`, `build_exe.py`, `build.bat` | Windows setup and packaging |

## Plugins

Any `plugins/*.py` file that defines `register(toolbox)` is loaded at startup. Add tools with `toolbox.add(name, description, json_schema, handler)`. Return a short string describing the result, or raise `ActionError` to report a failure the assistant can read out.

`plugins/example_plugin.py` adds a dice roller:

```python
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
```

## Development

Install the development dependencies and run the tests:

```bat
python -m pip install -r requirements-dev.txt
python -m pytest tests -q
```

pytest is pinned below 9 because 9.x fails on Python 3.10.

Notes for contributors:

- Settings go through `DEFAULTS` in `core/config_loader.py`. Add a key there first, then document it in `config/settings.yaml.example`.
- Actions go through `ToolBox`. The fast path, scenarios and plugins call the same handlers the model does.
- Logs go to `logs/jarvis.log` (rotated). Uncaught errors from any thread are logged there too.

## Building the Windows app

To set everything up in one go, double-click `install.bat`. It installs the dependencies, offers to build the executable, creates Desktop and Start Menu shortcuts, offers to start the app at sign-in, and offers to run the health check.

To build by hand:

```bat
build.bat                    REM or: python build_exe.py
python build_exe.py --onefile
python build_exe.py --debug  REM keeps a console window for troubleshooting
```

The default build is a folder at `dist\SmartJarvis\SmartJarvis.exe`. Zip that whole folder to share it. Rebuilding replaces `dist\SmartJarvis`, so keep your settings file somewhere else.

The build does not include your API key, your `config/settings.yaml`, or `config/.env`. Enter the key in Settings after the first launch. The build puts the example settings, scenarios, snippets, plugins and the browser extension next to the executable.

To (re)create shortcuts or change sign-in startup without rebuilding:

```bat
python installer\setup_windows.py                REM shortcuts only
python installer\setup_windows.py --startup      REM also start at sign-in
python installer\setup_windows.py --no-startup   REM remove the sign-in entry
```

## Upgrading from Jarvis Flow

- Settings from Jarvis Flow v2 are migrated automatically on first run. If you want to keep the old file, back up `config/settings.yaml` first.
- Suspicious dictionary entries from v2 (unrelated rewrites such as "client" to "applied") are moved to `dictation.dictionary_disabled` and not deleted. Review them there.
- The OpenAI, Whisper (local and API), Gladia and Ollama providers have been removed. Use Gemini (default) or Deepgram for speech-to-text, and Gemini for the assistant.
- The old `JarvisFlow` sign-in entry and the "Jarvis Flow" shortcuts are removed by `installer\setup_windows.py`.

## License

No license file is included in this repository yet. Add a `LICENSE` file before you publish or distribute the project.

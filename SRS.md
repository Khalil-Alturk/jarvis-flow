# Software Requirements Specification (SRS) & Codebase Navigation Guide
## Project: Smart Jarvis (Jarvis Flow)

---

## 1. System Overview & Architecture

**Smart Jarvis** is a local-first, premium AI voice assistant and smart dictation utility designed for Windows. It provides users with natural voice control, smart dictation capabilities, native OS automation, and browser control.

### High-Level Architectural Flow
```
                     [Voice Commands]
                            │
                            ▼
                    ┌──────────────┐
                    │  Ear Module  │ (Continuous Wake Word Listener)
                    └──────┬───────┘
                           │
                           ▼
                    ┌──────────────┐
                    │ Whisper STT  │ (Local Faster-Whisper, OpenAI API, or Deepgram API)
                    └──────┬───────┘
                           │
                           ▼
                    ┌──────────────┐
                    │  Brain (LLM) │ (Intent Classifier / Formatting Engine)
                    └──────┬───────┘
                           │
            ┌──────────────┴──────────────┐
            ▼                             ▼
   ┌────────────────┐            ┌─────────────────┐
   │  Hands Module  │            │ Chrome Bridge   │ (WebSockets/HTTP server)
   │ (OS Keyboard,  │            │ (DOM Extraction,│
   │ Window Focus,  │            │  Web Automation)│
   │ Visual Click)  │            └─────────────────┘
   └────────────────┘
```

The application separates concerns across background workers and a CustomTkinter GUI using a thread-safe state machine. A secondary pipeline manages smart dictation:

```
[Hold Ctrl+Alt] ---> [Record audio via SoundDevice] ---> [Release hotkey]
                                                              │
                                                              ▼
[Virtual Paste] <─── [Brain.format_dictation (LLM)] <─── [Transcribe (STT)]
       │
       ▼
[Start UIA Polling (15s)] ───► [Read edit control text] ───► [Detect corrections] ───► [Update Dictionary]
```

---

## 2. Core Feature Catalog

### 1. Wake Word Listener (Ear Module)
*   **Description**: Continuous, local audio monitoring for the wake-word (default: `hey_jarvis`). Upon detection, it pauses wake-word analysis, captures subsequent spoken command audio, routes it to the Speech-to-Text engine, and dispatches the transcribed string to the intent processing Brain.
*   **Conversation Loops**: Once activated, the assistant runs in a multi-turn conversation loop. It sounds a soft chime notification after executing a command and continues listening for follow-up inputs. It reverts to wake-word detection mode only after a silence timeout.
*   **Toggle Controls**: Allows turning wake-word listening on/off dynamically via the control panel or pausing it directly from the dashboard.
*   **Technologies**: `openwakeword` (ONNX model runtime), `speech_recognition` (pyaudio microphone capture).

### 2. Hotkey Dictation (WhisperFlow Module)
*   **Description**: Mimics Wispr Flow behaviors. By holding `Ctrl + Alt`, the user records audio system-wide. On key release, recording stops, the captured wav is transcribed, post-processed by the LLM formatting engine, copied to the system clipboard, and pasted directly into the active field.
*   **Silence & Hallucination Filtering**: Automatically discards common silence-induced hallucinations (e.g. *"you"*, *"thank you"*, *"yeah"*) to prevent trash characters from pasting.
*   **Abbreviation & Snippet Expansion**: Automatically intercepts transcripts matching keys in `snippets.json` (e.g. *"my signature"*) and expands them immediately, bypassing the LLM formatting step.
*   **Notepad Alt-Menu Fix**: Detects if text is being pasted into Windows 11 Notepad (`RichEditD2D` control) and automatically simulates an `Esc` key press to dismiss the annoying Alt-key shortcut tips menu triggered by releasing the keyboard hotkey.
*   **Technologies**: `pynput` (global hotkey listener), `sounddevice` / `soundfile` (audio capture), `pyperclip` (clipboard), `pyautogui` (paste simulation).

### 3. Unified Speech-To-Text (STT) Routing
*   **Description**: Translates audio WAV files or raw PCM buffers into clean text. It dynamically reloads models or switches backends at runtime when configuration shifts.
*   **Transcription Backends**:
    *   **Local Faster-Whisper**: Runs on local ONNX runtimes. Supports background model loading (e.g. `tiny`, `base`, `small`, `medium`, `large`) using daemon threads to keep the GUI responsive.
    *   **OpenAI Whisper API**: Performs cloud transcription via the `whisper-1` model using the user's OpenAI API key.
    *   **Deepgram Nova-2 API**: Low-latency REST API transcription with automatic language detection or targeted ISO-639-1 language selection.
*   **Technologies**: `faster_whisper`, `openai`, `deepgram-sdk`.

### 4. Intent Classification & LLM Brain
*   **Description**: Classifies text commands into structured JSON objects representing target system actions. It handles smart dictation prompts, visual fallbacks, and multi-threaded processing.
*   **LLM Providers**: Supports Gemini (`gemini-3.1-flash-lite`, `gemini-3.1-pro`), OpenAI (`gpt-4o`, `gpt-4o-mini`), and local Ollama server models (`llama3`, `gemma`, etc.).
*   **Smart Dictation Modes**:
    *   **Prose Mode**: Cleans up filler words, applies natural punctuation, structures lists, and reconciles user backtracks (e.g. *"make it tea, actually coffee"* -> *"coffee"*).
    *   **Code/Developer Mode**: Formats literal symbols, prevents ending periods, preserves snake_case/camelCase structures, and correctly translates shell commands.
    *   **Custom Mode**: Executes user-defined dictation prompts.
*   **Technologies**: `google-genai`, `openai`, `requests` (Ollama REST bridge).

### 5. OS Automation Engine (Hands Module)
*   **Description**: Simulates direct desktop interactions based on Brain instructions.
*   **Window Management**: Maximizes, minimizes, or closes application windows based on their title substring using pywinauto wrappers.
*   **App Launch & Window Focusing**: Opens desktop applications natively (Notepad, Chrome, Calculator, etc.). Before spawning a new instance, it scans running applications and brings the window to the foreground if already open.
*   **System Media Keys**: Simulates physical media playback keypresses (play, pause, next track, volume adjustment, mute) at the OS level using User32 DLL bindings.
*   **Technologies**: `pywinauto` (UIA backend desktop controls), `pyautogui` (mouse/keyboard events), Win32 API (`ctypes.windll.user32`).

### 6. Browser DOM Automation & Chrome Extension
*   **Description**: Integrates the desktop voice assistant with web pages currently active in Chrome/Brave.
*   **WebSocket/HTTP Server Bridge**: A background server running on port `5050` that handles CORS and exchanges commands with the web extension.
*   **Chrome Extension (Manifest V3)**: Uses a background service worker kept alive via alarms. The extension polls `/get_action` and delivers results back to `/post_result`.
*   **Content Scripts**: Executes operations inside web pages: clicking elements by CSS selector, typing into inputs, inserting text in `contenteditable` editors, scrolling pages smoothly, and extracting text.
*   **DOM Context Extraction**: Scrapes up to 100 interactive elements (tags, aria-labels, placeholder texts, href values, roles) and sends them to the Brain via `/post_dom` to supply Gemini with precise selectors.
*   **Smart URL Navigation**: Automatically intercepts any string resembling a URL in commands and triggers extension-based or system browser-based navigations.
*   **Technologies**: `http.server` (Python local server), Google Chrome Extension APIs (`chrome.scripting`, `chrome.tabs`, `chrome.alarms`).

### 7. UI Automation (UIA) Auto-Correction & Vocabulary Learning
*   **Description**: Automatically adds spelling overrides by watching what the user modifies right after dictation.
*   **Active Polling**: Starts a background thread immediately after a dictation paste, polling the active edit element for 15 seconds.
*   **Focus Stability**: Instantly aborts the polling loop if the user switches programs (checks process ID and window HWND changes) or changes input focus fields (verified via UIA `CompareElements`).
*   **Password Safety**: Checks `element.CurrentIsPassword` and terminates immediately if it detects a secure field.
*   **Edit Control Target Filters**: Limits evaluation to controls matching `UIA_EditControlTypeId`, `UIA_DocumentControlTypeId`, or `UIA_PaneControlTypeId`.
*   **Text Capture Fallbacks**: Extracts values using `IUIAutomationValuePattern` (standard input boxes) or `IUIAutomationTextPattern` (browsers and rich text elements). Falls back to reading the Scintilla class `Name` attribute.
*   **Diff Analysis**: Computes word alignments via `difflib.SequenceMatcher`. It isolates single-word corrections (exactly one word replaced by another) and discards deletions or punctuation shifts.
*   **Auto-Add & Persistence**: Saves learned overrides to `settings.yaml` and plays a soft notification chime.
*   **Technologies**: Windows UI Automation COM interfaces (`comtypes.gen.UIAutomationClient`).

### 8. System-Wide Cursor FX
*   **Description**: Gives users real-time visual feedback on what Jarvis is doing by modifying the mouse cursor system-wide.
*   **Operational States**:
    *   **Listening**: Arrow + spinning circle (`IDC_APPSTARTING`).
    *   **Transcribing**: Full hourglass spinner (`IDC_WAIT`).
    *   **Failure**: Slashed "no" circle (`IDC_NO`) for 1.5 seconds.
*   **Complete Slot Coverage**: Sets arrow, text insert (I-beam), and hand (link pointer) slots simultaneously to ensure the cursor state remains visible when hovering over text fields.
*   **Custom Cursors**: Automatically checks `config/cursors/` for `listening.ani` (animated), `transcribing.ani`, or `failed.ani` (static) files before defaulting to Windows cursor resources.
*   **Registry Safe Restoration**: Reverts all cursors back to standard registry defaults by calling Win32 SPI parameters.
*   **Technologies**: Win32 user32 pointers (`SetSystemCursor`, `SystemParametersInfoW`).

### 9. Zero-Dependency MCI Sound System
*   **Description**: Plays MP3 audio cues asynchronously without using heavy third-party audio drivers.
*   **Thread Safety**: Uses unique aliases containing thread identifiers to prevent audio device locking and command collisions.
*   **Audio Assets**: Activation (`actiavtion .mp3`), Deactivation (`deactivation.mp3`), and failure (`failed to generate.mp3`) cues.
*   **Technologies**: Win32 Multimedia API (`ctypes.windll.winmm.mciSendStringW`).

### 10. Floating Dynamic Island Overlay
*   **Description**: A pill-shaped widget that floats above the Windows taskbar, presenting status feedback and dictionary learning details.
*   **Visual Design**: Frameless window with transparent backgrounds, rounded corners, and subtle pulse animations.
*   **Real-time Indicators**:
    *   *Listening*: Pulsing red dot.
    *   *Transcribing*: Spinning ring.
    *   *Done / Failed*: Success checkmark / error mark with auto-hide timer.
*   **Learned Word Notices**: Showcases auto-correction notices (e.g. *Learned: "Zac" ➔ "Zack"*).
*   **Interactive Undo Callbacks**: Includes an **Undo** button. When clicked, it deletes the learned mapping from the custom dictionary settings.
*   **Technologies**: `customtkinter` (Toplevel frame), Win32 API (`SystemParametersInfoW` to query work areas excluding taskbars).

### 11. Custom Automation Scenarios Macro Builder
*   **Description**: Allows building sequential macros matching voice commands.
*   **Automation Step Types**:
    *   *speak*: Speaks text using the Text-to-Speech synthesizer.
    *   *wait*: Pauses execution for a decimal duration.
    *   *open_app*: Launches native applications.
    *   *navigate / open_tab*: Directs Chrome to specific web pages.
    *   *click / type*: Executes DOM operations in the browser.
    *   *media_control*: Issues native physical volume or playback key events.
*   **Scenario Editor**: A popup modal window that blocks background interaction, allowing users to configure names, voice triggers, and arrange steps.
*   **Technologies**: `customtkinter` CTkToplevel forms, JSON serializer.

### 12. Visual Fallback Click (VLM Fallback)
*   **Description**: Triggered if Jarvis cannot locate a button or icon natively.
*   **Process**:
    1. Captures a full screen screenshot.
    2. Sends the image to the Vision Language Model (VLM) with a target search prompt.
    3. The VLM returns a normalized bounding box `[ymin, xmin, ymax, xmax]` (0-1000).
    4. Jarvis translates coordinates into screen pixels and triggers mouse movements and clicks.
*   **Automatic Screenshot Fallback**: Captures a screenshot and appends it to the LLM context if two or more command failures occur consecutively.
*   **Technologies**: `pyautogui` (screenshot capture and coordinate clicking), VLM API (`google-genai` client).

---

## 3. Codebase Navigation Guide

This section describes where to locate and edit features in the codebase.

### Core Architecture & State

| Module Name | File Location | Key Class / Functions | Description |
| :--- | :--- | :--- | :--- |
| **App Entry** | [main.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/main.py) | `main()`, `run_backend()` | Spawns background backend daemon thread, starts the GUI, and handles graceful app shutdowns. |
| **System State** | [core/state.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/state.py) | `AppState` | Thread-safe state monitor. Uses `threading.Lock` and schedules main thread observers. |
| **Config Loader** | [core/config_loader.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/config_loader.py) | `Config` | Loads/saves configurations dynamically to YAML. Implements observer patterns for runtime settings reloads. |

### Voice & Dictation Processing

| Module Name | File Location | Key Class / Functions | Description |
| :--- | :--- | :--- | :--- |
| **Ear Listener** | [core/ear.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/ear.py) | `Ear`, `start_listening()`, `_listen_and_transcribe()` | Continuous OpenWakeWord listener, adjust-for-ambient noise capture, and conversational loops. |
| **Dictation Engine** | [core/whisperflow.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/whisperflow.py) | `WhisperFlow`, `on_press()`, `_transcribe_and_paste()` | Captures global `Ctrl + Alt` hold hotkeys, records WAV buffers, filters silence, and pastes text. |
| **STT Engine** | [core/whisper_engine.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/whisper_engine.py) | `WhisperEngine`, `transcribe_file()`, `reload_model()` | Manages Faster-Whisper background model loads, OpenAI Whisper API, and Deepgram REST clients. |
| **TTS Engine** | [core/mouth.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/mouth.py) | `Mouth`, `speak()` | Synthesizes voice outputs locally. Protects threads using lock/initialize COM boundaries. |

### Automation & Visual fallbacks

| Module Name | File Location | Key Class / Functions | Description |
| :--- | :--- | :--- | :--- |
| **LLM Brain** | [core/brain.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/brain.py) | `Brain`, `process_command()`, `_generate_intent()` | Intent parsing, smart dictation formatter prompts, and consecutive failure screenshot attachment. |
| **OS Automation** | [core/hands.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/hands.py) | `Hands`, `execute_intent()`, `_focus_active_window()` | Emulates virtual mouse clicks, keyboard typings, physical media key events, and checks active windows. |
| **VLM fallbacks** | [core/brain.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/brain.py#L462-L534) | `visual_fallback_click()` | Coordinates screen captures, parses normalized coordinate outputs, and translates pixels. |
| **Scenarios Logic** | [core/scenarios.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/scenarios.py) | `ScenarioManager`, `execute()` | Executes sequential automation macros loaded from `config/scenarios.json`. |

### Browser Automation & Server Bridge

| Module Name | File Location | Key Class / Functions | Description |
| :--- | :--- | :--- | :--- |
| **HTTP Gateway** | [core/server.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/server.py) | `BrowserExtensionHandler`, `request_dom_snapshot()` | Lightweight server running on port 5050. Exchanges JSON payloads, queues actions, and posts DOM context. |
| **Extension BG** | [extension/background.js](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/extension/background.js) | `pollServer()`, `handleAction()`, `extractDomSnapshot()` | Extension service worker. Manages navigation requests and runs DOM element query scripts. |
| **Extension DOM** | [extension/content.js](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/extension/content.js) | `executeStructuredCommand()` | Runs in webpage contexts to perform element clicks, scroll coordinates, and text typings. |
| **Manifest** | [extension/manifest.json](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/extension/manifest.json) | V3 Manifest Schema | Lists permissions (`activeTab`, `scripting`, `tabs`, `alarms`) and localhost backend configurations. |

### System Feedback & Core UI

| Module Name | File Location | Key Class / Functions | Description |
| :--- | :--- | :--- | :--- |
| **Cursor FX** | [core/cursor_fx.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/cursor_fx.py) | `set_cursor_listening()`, `set_cursor_transcribing()`, `restore_cursor()` | Sets cursor indicators via User32 dll calls. Loads custom animations from `config/cursors`. |
| **Sound System** | [core/sound_fx.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/sound_fx.py) | `play_sound()` | Zero-dependency multimedia player triggering mp3 chimes via MCI command strings. |
| **Floating Island** | [gui/overlay.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/overlay.py) | `DynamicIsland`, `show_learned()` | Pill-shaped CTkToplevel window above taskbar displaying states, learned corrections, and Undo buttons. |

### Control Panel GUI (CustomTkinter Pages)

| Page / Frame Name | File Location | Key Class / Methods | Description |
| :--- | :--- | :--- | :--- |
| **Root UI Layout** | [gui/app.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/app.py) | `App`, `select_page()` | Establishes the sidebar frame, main page frames, and raises active views. |
| **Dashboard** | [gui/dashboard.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/dashboard.py) | `DashboardPage`, `_safe_update_ui()` | Renders real-time states and logs, and toggles execution pause buttons. |
| **Scenarios Registry** | [gui/scenarios_page.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/scenarios_page.py) | `ScenariosPage`, `delete_scenario()` | Displays current macro definitions and launches the scenario editing window. |
| **Scenario Editor** | [gui/scenario_editor.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/scenario_editor.py) | `ScenarioEditor`, `refresh_steps()` | CTkToplevel dialog frame designed to build multi-step macros. |
| **Audit Logs** | [gui/history_page.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/history_page.py) | `HistoryPage`, `_safe_update_ui()` | Generates chronological lists showcasing executed commands and output outcomes. |
| **Advanced Settings** | [gui/settings_page.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/settings_page.py) | `SettingsPage`, `save_settings()` | Tabbed settings editor interface (General, LLM provider options, STT keys, and Language flags). |
| **Vocabulary Tab** | [gui/settings_page.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/settings_page.py#L313-L508) | `_build_dictionary_tab()`, `_refresh_dictionary_list()` | Renders the custom dictionary search bar, mapping rows, delete controls, and toggle switches. |

### UI Automation Polling (Targeted Navigation)

*   **Location**: [core/brain.py:L535-L815](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/brain.py#L535-L815)
*   **Description**: This is the heart of the auto-learning dictionary. The execution entry point is `start_correction_monitoring(pasted_text)`. It runs in a background thread and calls `_correction_monitoring_loop(pasted_text)`.
*   **Key Functions**:
    *   `_get_focused_element_info()`: Obtains focused edit control and attempts reading text via `ValuePattern`, `TextPattern`, or Scintilla attributes.
    *   `_detect_corrections(initial, current)`: Isolates 1-to-1 word differences using `SequenceMatcher`.

---

## 4. Configuration & Storage Formats

Jarvis persists user settings, abbreviation shortcuts, and custom macro files across files in the `config/` directory.

### 1. General Config Settings (`config/settings.yaml`)
Stores system variables, LLM credentials, and the vocabulary mappings dictionary.
```yaml
llm:
  api_key: 'GEMINI_OR_OPENAI_API_KEY'
  model: gemini-3.1-flash-lite
  provider: gemini
system:
  listening_mode: continuous
  wake_word: hey_jarvis
  ear_enabled: true
  system_prompt: 'System prompt instructions...'
whisper:
  auto_dictionary_learning: true
  custom_dictionary:
    orig_word: corrected_word
  deepgram_api_key: 'DEEPGRAM_KEY'
  openai_api_key: 'OPENAI_KEY'
  languages:
  - auto
  mode: local
  model: base
  smart_dictation_enabled: true
```

### 2. Snippet Expansions (`config/snippets.json`)
Stores quick text replacements. If the raw speech matches a key, it pastes the value.
```json
{
  "my signature": "Best regards,\nSmart Jarvis",
  "loop example": "for (let i = 0; i < 10; i++) {\n    console.log(i);\n}"
}
```

### 3. Macros Registry (`config/scenarios.json`)
Stores lists of sequentially executed macro steps.
```json
{
  "scenarios": [
    {
      "id": "scenario-uuid-token",
      "name": "Test Macro",
      "trigger": "run test",
      "enabled": true,
      "steps": [
        {
          "type": "speak",
          "text": "Running tests"
        },
        {
          "type": "open_app",
          "target": "notepad"
        }
      ]
    }
  ]
}
```

---

## 5. Developer Cheat-Sheet & Expansion Guide

If you are a programmer tasked with adding features or debugging Jarvis Flow, read this section.

### 1. Adding a New Native Automation Command
1. Edit the core system instruction prompt inside `Config.system_prompt` setter/getter in [core/config_loader.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/config_loader.py) to declare your action identifier.
2. Edit [core/hands.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/hands.py) inside `execute_intent()` and add an handler method:
   ```python
   if action == "my_custom_action":
       return self._handle_custom_action(intent)
   ```
3. If the command requires a new screen state, communicate with the main frame using `AppState` properties inside [core/state.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/state.py).

### 2. Adding a New Scenario Step Type
1. Edit [gui/scenario_editor.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/gui/scenario_editor.py):
   * Add the step keyword inside the CTkOptionMenu values list in `refresh_steps()`.
   * Add the custom parameter widgets under `DYNAMIC INPUT DISPATCH` in `refresh_steps()`.
   * Ensure `sync_steps()` reads inputs from the widgets back to the JSON representation.
2. Edit [core/scenarios.py](file:///c:/Users/HP/Desktop/antigravity%20projects/smart%20jarvis/core/scenarios.py#L96-L177) under `execute()`:
   * Add the handler block parsing the step properties and executing it (e.g. sending commands via `hands` or calling `mouth.speak()`).

### 3. Debugging UI Automation COM Errors
*   **Symptoms**: `comtypes.COMError` or `ValueError` exceptions raised while calling UIA methods.
*   **Resolution**: Since Windows UI Automation calls run on background threads, the thread must have COM initialized. Ensure you wrap loop executions using:
    ```python
    import comtypes
    try:
        comtypes.CoInitialize()
        # Perform UIA queries...
    finally:
        comtypes.CoUninitialize()
    ```
*   **Scintilla Controls warning**: Notepad++ or custom editors recreate controls rapidly on typing, which invalidates COM element proxies. If monitoring fails on typing, fallback to process/HWND-level identification.

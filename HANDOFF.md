# Developer Handoff & Project Architecture Guide: Smart Jarvis

Welcome! This guide is designed to help any incoming software engineer understand, maintain, and expand the **Smart Jarvis** codebase. It covers the system architecture, file structure, key features, and implementation details of critical systems.

---

## 1. System Architecture Overview

Smart Jarvis is a local-first voice assistant and smart dictation utility designed for productivity. The system consists of a background voice listener, a CustomTkinter GUI, a WebSockets bridge for browser automation, and a "Smart Dictation" engine mimicking Wispr Flow.

### Dictation & Auto-Correction Pipeline
```
[Hold Ctrl+Alt] ---> [Record Audio via sounddevice] ---> [Release Hotkey]
                                                                |
                                                                v
[virtual paste] <--- [brain.format_dictation (LLM)] <--- [transcribe (Whisper/Deepgram)]
       |
       v
[Start UIA Polling (15s)] ---> [Reads focused edit box] ---> [Detects corrections] ---> [Save to Dictionary]
```

1. **Audio Capture:** The global keyboard listener captures the `Ctrl + Alt` hotkey hold. It records raw mono audio at 16kHz via `sounddevice` and writes it to a temporary file upon key release.
2. **Transcription (STT):** Spawns a background thread to transcribe the audio. Supports local processing via `faster-whisper` (ONNX optimized) or API-based cloud providers (OpenAI Whisper or Deepgram Nova-2).
3. **Smart Formatting (LLM Brain):** If enabled, the raw transcript is sent to the LLM (Gemini, OpenAI, or Ollama) with context-specific prompts (Prose vs Code mode).
4. **Virtual Paste:** The final processed text is copied to the clipboard (`pyperclip`) and pasted into the active application using virtual keystrokes (`pyautogui.hotkey('ctrl', 'v')`).
5. **UIA Correction Monitoring:** If the user has "Auto-add to Dictionary" enabled, a thread starts polling the active edit/document control using Windows UI Automation (`IUIAutomation`) to watch for manual edits/corrections for up to 15 seconds.

---

## 2. Directory & File Structure

Here is a breakdown of the repository and the purpose of each file:

```
smart jarvis/
│
├── main.py                     # Entry point. Launches the backend thread and GUI main loop.
├── requirements.txt            # Dependency definitions.
├── README.md                   # Basic project readme.
├── HANDOFF.md                  # This detailed developer guide.
│
├── config/                     # Configuration and state persistence
│   ├── .env                    # Environment variables (e.g. GEMINI_API_KEY).
│   ├── settings.yaml           # User configuration (LLM provider, Whisper settings, dictionary).
│   ├── snippets.json           # Voice expansion shortcuts (e.g. "my signature" -> "Best regards...").
│   └── scenarios.json          # Predefined custom scenarios.
│
├── core/                       # Core backend business logic
│   ├── __init__.py
│   ├── state.py                # Thread-safe AppState for synchronization between backend & GUI.
│   ├── config_loader.py        # Config class wrapper loading and saving settings.yaml dynamically.
│   ├── ear.py                  # OpenWakeWord listener for continuous wake-word detection.
│   ├── brain.py                # Intent parser and LLM dictation editor. Holds the UIA loop.
│   ├── hands.py                # OS Automation driver (pyautogui commands: open, write, media keys).
│   ├── mouth.py                # Text-to-Speech (TTS) engine using pyttsx3.
│   ├── memory.py               # Memory layer (Mem0 interface). Handles dictionary corrections.
│   ├── scenarios.py            # ScenarioManager executing sequential automation steps.
│   ├── server.py               # WebSocket server communicating with the Chrome DOM extension.
│   └── whisper_engine.py       # Speech-to-Text driver (Faster-Whisper, OpenAI, and Deepgram).
│
├── gui/                        # CustomTkinter GUI layout
│   ├── __init__.py
│   ├── app.py                  # Main GUI frame with sidebar navigation.
│   ├── dashboard.py            # Main landing view showing current status, last command, and actions.
│   ├── settings_page.py        # Settings UI for LLM keys, Whisper options, and custom dictionary.
│   ├── scenarios_page.py       # List view of custom scenarios.
│   ├── scenario_editor.py      # Detailed visual editor for building/editing scenarios.
│   └── history_page.py         # Table view of past assistant commands and execution outcomes.
│
└── extension/                  # Chrome Extension files
    ├── manifest.json
    ├── background.js
    └── content.js              # Injectable script sending DOM contexts to the assistant server.
```

---

## 3. Core Features Implementation Details

### A. Smart Dictation Modes
Inside [core/brain.py](file:///c:/Users/HP/Desktop/antigravity%20projects%20smart%20jarvis/core/brain.py), `format_dictation()` prompts the LLM based on the user's selected mode:
*   **Prose Mode:** Filters filler words ("um", "uh"), corrects grammar, applies natural punctuation, formats lists, and resolves backtracks ("I want tea, wait actually make it coffee" -> "I want coffee").
*   **Code / Developer Mode:** Translates dictation into literals and syntax. Prevents ending periods, preserves technical casing (snake_case, camelCase), formats CLI arguments, and matches technical terms from the dictionary.

### B. Snippets (Voice Shortcuts)
Defined in `config/snippets.json`. If the raw transcript matches a key in this JSON (e.g. `"my sign"`), `WhisperFlow` instantly replaces the text with the value (e.g. `"John Doe, Senior Lead Engineer"`) and bypasses LLM formatting.

### C. Visual Fallback Click
If Jarvis is asked to click an icon or button not accessible via UI Automation or shortcut APIs, it falls back to visual recognition:
1. Captures a screen screenshot.
2. Sends the image to Gemini along with a coordinate detection prompt.
3. Gemini returns the normalized bounding box `[ymin, xmin, ymax, xmax]` (0-1000).
4. `hands.py` translates coordinates to screen pixels and performs a virtual click.

---

## 4. UI Automation-Based Auto-Dictionary Learning

To implement the auto-dictionary learning safely without invasive global keyloggers, we use **Windows UI Automation (UIA)** in a highly targeted polling loop:

1.  **Scope Limitation:** Active *only* for up to 15 seconds after a dictation paste.
2.  **Focus Switch Detection:** Uses UIA's `CompareElements` method to compare the original edit control with the currently focused control. If the user clicks away or switches apps, the polling loop terminates instantly.
3.  **Password Safety:** Checks `element.CurrentIsPassword` and aborts immediately if it indicates secure input.
4.  **Edit Controls Only:** Restricts polling to controls matching `UIA_EditControlTypeId` or `UIA_DocumentControlTypeId`.
5.  **Text Extraction:** Polls values using `IUIAutomationValuePattern` or `IUIAutomationTextPattern` (which retrieves browser and rich text edit contents).
6.  **Diff Alignment:** Computes word differences using `difflib.SequenceMatcher`.
    *   Ignores deletion-only changes (no replacement).
    *   Ignores punctuation additions.
    *   Filters single-word corrections (exactly one word replaced by one word).
7.  **Auto-Add:** Appends the correction to `config.custom_dictionary`, saves it, plays a dual beep sound (`winsound.Beep`), and updates the GUI dashboard status.

---

## 5. Clean Code Standards

When contributing, ensure you follow these practices:
*   **Thread Safety:** The backend and GUI run in separate threads. Never modify the GUI widgets directly from the backend thread; instead, utilize the thread-safe `AppState` class which notifies subscribers on the main thread via `.after()`.
*   **COM Apartment State:** UI Automation COM calls must run inside a thread initialized with `comtypes.CoInitialize()` and cleaned up with `comtypes.CoUninitialize()`.
*   **Dynamic UI updates:** Whenever configuration elements are updated programmatically, make sure the `Config` observers are notified so the GUI dynamically refreshes its textboxes (such as the Custom Dictionary CSV list).

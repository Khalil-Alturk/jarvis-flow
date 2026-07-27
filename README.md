# 🎙️ Jarvis Flow

A premium, highly modular, extensible, and local-first desktop AI voice assistant and dictation engine designed specifically for Windows.

Jarvis Flow blends seamless wake-word interaction, continuous keyboard dictation (similar to Wispr Flow), zero-dependency native sound effects, system-wide cursor animations, real-time UI Automation (UIA) dictionary learning, and visual screenshot fallbacks to provide a state-of-the-art voice workflow.

---

## 🚀 Architectural Flow

Jarvis Flow separates concerns across background workers and a CustomTkinter GUI using a thread-safe state machine:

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

The smart dictation pipeline handles instant system-wide text entry:

```
[Hold Ctrl+Alt] ───► [Record mono PCM audio] ───► [Release hotkey]
                                                       │
                                                       ▼
[Virtual Paste] ◄─── [Brain.format_dictation (LLM)] ◄── [Transcribe (STT)]
       │
       ▼
[Start UIA Polling (15s)] ───► [Read edit control text] ───► [Detect corrections] ───► [Update Dictionary]
```

---

## ✨ Features Catalog

### 1. 🖱️ System-Wide Cursor FX
Provides immediate, global visual feedback of Jarvis's active states across all Windows applications by altering the cursor:
*   **Listening**: Cursor switches to standard arrow + spinning circle (`IDC_APPSTARTING`).
*   **Transcribing**: Cursor switches to full spinner (`IDC_WAIT`).
*   **Failure**: Cursor switches to slashed circle (`IDC_NO`) for 1.5 seconds, accompanied by sound.
*   **Advanced Coverage**: Replaces `IDC_ARROW`, `IDC_IBEAM` (text entry), and `IDC_HAND` (links) slots simultaneously so animations remain visible when hovering over textboxes.
*   **Custom Animation Files**: Custom `.ani` (animated) or `.cur` (static) files can be loaded from `config/cursors/` (`listening.ani`, `transcribing.ani`, `failed.ani`).

### 2. 🎛️ Continuous Keyboard Dictation (WhisperFlow)
*   **Instant Trigger**: Hold `Ctrl + Alt` to start recording. Release the keys to stop, transcribe, and paste directly into the active application.
*   **Smart Formatting**: Optional LLM-based post-processing to remove filler words, correct grammar, format lists, and handle corrections (e.g. *"make it green, actually red"* -> *"red"*).
*   **Abbreviation & Snippets**: Intercepts dictated text and replaces it on the fly with mapped snippets from `config/snippets.json` (e.g., *"my signature"* expands into a custom sign-off block).
*   **Notepad Alt-Menu Fix**: Fast Win32 API detection checks if text is being pasted into Notepad and automatically simulates an `Esc` key press to dismiss the KeyTips menu triggered by releasing `Ctrl + Alt`.

### 3. 🧠 Windows UI Automation (UIA) Auto-Correction & Custom Dictionary
*   **Auto-Correction Detector**: If the user manually corrects a typo made by dictation within 15 seconds, a background UIA thread compares the before and after states using `difflib.SequenceMatcher`.
*   **Dynamic Learning**: Successfully learned word mappings are persisted to settings and accompanied by a soft sound chime and a non-obtrusive notification card.
*   **Dictionary Management Page**: A fully fledged Dictionary page in settings allows you to view learned mappings, delete incorrect mappings, manually add new mappings, or clear all mappings.

### 4. 🎛️ Unified Speech-To-Text (STT) Routing
*   **Local Faster-Whisper**: Runs locally using optimized ONNX runtimes. Supports background model loading (e.g. `tiny`, `base`, `small`, `medium`, `large`) using daemon threads to keep the GUI responsive.
*   **OpenAI Whisper API**: Performs cloud transcription via the `whisper-1` model using the user's OpenAI API key.
*   **Deepgram Nova-2 API**: Low-latency REST API transcription with automatic language detection or targeted ISO-639-1 language selection.
*   **Client Caching**: Reuses API client instances and connection pools to eliminate connection/SSL handshake overhead.

### 5. 🤖 Intent Classification & LLM Brain
*   **Models**: Supports Gemini (`gemini-3.1-flash-lite`, `gemini-3.1-pro`), OpenAI (`gpt-4o`, `gpt-4o-mini`), and local Ollama server models (`llama3`, `gemma`, etc.).
*   **Visual Fallback (VLM)**: If a native click target cannot be resolved, Jarvis automatically takes a screenshot, sends it to Gemini to locate target coordinates [ymin, xmin, ymax, xmax], translates them to screen pixels, and clicks the button.
*   **Multi-Turn Conversations**: Jarvis supports full context retention, allowing you to ask follow-up questions or execute sequential commands.

### 6. 🌐 Browser DOM Automation & Chrome Extension
*   **Local WebSocket/HTTP Bridge**: A local server running on port `5050` facilitates commands between the desktop application and the web extension.
*   **Chrome Extension (Manifest V3)**: Content scripts execute smooth scrolling, CSS selector clicks, typing into textareas, and extracting page text.
*   **DOM Context Extraction**: Scrapes up to 100 interactive elements (tags, placeholders, roles, hrefs) to supply Gemini with precise selectors for web automation.

### 7. ⏰ Timers, Alarms & Real-Time Date/Time Awareness
*   **Real-Time Temporal Awareness**: Every command prompt is dynamically enriched with the exact date, day of the week, 12-hour time, and active background timers. Jarvis can accurately answer date/time queries (e.g. *"What day is it today?"*, *"What time is it?"*).
*   **Background Timers & Alarms**: Ask Jarvis to start a timer (e.g. *"Set a 5 minute timer for pasta"*) or set an alarm (e.g. *"Set an alarm for 3:30 PM"*).
*   **Active Status & Expiry Alerts**: Query remaining time anytime (e.g. *"How much time is left on my pasta timer?"*). Upon expiration, Jarvis plays audio chimes, displays a notification card, and speaks a voice alert.

### 8. ⚙️ App Startup on Computer Boot
*   Configure Jarvis to launch silently on computer boot. The system writes a registry entry under `HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Run` to run the app in the background (`pythonw.exe` mode) on system startup.

---

## 🛠️ Codebase Structure

*   `main.py`: Entry point starting the CustomTkinter GUI and daemon backend threads.
*   `core/ear.py`: Manages the wake-word detector (`OpenWakeWord`) and handles continuous microphones.
*   `core/whisperflow.py`: Implements the `Ctrl + Alt` continuous dictation listener and pasting module.
*   `core/whisper_engine.py`: Unified STT engine for Local Faster-Whisper, OpenAI, and Deepgram.
*   `core/cursor_fx.py`: Handles low-level Windows user32 pointer manipulation safely.
*   `core/sound_fx.py`: Native MCI-based (`mciSendStringW`) asynchronous audio player.
*   `core/brain.py`: Core logic for VLM screen actions, LLM intent parsing, and UIA word correction monitoring.
*   `core/hands.py`: Emulates mouse/keyboard and executes OS automation tasks.
*   `gui/settings_page.py`: Interactive configurations (General, LLM, STT, Dictionary management).

---

## 🚀 Getting Started

### Prerequisites
*   Windows OS (64-bit recommended)
*   Python 3.10+
*   Microphone and audio output

### Installation (Developer Setup)
1.  **Clone the Repository**:
    ```bash
    git clone https://github.com/Khalil-Alturk/jarvis-flow.git
    cd jarvis-flow
    ```
2.  **Create and Activate Virtual Environment**:
    ```bash
    python -m venv venv
    venv\Scripts\activate
    ```
3.  **Install Dependencies**:
    ```bash
    pip install -r requirements.txt
    ```
4.  **Configuration**:
    *   Create a `config/.env` file with your Gemini/OpenAI API keys.
    *   Custom cursors can be added to `config/cursors/` (e.g., `listening.ani`, `transcribing.ani`, `failed.ani`).
5.  **Run**:
    ```bash
    python main.py
    ```

---

## 🧩 Chrome Extension Installation

To enable browser DOM automation (for scrolling, clicking web elements, and reading page contents):
1. Open Google Chrome and go to `chrome://extensions/`.
2. Turn on **Developer mode** using the toggle switch in the top-right corner.
3. Click the **Load unpacked** button in the top-left corner.
4. Select the `extension/` folder inside the cloned `jarvis-flow` directory.
5. The extension will automatically connect to the Jarvis Flow WebSocket server on port 5050.

---

## 🎁 Getting a Free Deepgram API Key ($200 Credits)

Deepgram is the fastest cloud speech-to-text service and offers **$200 in free credits** (no credit card required) when you sign up, which is enough for over **10,000 minutes** of high-speed transcription!

Here is how to get your key:
1. Go to the [Deepgram Console](https://console.deepgram.com/signup).
2. Sign up using your GitHub or Google account.
3. Create a new Project in the console.
4. On the left sidebar, click **API Keys**.
5. Click **Create Key**. Give it a name (e.g. `JarvisFlow`) and choose the `Administrator` or `Member` role, then click **Create Key**.
6. Copy the generated key immediately (it won't be shown again).
7. Open Jarvis Flow, navigate to the **Settings** page, click the **Speech-to-Text** tab, set Whisper Mode to `deepgram_api`, paste your key, and click **Save Settings** (or add it directly to `DEEPGRAM_API_KEY` in your environment variables/`.env` file).

---

## 📦 How to Build Standalone EXE

If you want to package the app into a single `.exe` file so that it runs without requiring Python:
1. Locate the file **`build.bat`** in the root folder.
2. **Double-click it** (or run `.\build.bat` in your PowerShell window).
3. The script will automatically install `pyinstaller` and bundle all files.
4. Once completed, your executable will be located in **`dist\JarvisFlow\JarvisFlow.exe`**.

---

## 📄 License
This project is licensed under the MIT License.

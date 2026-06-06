# 🎙️ Jarvis Flow

A premium, highly modular, extensible, and local-first desktop AI voice assistant and dictation engine designed specifically for Windows.

Jarvis Flow blends seamless wake-word interaction, continuous keyboard dictation (similar to Wispr Flow), zero-dependency native sound effects, system-wide cursor animations, and real-time UI Automation (UIA) learning to provide a state-of-the-art voice workflow.

---

## ✨ Features

### 1. 🖱️ System-Wide Cursor FX
Provides immediate, global visual feedback of Jarvis's active states across all Windows applications:
*   **Listening**: Cursor switches to standard arrow + spinning circle (`IDC_APPSTARTING`).
*   **Transcribing**: Cursor switches to full spinner (`IDC_WAIT`).
*   **Failure**: Cursor switches to slashed circle (`IDC_NO`) for 1.5 seconds, accompanied by sound.
*   **Advanced Coverage**: Replaces `IDC_ARROW`, `IDC_IBEAM` (text entry), and `IDC_HAND` (links) slots simultaneously so animations remain visible when hovering over textboxes.
*   **Custom Animation Files**: Support for custom `.ani` (animated) or `.cur` (static) files loaded from `config/cursors/` (`listening.ani`, `transcribing.ani`, `failed.ani`).

### 2. 🎛️ Continuous Keyboard Dictation (WhisperFlow)
*   **Instant Trigger**: Hold `Ctrl + Alt` to start recording. Release the keys to stop, transcribe, and paste directly into the active application.
*   **Smart Formatting**: Optional LLM-based post-processing to remove filler words, correct grammar, and format text based on context.
*   **Abbreviation & Snippets**: Automatically expands custom short abbreviations (defined in `config/snippets.json`) on the fly.

### 3. 🔊 Zero-Dependency Sound System (Sound FX)
*   Uses Windows Native MCI (`mciSendStringW`) to play MP3 activation, deactivation, and failure chimes asynchronously in the background.
*   No third-party libraries (e.g., `pygame`, `playsound`) are required, avoiding sound device locking issues.

### 4. 🧠 Windows UI Automation (UIA) Auto-Correction
*   Monitors text-insertion controls (e.g. textboxes, VS Code, Notepad) using Microsoft UIA.
*   Aligns injected text with user modifications using `difflib.SequenceMatcher` to detect single-word corrections.
*   Corrects spelling and vocabulary errors programmatically over time based on user behavior.

---

## 🛠️ Architecture

*   `main.py`: Entry point starting the CustomTkinter GUI and daemon backend thread.
*   `core/ear.py`: Manages the wake-word detector (`OpenWakeWord`) and handles commands.
*   `core/whisperflow.py`: Implements the `Ctrl + Alt` continuous dictation listener.
*   `core/cursor_fx.py`: Handles low-level Windows user32 pointer manipulation safely (64-bit safe).
*   `core/sound_fx.py`: Native MCI-based asynchronous audio player.
*   `core/brain.py`: Core logic for VLM screen actions, LLM intent parsing, and UIA word correction monitoring.
*   `core/hands.py`: Emulates mouse/keyboard and executes OS automation tasks.

---

## 🚀 Getting Started

### Prerequisites
*   Windows OS (64-bit recommended)
*   Python 3.10+
*   Microphone and audio output

### Installation
1.  **Clone the Repository**:
    ```bash
    git clone https://github.com/YOUR_USERNAME/jarvis-flow.git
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

### 🧩 Chrome Extension Installation
To enable browser DOM automation (for scrolling, clicking web elements, and reading page contents):
1. Open Google Chrome and go to `chrome://extensions/`.
2. Turn on **Developer mode** using the toggle switch in the top-right corner.
3. Click the **Load unpacked** button in the top-left corner.
4. Select the `extension/` folder inside the cloned `jarvis-flow` directory.
5. The extension will automatically connect to the Jarvis Flow WebSocket server on port 5050.

---

## 🎨 Personalizing Cursors
To apply custom animations, drop your `.ani` or `.cur` files into the `config/cursors/` directory:
*   `config/cursors/listening.ani`
*   `config/cursors/transcribing.ani`
*   `config/cursors/failed.ani`

If no custom files are provided, Jarvis automatically defaults to standard Windows cursor resources.

---

## 📄 License
This project is licensed under the MIT License.

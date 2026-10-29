"""
Smart Jarvis - Dictation correction learning
--------------------------------------------
After a dictation is pasted, watches the focused text field (Windows UI
Automation) for ~15 s. If the user fixes a misrecognized word by hand, the
fix is added to the custom dictionary so it's applied (and sent to the
recognizer as vocabulary) next time.

v2 learned any one-word substitution, which polluted dictionaries with
rewrites like "Client" -> "Applied" that then corrupted every later
dictation. A correction is now only learned when:
- the edit is a small fraction of the text (not a rewrite),
- both words are real words of 3+ letters and not common function words,
- the two words look or sound alike (character similarity >= 0.5 or same
  first letter and similar length).
"""

import difflib
import logging
import os
import string
import threading
import time

logger = logging.getLogger(__name__)

MONITOR_SECONDS = 15.0
POLL_SECONDS = 1.0
MAX_EDIT_FRACTION = 0.34
MAX_CORRECTIONS_PER_SESSION = 2

COMMON_WORDS = set("""
a an the and or but if then so to of in on at by for with from as is are was were be been being it its this that
these those i you he she we they me him her us them my your his our their what which who whom when where why how
not no yes do does did done have has had can could will would shall should may might must just also very really
about into over under again more most some any all each other such only own same than too there here now up down
out off new old one two three four five six seven eight nine ten
""".split())


def _clean(word: str) -> str:
    return word.strip(string.punctuation + "“”‘’")


def plausible_correction(original: str, corrected: str) -> bool:
    """True when `corrected` plausibly fixes a misrecognition of `original`."""
    o, c = original.lower(), corrected.lower()
    if o == c or len(o) < 3 or len(c) < 3:
        return False
    if o in COMMON_WORDS or c in COMMON_WORDS:
        return False
    if not any(ch.isalpha() for ch in o) or not any(ch.isalpha() for ch in c):
        return False
    ratio = difflib.SequenceMatcher(None, o, c).ratio()
    if ratio >= 0.5:
        return True
    return o[0] == c[0] and abs(len(o) - len(c)) <= 2 and ratio >= 0.35


def detect_corrections(pasted: str, final: str) -> list[tuple[str, str]]:
    """Word-level diff of pasted vs. edited text, returning plausible (original, corrected) pairs."""
    p_words = [_clean(w) for w in pasted.split()]
    f_words = [_clean(w) for w in final.split()]
    if not p_words:
        return []
    matcher = difflib.SequenceMatcher(None, p_words, f_words, autojunk=False)
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal")
    if changed / max(len(p_words), 1) > MAX_EDIT_FRACTION:
        return []  # a rewrite, not a correction
    pairs = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "replace" and i2 - i1 == 1 and j2 - j1 == 1:
            o, c = p_words[i1], f_words[j1]
            if plausible_correction(o, c):
                pairs.append((o, c))
    return pairs[:MAX_CORRECTIONS_PER_SESSION]


class CorrectionLearner:
    def __init__(self, config, app_state=None):
        self.config = config
        self.app_state = app_state
        self._active = threading.Event()

    def watch(self, pasted_text: str):
        """Starts monitoring the focused control for edits to `pasted_text` (non-blocking)."""
        if not self.config.get("dictation.learn_corrections", True) or not pasted_text.strip():
            return
        if self._active.is_set():
            return  # one monitor at a time
        threading.Thread(target=self._monitor, args=(pasted_text,), name="uia-learn", daemon=True).start()

    def _monitor(self, pasted_text: str):
        self._active.set()
        try:
            import comtypes

            comtypes.CoInitialize()
        except Exception as e:
            logger.debug(f"COM init failed: {e}")
            self._active.clear()
            return
        try:
            uia, client = _uia()
            time.sleep(0.5)
            element = uia.GetFocusedElement()
            initial = _read_text(element, client)
            if initial is None or pasted_text.strip() not in initial:
                return
            hwnd = element.CurrentNativeWindowHandle
            last = initial
            deadline = time.monotonic() + MONITOR_SECONDS
            while time.monotonic() < deadline:
                time.sleep(POLL_SECONDS)
                current_el = uia.GetFocusedElement()
                if current_el is None or (hwnd and current_el.CurrentNativeWindowHandle != hwnd):
                    break
                value = _read_text(current_el, client)
                if value is None:
                    break
                last = value
            if last != initial:
                self._learn(initial, last)
        except Exception as e:
            logger.debug(f"Correction monitor stopped: {e}")
        finally:
            self._active.clear()
            try:
                import comtypes

                comtypes.CoUninitialize()
            except Exception:
                pass

    def _learn(self, before: str, after: str):
        pairs = detect_corrections(before, after)
        if not pairs:
            return
        dictionary = self.config.custom_dictionary
        for original, corrected in pairs:
            if dictionary.get(original) == corrected:
                continue
            dictionary[original] = corrected
            logger.info(f"Learned correction: {original} -> {corrected}")
            if self.app_state:
                self.app_state.notify_event("learned", f"{original} → {corrected}", original=original, corrected=corrected)
        self.config.custom_dictionary = dictionary
        self.config.save()

    def undo(self, original: str):
        dictionary = self.config.custom_dictionary
        if dictionary.pop(original, None) is not None:
            self.config.custom_dictionary = dictionary
            self.config.save()


def _uia():
    import comtypes
    import comtypes.client

    try:
        import comtypes.gen.UIAutomationClient as client
    except ImportError:
        comtypes.client.GetModule(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "UIAutomationCore.dll"))
        import comtypes.gen.UIAutomationClient as client
    uia = comtypes.client.CreateObject(comtypes.GUID("{ff48dba4-60ef-4201-aa87-54103eef594e}"), interface=client.IUIAutomation)
    return uia, client


def _read_text(element, client) -> str | None:
    """Text of an editable, non-password control, or None."""
    if element is None:
        return None
    try:
        if element.CurrentIsPassword:
            return None
        if element.CurrentControlType not in (client.UIA_EditControlTypeId, client.UIA_DocumentControlTypeId):
            return None
    except Exception:
        return None
    for pattern_id, iface, getter in (
        (client.UIA_ValuePatternId, client.IUIAutomationValuePattern, lambda p: p.CurrentValue),
        (client.UIA_TextPatternId, client.IUIAutomationTextPattern, lambda p: p.DocumentRange.GetText(-1)),
    ):
        try:
            pattern = element.GetCurrentPattern(pattern_id)
            if pattern:
                value = getter(pattern.QueryInterface(iface))
                if value is not None:
                    return value
        except Exception:
            continue
    return None

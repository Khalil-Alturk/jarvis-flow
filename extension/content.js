// Ensure we only add the listener once
if (!window.hasJarvisListener) {
  window.hasJarvisListener = true;

  chrome.runtime.onMessage.addListener((action, sender, sendResponse) => {
    console.log("Jarvis action received in page:", action);
    
    if (action.action === "browser_extension") {
      try {
        const result = executeStructuredCommand(action);
        sendResponse({ status: "success", result: result });
      } catch (err) {
        console.error("Jarvis execution failed:", err);
        sendResponse({ status: "error", message: err.toString() });
      }
      return true; // async response
    } else {
      sendResponse({ status: "ignored", message: "Not a browser extension command" });
    }
  });

  function executeStructuredCommand(action) {
    const op = action.operation || "click";
    const selector = action.selector || "";
    const value = action.value || "";
    const index = action.index || 0;
    
    console.log(`Jarvis executing: ${op} | selector: ${selector} | value: ${value} | index: ${index}`);
    
    switch (op) {
      case "click": {
        const els = document.querySelectorAll(selector);
        if (els.length === 0) throw new Error(`No elements found for: ${selector}`);
        const el = els[index] || els[0];
        el.scrollIntoView({ behavior: "smooth", block: "center" });
        el.click();
        return `Clicked element ${index} of ${selector}`;
      }
      
      case "type": {
        const el = document.querySelector(selector);
        if (!el) throw new Error(`No element found for: ${selector}`);
        el.focus();
        el.value = value;
        el.dispatchEvent(new Event('input', { bubbles: true }));
        return `Typed "${value}" into ${selector}`;
      }
      
      case "type_contenteditable": {
        const el = document.querySelector(selector);
        if (!el) throw new Error(`No element found for: ${selector}`);
        el.focus();
        document.execCommand('insertText', false, value);
        return `Typed "${value}" into contenteditable ${selector}`;
      }
      
      case "press_enter": {
        const el = document.querySelector(selector) || document.activeElement;
        el.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
        el.dispatchEvent(new KeyboardEvent('keypress', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
        el.dispatchEvent(new KeyboardEvent('keyup', { key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }));
        return "Pressed Enter";
      }
      
      case "scroll": {
        const amount = parseInt(value) || 500;
        window.scrollBy({ top: amount, behavior: "smooth" });
        return `Scrolled by ${amount}px`;
      }
      
      case "scroll_up": {
        const amount = parseInt(value) || 500;
        window.scrollBy({ top: -amount, behavior: "smooth" });
        return `Scrolled up by ${amount}px`;
      }
      
      case "read_text": {
        const els = document.querySelectorAll(selector);
        const texts = Array.from(els).slice(0, 10).map(el => el.textContent.trim().substring(0, 100));
        return JSON.stringify(texts);
      }
      
      case "get_page_info": {
        return JSON.stringify({
          title: document.title,
          url: window.location.href,
          headings: Array.from(document.querySelectorAll('h1, h2')).slice(0, 5).map(h => h.textContent.trim())
        });
      }
      
      default:
        throw new Error(`Unknown operation: ${op}`);
    }
  }
}

const SERVER_URL = "http://localhost:5050";

// Use chrome.alarms to keep the service worker alive (MV3 service workers sleep after ~30s)
chrome.alarms.create("jarvis-poll", { periodInMinutes: 0.05 }); // Every 3 seconds

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "jarvis-poll") {
    pollServer();
  }
});

async function pollServer() {
  try {
    const response = await fetch(`${SERVER_URL}/get_action`);
    if (response.status === 200) {
      const action = await response.json();
      console.log("Received action from Jarvis:", action);
      await handleAction(action);
    }
  } catch (err) {
    // Server probably not running, just ignore
  }
}

async function handleAction(action) {
  // Handle DOM snapshot request directly from background script
  if (action.action === "get_dom") {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (!tabs || tabs.length === 0) {
        postResult({ status: "error", message: "No active tab" });
        return;
      }
      const activeTab = tabs[0];
      
      if (activeTab.url && (activeTab.url.startsWith("chrome://") || activeTab.url.startsWith("brave://"))) {
        fetch(`${SERVER_URL}/post_dom`, {
          method: "POST",
          body: JSON.stringify({ url: activeTab.url, title: activeTab.title, elements: [] }),
          headers: { "Content-Type": "application/json" }
        }).catch(() => {});
        return;
      }
      
      chrome.scripting.executeScript({
        target: { tabId: activeTab.id },
        func: extractDomSnapshot
      }, (results) => {
        const snapshot = (results && results[0] && results[0].result) || { elements: [] };
        snapshot.url = activeTab.url;
        snapshot.title = activeTab.title;
        
        fetch(`${SERVER_URL}/post_dom`, {
          method: "POST",
          body: JSON.stringify(snapshot),
          headers: { "Content-Type": "application/json" }
        }).catch(() => {});
      });
    });
    return;
  }

  // --- URL detection helper ---
  // Checks value, command, and selector fields for anything that looks like a URL
  function extractUrl() {
    const candidates = [action.value, action.command, action.selector].filter(Boolean);
    for (const c of candidates) {
      const trimmed = c.trim();
      if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) return trimmed;
      // Match patterns like "youtube.com", "www.google.com", "instagram.com/explore"
      if (/^(www\.)?[a-zA-Z0-9-]+\.[a-z]{2,}(\/\S*)?$/.test(trimmed)) return `https://${trimmed}`;
    }
    return null;
  }

  // --- Privileged operations: navigate / open_tab ---
  if (action.operation === "navigate" || action.operation === "open_tab") {
    const url = extractUrl() || "";
    if (!url) {
      postResult({ status: "error", message: "Navigate/open_tab command missing target URL" });
      return;
    }
    if (action.operation === "open_tab") {
      chrome.tabs.create({ url });
      postResult({ status: "success", message: `Opened new tab: ${url}` });
    } else {
      chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
        if (tabs && tabs.length > 0) {
          chrome.tabs.update(tabs[0].id, { url });
        } else {
          chrome.tabs.create({ url });
        }
        postResult({ status: "success", message: `Navigated to ${url}` });
      });
    }
    return;
  }

  // --- Auto-detect URL navigation even if Gemini picked "type" or another operation ---
  const detectedUrl = extractUrl();
  if (detectedUrl) {
    console.log("Jarvis: auto-detected URL navigation:", detectedUrl);
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (tabs && tabs.length > 0) {
        chrome.tabs.update(tabs[0].id, { url: detectedUrl });
      } else {
        chrome.tabs.create({ url: detectedUrl });
      }
      postResult({ status: "success", message: `Navigated to ${detectedUrl}` });
    });
    return;
  }

  // --- Legacy: window.location.href = '...' pattern ---
  const command = action.command || "";
  const urlMatch = command.match(/window\.location\.href\s*=\s*['"](.+?)['"]/);
  if (urlMatch) {
    const url = urlMatch[1];
    console.log("Navigating active tab to:", url);
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      if (tabs && tabs.length > 0) {
        chrome.tabs.update(tabs[0].id, { url: url });
        postResult({ status: "success", message: `Navigated to ${url}` });
      }
    });
    return;
  }
  
  // --- DOM manipulation: inject content script (only on real web pages) ---
  chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
    if (!tabs || tabs.length === 0) return;
    const activeTab = tabs[0];
    
    if (activeTab.url && (activeTab.url.startsWith("chrome://") || activeTab.url.startsWith("brave://"))) {
      console.warn("Cannot inject into browser internal pages");
      postResult({ status: "error", message: "Cannot run scripts on browser internal pages" });
      return;
    }
    
    chrome.scripting.executeScript({
      target: { tabId: activeTab.id },
      files: ['content.js']
    }, () => {
      chrome.tabs.sendMessage(activeTab.id, action, (response) => {
        postResult(response || { status: "error", message: "No response from tab" });
      });
    });
  });
}

// Extracts a lightweight snapshot of interactive elements on the page
function extractDomSnapshot() {
  const elements = [];
  const selectors = 'a, button, input, textarea, select, [role="button"], [role="link"], [role="tab"], [role="menuitem"], [onclick]';
  
  document.querySelectorAll(selectors).forEach((el, i) => {
    if (i >= 100) return; // Cap at 100 elements to stay within token limits
    
    const rect = el.getBoundingClientRect();
    // Skip invisible elements
    if (rect.width === 0 || rect.height === 0) return;
    
    const text = (el.textContent || "").trim().substring(0, 80);
    const entry = {
      tag: el.tagName.toLowerCase(),
      text: text,
      type: el.type || null,
      id: el.id || null,
      ariaLabel: el.getAttribute("aria-label") || null,
      placeholder: el.placeholder || null,
      href: el.href || null,
      role: el.getAttribute("role") || null,
    };
    
    // Remove null fields to save tokens
    Object.keys(entry).forEach(k => { if (entry[k] === null) delete entry[k]; });
    elements.push(entry);
  });
  
  return { elements: elements };
}

function postResult(result) {
  fetch(`${SERVER_URL}/post_result`, {
    method: "POST",
    body: JSON.stringify(result),
    headers: { "Content-Type": "application/json" }
  }).catch(() => {});
}

// Also poll immediately on startup
pollServer();

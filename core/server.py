"""
Smart Jarvis - Local Web Server (Chrome Extension Bridge)
----------------------------------------------------------
This module implements a lightweight HTTP server on port 5050 to act as a bridge
between the Smart Jarvis desktop assistant and the Chrome web extension.
It handles CORS, queues browser actions (click, type, navigate), and manages
synchronous waiting events when querying web DOM page contexts.
"""

import json
import threading
import logging
from http.server import BaseHTTPRequestHandler, HTTPServer
import queue

logger = logging.getLogger(__name__)

# Queue containing execution actions queued for the browser extension
action_queue = queue.Queue()

# Threading synchronization event and buffer storage for page DOM contexts
_dom_snapshot = None
_dom_event = threading.Event()

class BrowserExtensionHandler(BaseHTTPRequestHandler):
    """
    HTTP Request Handler answering endpoints queried by the Chrome Extension.
    """
    
    def log_message(self, format, *args):
        # Silence standard HTTP logs from cluttering application console output
        pass

    def _set_headers(self, status=200):
        """
        Appends JSON and CORS headers required for extensions connecting via local loopback.
        """
        self.send_response(status)
        self.send_header('Content-type', 'application/json')
        # Allow CORS so that sandboxed browser scripts can query localhost
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_OPTIONS(self):
        # Satisfy pre-flight CORS checks sent by browser
        self._set_headers()

    def do_GET(self):
        """
        Handles requests. The extension polls `/get_action` continuously to pick up
        queued commands (click, type, navigate) to run on the active page.
        """
        if self.path == '/get_action':
            try:
                # Non-blocking get of queued actions
                action = action_queue.get_nowait()
                self._set_headers(200)
                self.wfile.write(json.dumps(action).encode('utf-8'))
            except queue.Empty:
                self._set_headers(204)  # No content available
        else:
            self._set_headers(404)
            self.wfile.write(b'{"error": "Not found"}')

    def do_POST(self):
        """
        Receives results from executed browser commands or DOM context dumps.
        """
        # Extension reports execution results back to assistant
        if self.path == '/post_result':
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            result = json.loads(post_data.decode('utf-8'))
            logger.info(f"Extension returned execution outcome: {result}")
            self._set_headers(200)
            self.wfile.write(b'{"status": "success"}')
            
        # Extension delivers requested DOM tree context
        elif self.path == '/post_dom':
            global _dom_snapshot
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            _dom_snapshot = json.loads(post_data.decode('utf-8'))
            logger.info(f"Received browser page DOM snapshot ({len(str(_dom_snapshot))} characters)")
            # Trigger the event flag to unblock request_dom_snapshot()
            _dom_event.set()
            self._set_headers(200)
            self.wfile.write(b'{"status": "success"}')
        else:
            self._set_headers(404)

def run_server(port=5050):
    """
    Main loop hosting the HTTPServer instance.
    """
    server_address = ('', port)
    httpd = HTTPServer(server_address, BrowserExtensionHandler)
    logger.info(f"Browser Extension local server running on port {port}")
    httpd.serve_forever()

def start_server_thread() -> threading.Thread:
    """
    Launches the bridge HTTP server in a separate background daemon thread.
    
    Returns:
        Thread: The spawned bridge server thread.
    """
    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()
    return server_thread

def send_browser_action(action_dict: dict):
    """
    Queues a browser execution action to be fetched by the extension.
    
    Parameters:
        action_dict (dict): Element selectors, coordinates, or scripts to execute.
    """
    logger.info(f"Queueing browser action: {action_dict}")
    action_queue.put(action_dict)

def request_dom_snapshot(timeout=5) -> dict | None:
    """
    Sends a query request to the browser extension to parse the active page DOM
    and synchronously blocks execution until context is returned or timeout reached.
    
    Parameters:
        timeout (int): Time limit to wait for response.
        
    Returns:
        dict: Parsed interactive elements, URL, and page title, or None.
    """
    global _dom_snapshot
    _dom_snapshot = None
    _dom_event.clear()
    
    # Send request trigger
    action_queue.put({"action": "get_dom"})
    
    # Block calling thread until /post_dom arrives or timeout expires
    if _dom_event.wait(timeout=timeout):
        return _dom_snapshot
    
    logger.warning("DOM snapshot request timed out.")
    return None

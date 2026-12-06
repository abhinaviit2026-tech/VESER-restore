import argparse
import sys
import time
import asyncio
from typing import List, Dict, Any

# Ensure Windows terminal doesn't crash on Unicode characters
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from call_audio_bridge import enumerate_devices, CallAudioDeviceBridge, WebSocketCallAudioBridge
from call_session import CallGeminiSession

# ANSI Colors
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"

def print_header(text: str):
    print(f"\n{GREEN}=======================================")
    print(f" {text}")
    print(f"======================================={RESET}")

def report_status(message: str, status: str):
    if status == 'pass':
        print(f"[{GREEN}OK{RESET}] {message}")
    elif status == 'fail':
        print(f"[{RED}FAIL{RESET}] {message}")
    else:
        print(f"[{YELLOW}WARN{RESET}] {message}")

def test_enumerate_audio_devices():
    print_header("VESPER CALL SYSTEM DIAGNOSTICS")
    devices = enumerate_devices()
    if devices:
        report_status(f"Audio devices enumerated ({len(devices)} found)", "pass")
        for dev in devices:
            print(f"  - [{dev['index']}] {dev['name']} (In: {dev['max_input_channels']}, Out: {dev['max_output_channels']})")
    else:
        report_status("No audio devices found or sounddevice not installed.", "fail")

def test_call_audio_bridge(in_idx: str = None, out_idx: str = None):
    try:
        bridge = CallAudioDeviceBridge()
        if in_idx: bridge.input_device_name = in_idx
        if out_idx: bridge.output_device_name = out_idx
        
        # Test loopback callback
        def on_rx(data):
            bridge.send_audio(data)
            
        bridge.on_audio_rx = on_rx
        bridge.start()
        report_status("Call Audio Bridge started successfully (loopback active).", "pass")
        time.sleep(2) # Run for 2 seconds
        bridge.stop()
        report_status("Call Audio Bridge stopped successfully.", "pass")
    except Exception as e:
        report_status(f"Call Audio Bridge test failed: {e}", "fail")

async def test_websocket_audio_bridge(port: int = 8770):
    bridge = WebSocketCallAudioBridge(port=port)
    try:
        await bridge._start_server()
        report_status(f"WebSocket bridge listening on :{port}", "pass")
        await asyncio.sleep(1)
        await bridge.stop_async()
        report_status("WebSocket bridge stopped successfully.", "pass")
    except Exception as e:
        report_status(f"WebSocket bridge failed: {e}", "fail")

async def test_gemini_call_session():
    session = CallGeminiSession()
    try:
        # We don't start fully unless API key is present
        report_status("Gemini Live session initialized (API test skipped).", "warn")
    except Exception as e:
        report_status(f"Gemini Live session failed: {e}", "fail")

async def run_full_diagnostic():
    test_enumerate_audio_devices()
    test_call_audio_bridge()
    await test_websocket_audio_bridge()
    await test_gemini_call_session()
    print(f"\n{GREEN}======================================={RESET}\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vesper Call System Diagnostics")
    parser.add_argument("--devices", action="store_true", help="Enumerate devices")
    parser.add_argument("--loopback", action="store_true", help="Test audio loopback")
    parser.add_argument("--websocket", action="store_true", help="Test WebSocket server")
    parser.add_argument("--gemini", action="store_true", help="Test Gemini Live")
    parser.add_argument("--all", action="store_true", help="Run all diagnostics")
    
    args = parser.parse_args()
    
    if len(sys.argv) == 1 or args.all:
        asyncio.run(run_full_diagnostic())
    else:
        if args.devices:
            test_enumerate_audio_devices()
        if args.loopback:
            test_call_audio_bridge()
        if args.websocket:
            asyncio.run(test_websocket_audio_bridge())
        if args.gemini:
            asyncio.run(test_gemini_call_session())

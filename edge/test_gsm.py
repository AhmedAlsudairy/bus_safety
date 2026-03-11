"""
GSM modem test script — run standalone from the edge/ directory.

Tests (in order):
  1. Serial port opens
  2. Modem responds to AT (alive check)
  3. SIM card is present  (AT+CPIN?)
  4. Signal strength       (AT+CSQ)
  5. Network registration  (AT+CREG?)
  6. Send a real SMS test message to GSM_ALERT_NUMBER

Usage:
  cd /home/ahmed/Desktop/bus_safety/edge
  sudo /home/ahmed/dhtenv/bin/python test_gsm.py

Optional overrides via env vars or .env:
  GSM_PORT=/dev/ttyUSB1  GSM_BAUD=115200 python test_gsm.py
"""

import sys
import time
import logging

# ── Bootstrap path so local modules resolve ───────────────────
import os
sys.path.insert(0, os.path.dirname(__file__))

logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)-7s] %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("test_gsm")

import config  # loads .env

PASS = "\033[32mPASS\033[0m"
FAIL = "\033[31mFAIL\033[0m"
WARN = "\033[33mWARN\033[0m"
INFO = "\033[36mINFO\033[0m"

results: list[tuple[str, str]] = []


def check(label: str, ok: bool, detail: str = "") -> bool:
    tag = PASS if ok else FAIL
    line = f"  [{tag}] {label}"
    if detail:
        line += f"  →  {detail}"
    print(line)
    results.append((label, "PASS" if ok else "FAIL"))
    return ok


# ─────────────────────────────────────────────────────────────
# 1. Import pyserial
# ─────────────────────────────────────────────────────────────
print("\n── Step 1: Import serial ───────────────────────────────")
try:
    import serial
    check("pyserial importable", True)
except ImportError as e:
    check("pyserial importable", False, str(e))
    print("\nInstall with:  pip install pyserial")
    sys.exit(1)

# ─────────────────────────────────────────────────────────────
# 2. Detect / confirm port
# ─────────────────────────────────────────────────────────────
print("\n── Step 2: Detect serial port ─────────────────────────")
import glob

usb_ports = sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*"))
print(f"  [{INFO}] USB/ACM ports found: {usb_ports or 'none'}")
print(f"  [{INFO}] Configured GSM_PORT : {config.GSM_PORT}")
print(f"  [{INFO}] Configured GSM_BAUD : {config.GSM_BAUD}")
port_exists = os.path.exists(config.GSM_PORT)
check("GSM_PORT exists on filesystem", port_exists, config.GSM_PORT)
if not port_exists and usb_ports:
    print(f"  [{WARN}] Tip: try  GSM_PORT={usb_ports[0]} python test_gsm.py")

# ─────────────────────────────────────────────────────────────
# 3. Open serial port
# ─────────────────────────────────────────────────────────────
print("\n── Step 3: Open serial port ───────────────────────────")
port = None
try:
    port = serial.Serial(config.GSM_PORT, config.GSM_BAUD, timeout=3)
    time.sleep(1.0)
    port.reset_input_buffer()
    check("Port opened", True, f"{config.GSM_PORT} @ {config.GSM_BAUD}")
except Exception as e:
    check("Port opened", False, str(e))
    sys.exit(1)


def at(cmd: str, wait_for: str = "OK", timeout: float = 4.0) -> str:
    port.write((cmd + "\r\n").encode())
    deadline = time.monotonic() + timeout
    resp = ""
    while time.monotonic() < deadline:
        line = port.readline().decode(errors="replace")
        resp += line
        stripped = line.strip()
        if stripped and (wait_for in stripped or "ERROR" in stripped):
            break
    return resp.strip()


# ─────────────────────────────────────────────────────────────
# 4. AT liveness
# ─────────────────────────────────────────────────────────────
print("\n── Step 4: AT liveness (ping) ─────────────────────────")
r = at("AT")
print(f"  [{INFO}] Response: {repr(r)}")
check("Modem responds to AT", "OK" in r)

# Disable echo for cleaner output
at("ATE0")

# ─────────────────────────────────────────────────────────────
# 5. Modem model info
# ─────────────────────────────────────────────────────────────
print("\n── Step 5: Modem model ────────────────────────────────")
r = at("ATI")
print(f"  [{INFO}] ATI: {repr(r)}")
check("ATI responded", bool(r))

# ─────────────────────────────────────────────────────────────
# 6. SIM card
# ─────────────────────────────────────────────────────────────
print("\n── Step 6: SIM card status ────────────────────────────")
r = at("AT+CPIN?")
print(f"  [{INFO}] AT+CPIN?: {repr(r)}")
sim_ready = "READY" in r
check("SIM card present & unlocked", sim_ready, r)
if "+CPIN: SIM PIN" in r:
    print(f"  [{WARN}] SIM requires PIN — add AT+CPIN=<pin> to gsm.py init()")
if not sim_ready:
    print(f"  [{WARN}] Cannot send SMS without a working SIM — stopping early")
    port.close()
    sys.exit(1)

# ─────────────────────────────────────────────────────────────
# 7. Signal strength
# ─────────────────────────────────────────────────────────────
print("\n── Step 7: Signal strength (AT+CSQ) ───────────────────")
r = at("AT+CSQ")
print(f"  [{INFO}] AT+CSQ: {repr(r)}")
# +CSQ: <rssi>,<ber>  rssi 0–31 (99=unknown), >=10 is usable
try:
    rssi_str = r.split("+CSQ:")[1].split(",")[0].strip()
    rssi = int(rssi_str)
    dbm  = -113 + (rssi * 2) if rssi < 99 else None
    label = f"rssi={rssi}" + (f"  (~{dbm} dBm)" if dbm else "  (unknown)")
    check("Signal readable", rssi != 99, label)
    if rssi < 10:
        print(f"  [{WARN}] Signal is weak (rssi={rssi}) — SMS may fail outdoors")
except Exception:
    check("Signal readable", False, r)

# ─────────────────────────────────────────────────────────────
# 8. Network registration
# ─────────────────────────────────────────────────────────────
print("\n── Step 8: Network registration (AT+CREG?) ────────────")
r = at("AT+CREG?", timeout=5.0)
print(f"  [{INFO}] AT+CREG?: {repr(r)}")
# stat 1 = registered home, 5 = registered roaming
try:
    stat = int(r.split("+CREG:")[1].split(",")[-1].split()[0].strip())
    registered = stat in (1, 5)
    label = {1: "home network", 5: "roaming"}.get(stat, f"stat={stat}")
    check("Registered on network", registered, label)
    if not registered:
        print(f"  [{WARN}] Not registered (stat={stat}) — SMS will fail")
        port.close()
        sys.exit(1)
except Exception:
    check("Network registration parsed", False, r)

# ─────────────────────────────────────────────────────────────
# 9. SMS text mode
# ─────────────────────────────────────────────────────────────
print("\n── Step 9: Set SMS text mode ──────────────────────────")
r = at("AT+CMGF=1")
print(f"  [{INFO}] AT+CMGF=1: {repr(r)}")
check("Text mode set", "OK" in r)

# ─────────────────────────────────────────────────────────────
# 10. Send test SMS
# ─────────────────────────────────────────────────────────────
print("\n── Step 10: Send test SMS ─────────────────────────────")
number = config.GSM_ALERT_NUMBER
msg    = f"[BusTest] GSM modem OK — {time.strftime('%H:%M:%S')}"
print(f"  [{INFO}] Sending to : {number}")
print(f"  [{INFO}] Message    : {msg}")

port.write(f'AT+CMGS="{number}"\r\n'.encode())
# Wait for '>' prompt
deadline = time.monotonic() + 5
buf = ""
while time.monotonic() < deadline:
    chunk = port.readline().decode(errors="replace")
    buf += chunk
    if ">" in buf:
        break

if ">" not in buf:
    check("Got '>' prompt", False, f"Response was: {repr(buf)}")
    port.close()
    sys.exit(1)

check("Got '>' prompt", True)

# Send body + Ctrl-Z
port.write((msg + "\x1a").encode())
deadline = time.monotonic() + 20
resp = ""
while time.monotonic() < deadline:
    line = port.readline().decode(errors="replace")
    resp += line
    if "+CMGS" in line:
        break
    if "ERROR" in line:
        break

print(f"  [{INFO}] Final response: {repr(resp)}")
sent = "+CMGS" in resp
check("SMS transmitted (+CMGS confirmed)", sent)

# ─────────────────────────────────────────────────────────────
# Clean up
# ─────────────────────────────────────────────────────────────
port.close()

# ─────────────────────────────────────────────────────────────
# Summary
# ─────────────────────────────────────────────────────────────
print("\n── Summary ─────────────────────────────────────────────")
passed = sum(1 for _, s in results if s == "PASS")
failed = sum(1 for _, s in results if s == "FAIL")
for label, status in results:
    tag = PASS if status == "PASS" else FAIL
    print(f"  [{tag}] {label}")
print(f"\n  Total: {passed} passed, {failed} failed")
sys.exit(0 if failed == 0 else 1)

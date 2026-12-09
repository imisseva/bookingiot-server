"""Bluetooth speaker auto-connect helper for Raspberry Pi."""
from __future__ import annotations

import logging
import shutil
import subprocess

LOG = logging.getLogger(__name__)


def ensure_bluetooth_speaker_connected(
    mac: str,
    *,
    sink: str | None = None,
    timeout: float = 10.0,
    runner=subprocess.run,
    which=shutil.which,
) -> bool:
    """Connect to the configured Bluetooth speaker MAC on startup if needed."""
    mac = (mac or "").strip()
    if not mac:
        return False

    if not which("bluetoothctl"):
        LOG.warning("bluetoothctl not found; skipping Bluetooth auto-connect for %s", mac)
        return False

    connected = False
    try:
        info = runner(
            ["bluetoothctl", "info", mac],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if info.returncode == 0 and "Connected: yes" in (info.stdout or ""):
            LOG.info("Bluetooth speaker %s already connected", mac)
            connected = True
    except Exception as exc:
        LOG.warning("Failed checking Bluetooth speaker %s: %s", mac, exc)

    if not connected:
        LOG.info("Connecting to Bluetooth speaker %s...", mac)
        try:
            res = runner(
                ["bluetoothctl", "connect", mac],
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
            out = (res.stdout or "") + (res.stderr or "")
            if res.returncode == 0 or "Connection successful" in out:
                LOG.info("Bluetooth speaker %s connected", mac)
                connected = True
            else:
                LOG.warning("Bluetooth connect %s failed: %s", mac, out.strip())
        except Exception as exc:
            LOG.warning("Bluetooth connect %s timed out/failed: %s", mac, exc)

    if connected and which("pactl"):
        _set_default_sink_if_available(mac, sink=sink, runner=runner)

    return connected


def _set_default_sink_if_available(mac: str, *, sink: str | None, runner):
    target_sink = sink
    if not target_sink:
        mac_token = mac.replace(":", "_").lower()
        try:
            sinks = runner(
                ["pactl", "list", "short", "sinks"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            for line in (sinks.stdout or "").splitlines():
                parts = line.split()
                if len(parts) >= 2 and mac_token in parts[1].lower():
                    target_sink = parts[1]
                    break
        except Exception:
            return

    if target_sink:
        try:
            runner(
                ["pactl", "set-default-sink", target_sink],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            LOG.info("Set default audio sink to %s", target_sink)
        except Exception as exc:
            LOG.debug("Could not set default sink %s: %s", target_sink, exc)

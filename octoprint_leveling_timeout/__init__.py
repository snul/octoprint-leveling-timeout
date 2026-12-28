"""Watch for stalls after mesh bed leveling commands in OctoPrint print jobs."""

import http.client
import re
import secrets
import threading
import time

import octoprint.plugin

__plugin_name__ = "OctoPrint-Leveling-Timeout"
__plugin_pythoncompat__ = ">=3.8,<4"
__plugin_version__ = "1.0.1"

_P1 = re.compile(r"(?:^|\s)P0*1(?=\s|$|[A-Z])", re.I)
_END = {"PrintDone", "PrintFailed", "PrintCancelled", "PrintCancelling",
        "Disconnected", "Disconnecting", "Error", "Connecting"}


def _clean_title(value):
    # Keep the ntfy Title header on a single line, including for API requests.
    if not isinstance(value, str) or not value.isprintable():
        return ""
    return value.strip()[:80].rstrip()


class LevelingPlugin(octoprint.plugin.SettingsPlugin, octoprint.plugin.TemplatePlugin,
                     octoprint.plugin.StartupPlugin, octoprint.plugin.ShutdownPlugin,
                     octoprint.plugin.AssetPlugin, octoprint.plugin.EventHandlerPlugin,
                     octoprint.plugin.SimpleApiPlugin):
    def __init__(self):
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._session = 0
        self._path = None
        self._lines = 0
        self._watch = None
        self._progress = None

    def get_settings_defaults(self):
        return dict(minutes=10, emergency=False, push=False, topic="", title="")

    def get_settings_restricted_paths(self):
        return {"admin": [["topic"]]}

    def get_settings_reauth_requirements(self):
        return {"emergency": True, "push": True}

    def get_template_configs(self):
        return [dict(type="settings", name="Leveling Timeout", custom_bindings=True)]

    def is_template_autoescaped(self):
        return True

    def get_assets(self):
        return {"js": ["js/leveling.js"]}

    def is_api_adminonly(self):
        return True

    def is_api_protected(self):
        return True

    def get_api_commands(self):
        return {"test": []}

    def on_api_command(self, command, data):
        if command == "test":
            self._notify("Test notification from Leveling Timeout.", warning=False,
                         title=data.get("title"), push=data.get("push", True) is True)

    def _minutes(self):
        try:
            n = self._settings.get_int(["minutes"])
            return n if 3 <= n <= 60 else 10
        except (TypeError, ValueError):
            return 10

    def on_settings_save(self, data):
        was_on = self._settings.get_boolean(["push"])
        clean = {k: v for k, v in data.items() if k in ("push", "emergency", "minutes")}
        if "title" in data:
            clean["title"] = _clean_title(data["title"])
        if "minutes" in clean:
            try:
                n = int(clean["minutes"])
                clean["minutes"] = n if 3 <= n <= 60 else 10
            except (TypeError, ValueError):
                clean["minutes"] = 10
        for key in ("push", "emergency"):
            if key in clean:
                clean[key] = clean[key] is True
        super().on_settings_save(clean)
        if not was_on and self._settings.get_boolean(["push"]):
            self._notify("Test notification. Push notifications are enabled.", warning=False)

    def on_after_startup(self):
        if not self._settings.get(["topic"]):
            self._settings.set(["topic"], "leveling-" + secrets.token_hex(16))
            self._settings.save()
        threading.Thread(target=self._worker, name=__plugin_name__, daemon=True).start()

    def on_shutdown(self):
        self._stop.set()
        with self._lock:
            self._session += 1
            self._path = self._watch = None

    def on_event(self, event, payload):
        if event != "PrintStarted" and event not in _END:
            return
        with self._lock:
            self._session += 1
            self._path = self._watch = None
            self._lines = 0
            if event == "PrintStarted" and payload and payload.get("origin") == "local":
                self._path = payload.get("path") or payload.get("name")

    def sent(self, comm_instance, phase, cmd, cmd_type, gcode, subcode=None,
             tags=None, *args, **kwargs):
        # Only the actual job stream counts. M105 polling and console commands
        # must neither re-arm nor clear the timer. No I/O on the serial thread.
        if phase != "sent" or not tags or "source:file" not in tags or not self._path:
            return
        with self._lock:
            if not self._path:
                return
            if self._watch is not None:
                self._progress = time.monotonic() - self._watch[2]
            self._watch = None
            self._lines += 1
            if self._lines > 500:
                self._path = None
                return
            if gcode != "G29":
                return
            code = cmd.split(";", 1)[0].strip().upper()
            if code == "G29" or _P1.search(code):
                self._watch = (self._session, self._path, time.monotonic())

    def _worker(self):
        while not self._stop.wait(1.0):
            try:
                self._tick()
            except Exception:
                self._logger.exception("Failed to check the leveling timer")

    def _tick(self):
        now = time.monotonic()
        with self._lock:
            elapsed, self._progress = self._progress, None
            watch = self._watch
        if elapsed is not None:
            self._logger.info("G29 detected. Next file command sent after %.1f s.", elapsed)
        if watch is None or self._stop.is_set():
            return
        minutes = self._minutes()
        if now - watch[2] < minutes * 60:
            return

        # Do not call printer methods or block on network I/O inside _lock.
        state = self._printer.get_current_data()
        fileinfo = ((state.get("job") or {}).get("file") or {})
        same = (fileinfo.get("origin") == "local" and
                (fileinfo.get("path") or fileinfo.get("name")) == watch[1])
        paused = self._printer.is_paused() or self._printer.is_pausing()
        active = self._printer.is_printing() and not self._printer.is_cancelling()
        emergency = active and not paused and self._settings.get_boolean(["emergency"])
        with self._lock:
            if self._watch is not watch or watch[0] != self._session:
                return
            self._watch = None
            if not same or (not active and not paused) or self._stop.is_set():
                return
        intro = f"No new file command for {minutes} minutes after G29. "
        if not emergency:
            mode = "OctoPrint is paused." if paused else "Alerts only."
            self._notify(intro + mode + " Check the printer and its heaters.")
            return
        try:
            self._printer.commands("M112", force=True)
        except Exception:
            self._logger.exception("Could not request an emergency stop")
            self._notify(intro + "Emergency stop request failed. Check the printer now.")
        else:
            self._notify(intro + "M112 requested. Heater shutdown is unconfirmed. "
                         "Check the heaters at the printer. Restart after an emergency stop.")

    def _notify(self, text, warning=True, *, title=None, push=True):
        (self._logger.warning if warning else self._logger.info)(text)
        title = _clean_title(self._settings.get(["title"]) if title is None else title)
        # A test can opt out of push, but cannot enable it before settings are saved.
        if push and self._settings.get_boolean(["push"]):
            topic = self._settings.get(["topic"])
            if isinstance(topic, str) and re.fullmatch(r"leveling-[0-9a-f]{32}", topic):
                threading.Thread(target=self._push, args=(topic, text, warning, title),
                                 name=f"{__plugin_name__}-Push", daemon=True).start()
        self._popup(text, warning, title)

    def _popup(self, text, warning, title):
        try:
            self._plugin_manager.send_plugin_message(
                self._identifier, dict(message=text, warning=warning, title=title)
            )
        except Exception:
            self._logger.exception("Could not display the OctoPrint notification")

    def _push(self, topic, text, warning, title):
        # Fixed endpoint, no redirects and no file names, URLs or API keys.
        connection = None
        try:
            connection = http.client.HTTPSConnection("ntfy.sh", timeout=8)
            # http.client encodes string headers as Latin-1. ntfy expects UTF-8.
            header = title or __plugin_name__
            if not header.isascii():
                header = header.encode("utf-8")
            connection.request("POST", "/" + topic, body=text.encode("utf-8"),
                               headers={"Title": header,
                                        "Priority": "4" if warning else "3",
                                        "Content-Type": "text/plain; charset=utf-8"})
            if not 200 <= connection.getresponse().status < 300:
                raise RuntimeError("push failed")
        except Exception:
            error = "Could not send the notification to ntfy.sh. Check your connection and ntfy settings."
            self._logger.warning(error)
            self._popup(error, True, title)
        finally:
            if connection is not None:
                connection.close()


def __plugin_load__():
    global __plugin_implementation__, __plugin_hooks__
    __plugin_implementation__ = LevelingPlugin()
    __plugin_hooks__ = {
        "octoprint.comm.protocol.gcode.sent": __plugin_implementation__.sent,
    }

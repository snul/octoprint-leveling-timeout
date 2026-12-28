"""Offline behavior checks for OctoPrint-Leveling-Timeout. No devices or network."""
import logging
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
octoprint = types.ModuleType("octoprint")
octoprint.plugin = types.ModuleType("octoprint.plugin")
for name in ("SettingsPlugin", "TemplatePlugin", "StartupPlugin", "ShutdownPlugin",
             "AssetPlugin", "EventHandlerPlugin", "SimpleApiPlugin"):
    setattr(octoprint.plugin, name, type(name, (), {}))
with patch.dict(sys.modules, {"octoprint": octoprint, "octoprint.plugin": octoprint.plugin}):
    import octoprint_leveling_timeout as plugin


class ProbeChecks(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.emergency = True  # Exercise guards with automatic stopping enabled.
        timer = patch("time.monotonic", side_effect=lambda: self.now)
        timer.start()
        self.addCleanup(timer.stop)
        self.p = p = plugin.LevelingPlugin()
        p._logger = logging.getLogger("leveling-tests")
        p._settings = Mock()
        p._settings.get_boolean.side_effect = lambda key: key == ["emergency"] and self.emergency
        p._settings.get_int.return_value = 10
        p._notify = Mock()
        p._printer = pr = Mock()
        self.addCleanup(pr.cancel_print.assert_not_called)
        pr.is_printing.return_value = True
        pr.is_paused.return_value = False
        pr.is_pausing.return_value = False
        pr.is_cancelling.return_value = False
        self.job = {"origin": "local", "path": "file.gcode"}
        pr.get_current_data.return_value = {"job": {"file": self.job}}
        p.on_event("PrintStarted", self.job.copy())

    def send(self, cmd="G29 P1", source="source:file"):
        self.p.sent(None, "sent", cmd, None, cmd.split()[0], tags={source})

    def tick(self, elapsed=601):
        self.now = 100.0 + elapsed
        self.p._tick()

    def no_stop(self):
        self.p._printer.commands.assert_not_called()

    def test_timeout_triggers_only_once(self):
        self.send()
        self.tick(599)
        self.no_stop()
        self.p._notify.assert_not_called()
        self.tick(600)
        self.p._printer.commands.assert_called_once_with("M112", force=True)
        self.assertIn("M112", self.p._notify.call_args.args[0])
        self.tick(603)
        self.tick(690)
        self.p._notify.assert_called_once()
        self.p._printer.commands.assert_called_once_with("M112", force=True)

    def test_alert_only(self):
        self.emergency = False
        self.send()
        self.tick()
        self.no_stop()
        self.p._notify.assert_called_once()

    def test_pause_only_alerts(self):
        self.send()
        self.p._printer.is_paused.return_value = True
        self.p._printer.is_printing.return_value = False
        self.p.on_event("PrintPaused", self.job.copy())
        self.tick()
        self.no_stop()
        self.p._notify.assert_called_once()

    def test_interpolation_is_progress(self):
        self.send()
        self.send("G29 P3.2")
        self.tick()
        self.no_stop()

    def test_move_is_progress(self):
        self.send()
        self.send("G1 X8 Y3")
        self.tick()
        self.no_stop()

    def test_different_job(self):
        self.send()
        self.job["path"] = "other.gcode"
        self.tick()
        self.no_stop()

    def test_cancelled(self):
        self.send()
        self.p.on_event("PrintCancelled", self.job.copy())
        self.tick()
        self.no_stop()

    def test_restart_same_path(self):
        self.send()
        self.p.on_event("PrintStarted", self.job.copy())
        self.tick()
        self.no_stop()

    def test_manual_api_command(self):
        self.send(source="source:api")
        self.tick()
        self.no_stop()

    def test_nozzle_cleaning(self):
        self.send("G29 P9 X10 Y-4 W32 H4")
        self.tick()
        self.no_stop()

    def test_other_phase(self):
        self.send("G29 P10")
        self.tick()
        self.no_stop()

    def test_temperature_polling_preserves_timer(self):
        self.send("G29 P1 X0 Y0 W50 H20 C")
        self.send("M105", "source:plugin")
        self.tick()
        self.p._printer.commands.assert_called_once_with("M112", force=True)

    def test_plain_probe(self):
        self.send("G29")
        self.tick()
        self.p._printer.commands.assert_called_once_with("M112", force=True)

    def test_failed_emergency_does_not_repeat(self):
        self.send()
        self.p._printer.commands.side_effect = RuntimeError("offline")
        with self.assertLogs("leveling-tests", level="ERROR"):
            self.tick()
        self.tick(1000)
        self.p._printer.commands.assert_called_once_with("M112", force=True)
        self.p._notify.assert_called_once()

    def test_inactive_printer(self):
        self.send()
        self.p._printer.is_printing.return_value = False
        self.tick()
        self.no_stop()

    def test_disabled_before_timeout(self):
        self.send()
        self.emergency = False
        self.tick()
        self.no_stop()
        self.p._notify.assert_called_once()

    def test_emergency_pausing(self):
        self.send()
        self.p._printer.is_pausing.return_value = True
        self.tick()
        self.no_stop()
        self.p._notify.assert_called_once()

    def test_emergency_cancelling(self):
        self.send()
        self.p._printer.is_cancelling.return_value = True
        self.tick()
        self.no_stop()

    def test_default_settings(self):
        st = self.p.get_settings_defaults()
        self.assertEqual(st, {"minutes": 10, "emergency": False, "push": False,
                              "topic": "", "title": ""})

    def test_next_probe_restarts(self):
        self.send()
        self.tick(300)
        self.send("G29 P1 X0 Y0 W50 H20 C")
        self.tick(601)
        self.no_stop()
        self.tick(900)
        self.p._printer.commands.assert_called_once_with("M112", force=True)

    def test_disconnect_before_timeout(self):
        self.send()
        self.p.on_event("Disconnected", {})
        self.tick()
        self.no_stop()

    def test_configured_interval(self):
        self.p._settings.get_int.return_value = 15
        self.send()
        self.tick(899)
        self.no_stop()
        self.tick(900)
        self.p._printer.commands.assert_called_once_with("M112", force=True)

    def test_stop_after_startup_window(self):
        for i in range(500):
            self.send("G1 X8 Y3")
        self.send()
        self.tick()
        self.no_stop()

    def test_nonlocal(self):
        self.p.on_event("PrintStarted", {"origin": "sdcard", "path": "file.gcode"})
        self.send()
        self.tick()
        self.no_stop()

    def test_no_repeat_for_new_job_without_probe(self):
        self.send()
        self.tick()
        self.p.on_event("PrintStarted", self.job.copy())
        self.tick(999)
        self.assertEqual(self.p._notify.call_count, 1)

    def test_progress_during_check(self):
        self.send()

        def advance():
            self.send("G29 P3.2")
            return {"job": {"file": self.job}}

        self.p._printer.get_current_data.side_effect = advance
        self.tick()
        self.no_stop()

    def test_plugin_name_and_settings_title(self):
        self.assertEqual(plugin.__plugin_name__, "OctoPrint-Leveling-Timeout")
        self.assertEqual(self.p.get_template_configs()[0]["name"], "Leveling Timeout")

    def test_initialization(self):
        plugin.__plugin_load__()
        self.assertIn("octoprint.comm.protocol.gcode.sent", plugin.__plugin_hooks__)


class NotificationChecks(unittest.TestCase):
    """Run notification workers synchronously with a fake HTTPS transport."""

    def setUp(self):
        self.p = p = plugin.LevelingPlugin()
        p._logger = Mock()
        p._identifier = "leveling_timeout"
        p._plugin_manager = Mock()
        self.popup = p._plugin_manager.send_plugin_message
        self.settings = p.get_settings_defaults()
        self.topic = "leveling-" + "a" * 32
        self.settings["topic"] = self.topic
        p._settings = Mock()
        p._settings.get.side_effect = lambda path: self.settings[path[0]]
        p._settings.get_boolean.side_effect = p._settings.get.side_effect
        p._settings.get_int.side_effect = p._settings.get.side_effect
        p._settings.set.side_effect = lambda path, value: self.settings.update({path[0]: value})

        # Block real sockets too, so a change to the transport cannot contact ntfy.
        socket_guard = patch.object(plugin.http.client.socket, "create_connection",
                                    side_effect=AssertionError("Network disabled"))
        blocked = socket_guard.start()
        self.addCleanup(socket_guard.stop)
        self.addCleanup(blocked.assert_not_called)
        https = patch.object(plugin.http.client, "HTTPSConnection", autospec=True)
        self.https = https.start()
        self.addCleanup(https.stop)
        self.connection = self.https.return_value
        self.connection.getresponse.return_value.status = 200

        def immediate_thread(*, target, args=(), **kwargs):
            return types.SimpleNamespace(start=lambda: target(*args))

        threads = patch.object(plugin.threading, "Thread", side_effect=immediate_thread)
        threads.start()
        self.addCleanup(threads.stop)

    def assert_private(self, *secrets):
        output = repr((self.popup.call_args_list, self.p._logger.mock_calls))
        for value in (self.topic, *secrets):
            self.assertNotIn(value, output)

    def test_new_topic_is_persisted_once_and_admin_only(self):
        self.settings["topic"] = ""
        with patch.object(self.p, "_worker"):
            self.p.on_after_startup()
            topic = self.settings["topic"]
            self.assertRegex(topic, r"^leveling-[a-f0-9]{32}$")
            self.p.on_after_startup()
        self.assertEqual(self.settings["topic"], topic)
        self.p._settings.save.assert_called_once()
        self.assertIn(["topic"], self.p.get_settings_restricted_paths()["admin"])
        self.https.assert_not_called()
        self.assert_private(topic)

    def test_push_is_opt_in_and_only_tests_on_enable(self):
        def save_settings(data):
            self.settings.update(data)

        with patch.object(octoprint.plugin.SettingsPlugin, "on_settings_save",
                          create=True, side_effect=save_settings):
            self.p.on_settings_save({"minutes": "15", "push": False})
            self.https.assert_not_called()
            self.p.on_settings_save({"push": True, "title": "  OctoPrint Leveling Timeout  "})
            self.p.on_settings_save({"push": True, "minutes": "20"})
            self.connection.request.assert_called_once()
            self.assertIn(b"Test notification", self.connection.request.call_args.kwargs["body"])
            self.assertEqual(self.settings["title"], "OctoPrint Leveling Timeout")
            self.assertEqual(self.popup.call_args.args[1]["title"], "OctoPrint Leveling Timeout")
            headers = self.connection.request.call_args.kwargs["headers"]
            self.assertEqual(headers["Title"], "OctoPrint Leveling Timeout")
            self.assertEqual(headers["Priority"], "4")
            self.assertFalse(self.popup.call_args.args[1]["warning"])
            self.assert_private()

    def test_settings_cannot_override_topic(self):
        with patch.object(octoprint.plugin.SettingsPlugin, "on_settings_save",
                          create=True) as save:
            self.p.on_settings_save({"topic": "untrusted", "minutes": "0", "emergency": "false"})
            save.assert_called_once_with({"minutes": 10, "emergency": False})
            self.https.assert_not_called()

    def test_popup_only_by_default(self):
        self.p._notify("Check the printer.")
        self.https.assert_not_called()
        self.popup.assert_called_once_with(
            "leveling_timeout", {"message": "Check the printer.", "warning": True, "title": ""}
        )
        self.assert_private()

    def test_manual_test_is_admin_only_and_cannot_enable_push(self):
        self.assertTrue(self.p.is_api_adminonly())
        self.assertTrue(self.p.is_api_protected())
        self.assertIn("test", self.p.get_api_commands())
        self.settings["emergency"] = True
        self.p._printer = Mock()
        self.p.on_api_command("test", {"title": "OctoPrint Leveling Timeout", "push": True})
        self.https.assert_not_called()
        self.assertFalse(self.p._printer.mock_calls)
        self.popup.assert_called_once()
        notice = self.popup.call_args.args[1]
        self.assertEqual(notice["title"], "OctoPrint Leveling Timeout")
        self.assertFalse(notice["warning"])
        self.assertIn("Test notification", notice["message"])
        self.assertFalse(self.settings["push"])
        self.assertEqual(self.settings["title"], "")

    def test_manual_test_previews_title_without_changing_alerts(self):
        self.settings.update(push=True, title="OctoPrint Leveling Timeout")
        self.p.on_api_command("test", {"title": " L2 ", "push": True})
        headers = self.connection.request.call_args.kwargs["headers"]
        self.assertEqual(headers["Title"], "L2")
        self.assertEqual(headers["Priority"], "4")
        self.assertEqual(self.popup.call_args.args[1]["title"], "L2")
        self.p._notify("Timeout.")
        self.assertEqual(self.connection.request.call_args.kwargs["headers"]["Title"], "OctoPrint Leveling Timeout")
        self.assertEqual(self.popup.call_args.args[1]["title"], "OctoPrint Leveling Timeout")
        self.assert_private()

    def test_unchecked_push_keeps_manual_test_local(self):
        self.settings.update(push=True, title="OctoPrint Leveling Timeout")
        self.p.on_api_command("test", {"push": False})
        self.https.assert_not_called()
        self.assertEqual(self.popup.call_args.args[1]["title"], "OctoPrint Leveling Timeout")
        self.assertTrue(self.settings["push"])

    def test_empty_or_invalid_title_uses_defaults(self):
        self.settings.update(push=True, title="OctoPrint Leveling Timeout")
        for title in ("", "  ", "OctoPrint Leveling Timeout\r\nPriority: 5", "OctoPrint Leveling Timeout\x00", ["OctoPrint Leveling Timeout"]):
            with self.subTest(title=title):
                self.p.on_api_command("test", {"title": title})
                self.assertEqual(self.popup.call_args.args[1]["title"], "")
                headers = self.connection.request.call_args.kwargs["headers"]
                self.assertEqual(headers["Title"], plugin.__plugin_name__)

    def test_utf8_title_is_bounded_and_preserved_on_push_failure(self):
        self.settings.update(push=True, title="Drucker Süd " + "x" * 100)
        self.connection.getresponse.return_value.status = 500
        self.p._notify("Timeout.")
        expected = self.settings["title"][:80]
        headers = self.connection.request.call_args.kwargs["headers"]
        self.assertEqual(headers["Title"], expected.encode("utf-8"))
        self.assertEqual(self.popup.call_count, 2)
        for call in self.popup.call_args_list:
            self.assertEqual(call.args[1]["title"], expected)

    def test_push_is_utf8_post_to_ntfy(self):
        self.settings["push"] = True
        message = "Check nozzle temperature (°C)."
        self.p._notify(message)
        self.https.assert_called_once()
        self.assertEqual(self.https.call_args.args[0], "ntfy.sh")
        self.connection.request.assert_called_once()
        request = self.connection.request.call_args
        self.assertEqual(request.args, ("POST", "/" + self.topic))
        self.assertEqual(request.kwargs["body"], message.encode("utf-8"))
        headers = request.kwargs["headers"]
        self.assertEqual(headers["Title"], plugin.__plugin_name__)
        self.assertEqual(headers["Priority"], "4")
        self.assertNotIn(self.topic, repr(headers))
        self.assertNotIn("authorization", {key.lower() for key in headers})
        self.connection.close.assert_called_once()
        self.assert_private()

    def test_malformed_topic_stays_local(self):
        self.settings["push"] = True
        for invalid in ("https://example.invalid/sensitive", self.topic + "/other",
                        self.topic[:-1], self.topic.upper(), self.topic + "\n", None):
            with self.subTest(topic=invalid):
                self.settings["topic"] = invalid
                self.popup.reset_mock()
                self.p._notify("Check the printer.")
                self.https.assert_not_called()
                self.popup.assert_called()
                self.assert_private()
                if invalid:
                    self.assertNotIn(invalid, repr(self.popup.call_args_list))
                    self.assertNotIn(invalid, repr(self.p._logger.mock_calls))

    def test_connection_error_stays_private(self):
        self.settings["push"] = True
        self.https.side_effect = OSError("private-error " + self.topic)
        self.p._notify("Timeout.")
        self.https.assert_called_once()
        self.assertEqual(self.popup.call_count, 2)
        self.assert_private("private-error")

    def test_request_error_does_not_expose_topic_or_exception(self):
        self.settings["push"] = True
        self.connection.request.side_effect = OSError("private-error " + self.topic)
        self.p._notify("Timeout.")
        self.connection.close.assert_called_once()
        self.assertEqual(self.popup.call_count, 2)
        self.assert_private("private-error")

    def test_redirect_is_not_followed(self):
        self.settings["push"] = True
        response = self.connection.getresponse.return_value
        response.status = 307
        response.getheader.return_value = "https://example.invalid/redirect"
        self.p._notify("Timeout.")
        self.https.assert_called_once()
        self.connection.request.assert_called_once()
        self.connection.close.assert_called_once()
        self.assertEqual(self.popup.call_count, 2)
        self.assert_private("example.invalid")

    def test_job_path_absent_from_notification(self):
        self.settings["push"] = True
        job = {"origin": "local", "path": "sample-folder/sample-part.gcode"}
        printer = self.p._printer = Mock()
        printer.is_printing.return_value = True
        printer.is_paused.return_value = printer.is_pausing.return_value = False
        printer.is_cancelling.return_value = False
        printer.get_current_data.return_value = {"job": {"file": job}}
        self.p.on_event("PrintStarted", job.copy())
        with patch("time.monotonic", return_value=100) as clock:
            self.p.sent(None, "sent", "G29 P1", None, "G29", tags={"source:file"})
            clock.return_value += 601
            self.p._tick()
        self.connection.request.assert_called_once()
        self.assert_private("sample-folder", "sample-part")
        request = self.connection.request.call_args
        for value in ("sample-folder", "sample-part", self.topic):
            self.assertNotIn(value, repr(request.kwargs))
        printer.commands.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)

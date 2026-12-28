# OctoPrint-Leveling-Timeout

Get an alert when a print stalls during mesh bed leveling. If your printer stops at a “Bed leveling failed” prompt, OctoPrint may still show the job as printing. This plugin watches the commands OctoPrint sends and alerts you if the print file stops advancing after a probing command.

**By default, the plugin only alerts you.** You can also enable push notifications through ntfy.sh or request an emergency stop with `M112`. No changes to your slicer profile or start G-code are required.

> **Hardware testing is still needed.** The automated tests use simulated OctoPrint interfaces. Verify the behavior on your printer under supervision. A timeout does not prove that probing failed, and the plugin cannot confirm that the heaters switched off.

## Requirements

- OctoPrint running on Python 3.8 or later within the Python 3 series.
- A local print file streamed by OctoPrint over a serial connection, such as USB.
- A start sequence that uses `G29 P1` or a standalone `G29` for bed leveling.

The plugin was designed for the Original Prusa MK4S. Check what these commands mean on your firmware before using it with another printer. Jobs started directly on the printer, through PrusaLink or through Prusa Connect are outside the scope of monitoring.

## Install and verify

1. Download the source ZIP. Leave it zipped.
2. With the printer idle, open **Settings → Plugin Manager → Get More** in OctoPrint. Install the ZIP from a local file and restart OctoPrint.
3. Open **Settings → Leveling Timeout**. Leave the emergency stop disabled for the first test.
4. Start a familiar print and watch it complete bed leveling. Look for `G29 detected. Next file command sent after` in `octoprint.log`. If this entry is missing, check the start G-code and confirm that OctoPrint is streaming the file.
5. Choose a timeout comfortably longer than the longest normal probing cycle you observe. Change settings between prints, since they also apply to a running timer.

## Settings

| Setting | Default | Effect |
| --- | --- | --- |
| Timeout in minutes | 10 | Waits 3–60 minutes for another command from the print file. |
| Request an emergency stop | Off | Requests `M112` once if the same job is still printing at timeout. |
| Notification title | Blank | Replaces the default title on OctoPrint popups and ntfy alerts with up to 80 characters, such as `OctoPrint Leveling Timeout`. |
| Push notifications | Off | Sends alerts and test messages through ntfy.sh at high priority (4). Enabling push sends one test automatically. |

Alerts appear in the OctoPrint web interface and in `octoprint.log`. If OctoPrint reports that the job is paused or pausing at timeout, the plugin only sends an alert, even when the emergency stop is enabled.

As an administrator, click **Send test notification** to preview the title in connected OctoPrint browsers before saving. The test also goes to ntfy if push notifications are already enabled and the box is still checked. Testing leaves the printer and timer alone. Save the settings to use the title for future alerts.

## How detection works

The plugin watches the first 500 commands sent from the print file. A standalone `G29` or a `G29 P1` command with optional parameters starts the timer. The next command from the file clears it. Another matching probe starts a fresh timer. Preheating before the probe does not count toward the timeout.

Temperature polls and commands sent from the terminal do not clear the timer. Other leveling phases, including `G29 P9` for nozzle cleaning on the MK4S, do not start it. A job change, cancellation, print completion or disconnection ends monitoring for that job.

The plugin cannot read a prompt on the printer display. Buffered commands can hide a stall, while a slow probe or a communication problem can trigger an alert during a healthy print.

## Emergency stop

An emergency stop can end a healthy print if the timer is too short. OctoPrint closes the serial connection when it requests `M112`. A printer with a blocked connection or a full command queue may never receive the request.

**Check the heaters at the printer.** Confirm that the target temperatures are zero and the measured temperatures are falling. Restart the MK4S after an emergency stop. Keep the printer's built-in safety features enabled.

## Optional phone alerts

1. Install the [ntfy app](https://docs.ntfy.sh/subscribe/phone/).
2. In the plugin settings, select **Send push notifications through ntfy.sh**. Subscribe to the displayed topic in the app before saving.
3. Save the settings and confirm that the test notification arrives.

The plugin generates a random topic locally for each installation. Anyone who knows the topic can read or publish messages on it. Keep it out of screenshots and issue reports. Copying an OctoPrint configuration can copy the topic as well.

Push notifications are opt-in. When enabled, the plugin sends the notification title and a short status message over HTTPS to ntfy.sh. Choose a title you are comfortable sharing with subscribers. The service receives the topic name and the connection's public IP address. The plugin does not include print filenames, camera images, G-code files or OctoPrint credentials, and it does not accept commands from ntfy.

## Run the tests

From the repository root, run the following command with Python 3.

```sh
python3 -B test_leveling.py
```

The tests use the Python standard library and simulated OctoPrint interfaces. They require no printer, network connection or OctoPrint installation.

## References

- [OctoPrint Plugin Manager](https://docs.octoprint.org/en/main/bundledplugins/pluginmanager.html)
- [OctoPrint G-code hooks](https://docs.octoprint.org/en/main/plugins/hooks.html)
- [Prusa troubleshooting for failed probing](https://help.prusa3d.com/article/probing-failed-31833-core-one-35833-core-one-l-36833-core-one-indx-17833-xl-26833-mk4s-13833-mk4-27833-mk3-9s-21833-mk3-9-28833-mk3-5s-23833-mk3-5-12833-mini_916093)
- [Prusa emergency stop guidance](https://help.prusa3d.com/article/emergency-stop-31510-core-one-35510-core-one-l-36510-core-one-indx-26510-mk4s-13510-mk4-17510-xl-27510-mk3-9s-21510-mk3-9-28510-mk3-5s-23510-mk3-5-12510-mini_401051)
- [ntfy public topics](https://docs.ntfy.sh/publish/#public-topics)

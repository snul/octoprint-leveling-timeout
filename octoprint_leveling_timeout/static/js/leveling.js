$(function () {
    "use strict";
    function LevelingTimeoutViewModel(parameters) {
        var self = this;
        self.isAdmin = parameters[1].isAdmin;
        self.testing = ko.observable(false);

        self.onBeforeBinding = function () {
            self.settings = parameters[0].settings.plugins.leveling_timeout;
        };

        self.testNotification = function () {
            var title = self.settings.title().trim();
            self.testing(true);
            OctoPrint.simpleApiCommand("leveling_timeout", "test", {
                title: title,
                push: self.settings.push()
            }).fail(function () {
                notify(title, "Could not request a test notification. Please try again.", true);
            }).always(function () {
                self.testing(false);
            });
        };

        self.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== "leveling_timeout" || !data || !data.message) return;
            notify(data.title, data.message, data.warning);
        };

        function notify(title, message, warning) {
            new PNotify({
                title: title || "OctoPrint Leveling Timeout",
                title_escape: true,
                text: message,
                text_escape: true,
                type: warning ? "error" : "info",
                hide: !warning,
                delay: 15000
            });
        }
    }
    OCTOPRINT_VIEWMODELS.push([
        LevelingTimeoutViewModel,
        ["settingsViewModel", "loginStateViewModel"],
        ["#settings_plugin_leveling_timeout"]
    ]);
});

$(function () {
    "use strict";
    function LevelingTimeoutViewModel() {
        this.onDataUpdaterPluginMessage = function (plugin, data) {
            if (plugin !== "leveling_timeout" || !data || !data.message) return;
            new PNotify({
                title: "OctoPrint-Leveling-Timeout",
                text: $("<span>").text(data.message).html(),
                type: data.warning ? "error" : "info",
                hide: !data.warning,
                delay: 15000
            });
        };
    }
    OCTOPRINT_VIEWMODELS.push([LevelingTimeoutViewModel, [], []]);
});

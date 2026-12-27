import QtQuick
import Quickshell
import Quickshell.Io
import qs.Common
import qs.Modules.Plugins
import qs.Services
import "WidgetWords.js" as Words

// Whether freefall hears you, at a glance. There is one of these on every
// monitor, each with its own line to the service. How it looks is in WidgetPill.
PluginComponent {
    id: root

    readonly property alias line: line
    readonly property var talk: line.talk // what the service says about itself; null if it is not there
    readonly property string mic: talk?.microphone?.[0] ?? ""
    property bool called: false // to start, and not there yet

    // Remembered by the shell, because "off" has to be said in it too.
    property string language: Qt.locale().name
    readonly property var words: Words.of(language)

    // What there is to show: the indicator of the service, and two more. "off"
    // it cannot say itself. "open" is the moment after an answer in which it
    // listens without being called.
    readonly property string mood: {
        if (!talk)
            return called ? "starting" : "off";
        if (talk.indicator === "ready" && talk.open)
            return "open";
        if (talk.indicator === "deaf" && mic === "off")
            return "starting"; // the microphone is being opened
        return talk.indicator;
    }
    readonly property bool active: ["listening", "thinking", "working", "heard", "asking"].includes(mood)
    readonly property bool busy: talk?.busy ?? false // a request runs, also while somebody speaks

    readonly property var deaf: words.deaf[mic] ?? words.deaf.none
    readonly property string word: mood === "deaf" ? deaf[0] : words.word[mood] ?? mood
    readonly property string title: words.title[mood] ?? word
    readonly property string about: {
        switch (mood) {
        case "ready":
            return Words.how(words, talk.name, talk.key);
        case "asking":
            return talk.question;
        case "problem":
            return talk.problems.join("\n");
        case "deaf":
            return Words.fill(deaf[1], { detail: talk.microphone[1] });
        }
        return Words.fill(words.about[mood] ?? "", talk ?? {});
    }
    readonly property string doing: Words.fill(words.about.working, talk ?? {})

    onPluginServiceChanged: language = talk?.language ?? pluginService.loadPluginState(pluginId, "language", language)

    onTalkChanged: {
        if (!talk)
            return;
        called = false;
        if (talk.language !== language) {
            language = talk.language;
            pluginService?.savePluginState(pluginId, "language", language);
        }
    }

    // --- clicks

    // Then there is more to say or to do than a click can.
    readonly property bool opens: busy || ["starting", "thinking", "working", "heard", "asking", "problem", "deaf"].includes(mood)
    pillClickAction: opens ? null : () => talk ? mute(mood !== "muted") : start()
    pillMiddleClickAction: () => talk ? type() : start()
    pillRightClickAction: () => settings()

    popoutWidth: 340
    popoutContent: Component {
        WidgetPopout {
            bar: root
        }
    }
    onOpensChanged: {
        justNow.restart();
        if (!opens)
            closePopout(); // what it was opened for is over
    }

    // For bars that open popouts when the pointer only passes. A click does
    // something here, so passing must not count as one.
    function triggerHoverPopout() {
    }

    // Somebody who wants to see what it is doing must not mute it, because it
    // was done just as they clicked.
    onMoodChanged: justNow.restart()

    Timer {
        id: justNow
        interval: 400
    }

    function mute(on) {
        if (!justNow.running)
            line.send({ do: "mute", on });
    }

    function answer(yes) {
        closePopout();
        line.send({ do: "answer", yes });
    }

    function stop() {
        closePopout();
        line.send({ do: "stop" });
    }

    function type() {
        closePopout();
        line.send({ do: "input" });
    }

    function settings() {
        closePopout();
        // bar.py writes down where freefall is: the shell may not have it in its PATH.
        Quickshell.execDetached([pluginService?.availablePlugins?.[pluginId]?.command ?? "freefall", "app"]);
    }

    function start() {
        called = true;
        starter.running = true;
    }

    Process {
        id: starter
        command: ["systemctl", "--user", "start", "freefall-talk"]
        stderr: StdioCollector {
            id: complaint
        }
        onExited: code => {
            if (code !== 0) {
                root.called = false;
                ToastService.showError(root.words.no_start, complaint.text.trim());
            }
        }
    }

    Timer {
        running: root.called
        interval: 20000
        onTriggered: root.called = false
    }

    // --- the rest

    WidgetLine {
        id: line
        wantsLevels: root.mood === "listening" && root.surfaceLive
    }

    horizontalBarPill: Component {
        WidgetPill {
            bar: root
        }
    }
    verticalBarPill: horizontalBarPill
}

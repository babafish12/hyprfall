import QtQuick
import Quickshell
import Quickshell.Io

// The line to the running `hyprfall talk`. `talk` is what it last said about
// itself, and null from the moment the line is gone: nothing old is ever shown.
Item {
    id: root

    property var talk: null
    property bool wantsLevels: false
    signal heard(real level)

    readonly property string folder: (Quickshell.env("XDG_RUNTIME_DIR") || "/tmp") + "/hyprfall"
    property int tries: 0

    function send(message) {
        if (dialer.item?.connected) {
            dialer.item.write(JSON.stringify(message) + "\n");
            dialer.item.flush();
        }
    }

    function dial() {
        again.stop();
        dialer.active = false;
        dialer.active = true;
    }

    // It may only be starting again, so a few quick tries. After that the
    // folder tells when a new socket is there; the slow look is for a
    // file system that does not say so.
    function lost() {
        talk = null;
        if (again.running)
            return;
        again.interval = [150, 500, 1500, 4000][tries] ?? 60000;
        tries++;
        again.restart();
    }

    function read(line) {
        let message;
        try {
            message = JSON.parse(line);
        } catch (e) {
            return;
        }
        if (message.state) {
            tries = 0;
            talk = message.state;
        } else if (message.level !== undefined) {
            heard(message.level);
        }
    }

    onWantsLevelsChanged: send({ do: "levels", on: wantsLevels })
    Component.onCompleted: dial()

    // A Socket cannot dial twice after a failure, so each try gets a new one.
    Loader {
        id: dialer
        active: false
        onLoaded: item.connected = true
        sourceComponent: Socket {
            path: root.folder + "/talk.sock"
            parser: SplitParser {
                onRead: line => root.read(line)
            }
            onConnectionStateChanged: {
                if (connected) {
                    root.send({ do: "watch", brief: true, id: 1 });
                    if (root.wantsLevels)
                        root.send({ do: "levels", on: true });
                } else {
                    root.lost();
                }
            }
            onError: {
                if (!connected)
                    root.lost();
            }
        }
    }

    Timer {
        id: again
        onTriggered: root.dial()
    }

    // Says when something in the folder comes or goes, and when the folder
    // itself is made: before the first start after a login there is none.
    FileView {
        path: root.folder
        watchChanges: true
        preload: false
        printErrors: false
        onFileChanged: {
            if (!dialer.item?.connected) {
                root.tries = 0;
                root.dial();
            }
        }
    }
}

import QtQuick
import Quickshell
import Quickshell.Io

// The line to the running service: one JSON object per line, both ways.
//
// It is dialled when the service puts its socket there, never on a clock: with
// the service off nothing happens here at all. The few tries after that are for
// a socket that does not answer yet.
Item {
    id: root

    property bool wanted: true
    readonly property bool up: line.item?.connected ?? false

    signal opened
    signal received(var message)

    readonly property string _folder: `${Quickshell.env("XDG_RUNTIME_DIR")}/hyprfall`
    property int _tries: 0

    function send(message) {
        if (!up)
            return;
        line.item.write(`${JSON.stringify(message)}\n`);
        line.item.flush();
    }

    // A Socket that could not connect never does again, so every try has its own.
    function _dial() {
        line.active = false;
        line.active = wanted;
    }

    function _again() {
        if (wanted && _tries < 6) {
            again.interval = 50 * Math.pow(2, _tries++);
            again.restart();
        }
    }

    onWantedChanged: {
        _tries = 0;
        _dial();
    }
    Component.onCompleted: _dial()

    Loader {
        id: line

        active: false
        onLoaded: item.connected = true
        sourceComponent: Socket {
            path: `${root._folder}/talk.sock`
            parser: SplitParser {
                onRead: data => {
                    let message = null;
                    try {
                        message = JSON.parse(data);
                    } catch (error) {
                        return;
                    }
                    root.received(message);
                }
            }
            onConnectionStateChanged: {
                if (!connected) {
                    root._again();
                    return;
                }
                root._tries = 0;
                Qt.callLater(() => root.opened());
            }
            onError: if (!connected)
                root._again()
        }
    }

    Timer {
        id: again
        onTriggered: if (!root.up)
            root._dial()
    }

    FileView {
        id: door

        path: `${root._folder}/talk.sock`
        preload: false
        printErrors: false
        watchChanges: root.wanted
        onFileChanged: {
            root._tries = 0;
            if (!root.up)
                root._again();
        }
    }

    // Before the service ran for the first time there is no folder to watch.
    FileView {
        path: root._folder
        preload: false
        printErrors: false
        watchChanges: root.wanted
        onFileChanged: {
            const path = door.path;
            door.path = "";
            door.path = path;
            root._tries = 0;
            if (!root.up)
                root._again();
        }
    }
}

import QtQuick

// Knows whether something may still be seen of the window it sits in.
//
// A frame counts from the moment it is begun. It is gone once an empty one has
// been handed over and the compositor asks for the one after that, which it
// does when it has drawn the empty one. Signals of the render thread arrive
// late, so each is only taken after the one before it.
Item {
    id: root

    required property bool blank // nothing is to be seen from now on
    property bool clean: true

    readonly property var _view: Window.window
    property int _step: 0

    onBlankChanged: {
        _step = 0;
        if (blank && !clean) {
            _step = 1;
            _view?.update();
        }
    }
    // Without a window there is nothing to be seen. A moment later, for the
    // window asks here whether it may close.
    on_ViewChanged: Qt.callLater(_lost)

    function _lost() {
        if (!_view) {
            _step = 0;
            clean = true;
        }
    }

    Connections {
        target: root._view

        function onAfterAnimating() {
            if (!root.blank) {
                root.clean = false;
            } else if (root._step === 1) {
                root._step = 2;
            } else if (root._step === 4) {
                root._step = 0;
                root.clean = true;
            }
        }

        function onAfterSynchronizing() {
            if (root._step === 2)
                root._step = 3;
        }

        function onFrameSwapped() {
            if (root._step === 3) {
                root._step = 4;
                root._view.update();
            }
        }
    }
}

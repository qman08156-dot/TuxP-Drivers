// Popup for the XP-Pen driver: shows the key group or
// wheel mode when it changes. The driver writes $XDG_RUNTIME_DIR/xppen-bt/popup.json.
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
    id: root

    property string title: ""
    property var items: []
    property int current: 0
    property var colours: ({})

    function colour(name, fallback) {
        const c = root.colours[name];
        return c ? "#" + c : fallback;
    }

    FileView {
        path: Quickshell.env("HOME") + "/.local/state/caelestia/scheme.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try {
                root.colours = JSON.parse(text()).colours || {};
            } catch (e) {}
        }
    }

    FileView {
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/xppen-bt/popup.json"
        watchChanges: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            let data;
            try {
                data = JSON.parse(text());
            } catch (e) {
                return;
            }
            if (!data.items || Date.now() / 1000 - data.time > 2)
                return;
            root.title = data.title;
            root.items = data.items;
            root.current = data.index;
            popup.visible = true;
            hideTimer.restart();
        }
    }

    Timer {
        id: hideTimer
        interval: 1400
        onTriggered: popup.visible = false
    }

    PanelWindow {
        id: popup
        visible: false
        color: "transparent"
        anchors.bottom: true
        margins.bottom: 110
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "xppen-bt-osd"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        implicitWidth: card.width
        implicitHeight: card.height
        mask: Region {}

        Rectangle {
            id: card
            width: content.implicitWidth + 36
            height: content.implicitHeight + 28
            radius: 22
            color: Qt.alpha(root.colour("surfaceContainer", "#1f1f1f"), 0.94)
            border.width: 1
            border.color: Qt.alpha(root.colour("outlineVariant", "#444444"), 0.6)

            Column {
                id: content
                anchors.centerIn: parent
                spacing: 10

                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    text: root.title
                    color: root.colour("onSurfaceVariant", "#c4c4c4")
                    font.pixelSize: 13
                    font.letterSpacing: 0.5
                }

                Row {
                    spacing: 8

                    Repeater {
                        model: root.items

                        delegate: Rectangle {
                            id: chip
                            required property string modelData
                            required property int index
                            readonly property bool selected: index === root.current
                            radius: 12
                            width: label.implicitWidth + 26
                            height: label.implicitHeight + 16
                            color: selected ? root.colour("primary", "#d0bcff") : Qt.alpha(root.colour("onSurface", "#e5e5e5"), 0.08)

                            Behavior on color {
                                ColorAnimation { duration: 120 }
                            }

                            Text {
                                id: label
                                anchors.centerIn: parent
                                text: chip.modelData
                                color: chip.selected ? root.colour("onPrimary", "#1c1b22") : root.colour("onSurface", "#e5e5e5")
                                font.pixelSize: 15
                                font.weight: chip.selected ? Font.DemiBold : Font.Normal
                            }
                        }
                    }
                }
            }
        }
    }
}

// The QML spike's renderer (CONTROL_SPEC_TRACKER.md §5, Q1): a column of rows, one per control spec, read from
// `bridge.model` (bridge.py) and themed from `tokens` (ui/theme.py, read at load). Every user change goes back
// through `bridge.write`, which writes the page's store through its binder; nothing here holds state of its own.
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Rectangle {
    id: root
    objectName: "specPanel"
    color: tokens.card
    implicitWidth: column.implicitWidth + 2 * tokens.gap
    implicitHeight: column.implicitHeight + 2 * tokens.gap

    // Enter anywhere in the panel presses its one default action, as a dialog's default button takes Enter.
    Keys.onReturnPressed: bridge.activateDefault()
    Keys.onEnterPressed: bridge.activateDefault()

    property real rowH: Math.max(tokens.bodySize + 2 * tokens.padV + 6, tokens.touch)

    ColumnLayout {
        id: column
        x: tokens.gap; y: tokens.gap
        width: root.width - 2 * tokens.gap
        spacing: tokens.rowGap

        Repeater {
            model: bridge.model
            delegate: RowLayout {
                id: row
                required property var modelData
                objectName: "row_" + modelData.id
                visible: modelData.visible
                spacing: tokens.gap
                Layout.fillWidth: true

                Label {
                    objectName: "caption_" + row.modelData.id
                    visible: ["switch", "checkbox", "action"].indexOf(row.modelData.kind) < 0
                    text: row.modelData.label
                    color: row.modelData.enabled ? tokens.text : tokens.muted
                    font.pixelSize: tokens.bodySize
                    Layout.preferredWidth: 110
                }
                Loader {
                    id: loader
                    objectName: "ctl_" + row.modelData.id
                    property var d: row.modelData
                    Layout.fillWidth: d.kind === "text" || d.kind === "path"
                    sourceComponent: ({switch: sw, checkbox: cb, choice: combo, number: num, text: txt,
                                       path: pth, action: act})[d.kind] || unrendered
                }
            }
        }
    }

    component Tip: ToolTip {
        // The greyed control's reason, and its tooltip, on hover; a tap shows it on a touch screen.
        property string body: ""
        text: body
        visible: body !== "" && parent.hovered === true
        delay: 600
    }

    Component { id: sw
        Switch { objectName: "w_" + d.id; text: d.label; checked: d.value; enabled: d.enabled
                 font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                 onToggled: bridge.write(d.id, checked)
                 Tip { body: d.reason || d.tooltip } } }
    Component { id: cb
        CheckBox { objectName: "w_" + d.id; text: d.label; checked: d.value; enabled: d.enabled
                   font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                   onToggled: bridge.write(d.id, checked)
                   Tip { body: d.reason || d.tooltip } } }
    Component { id: combo
        ComboBox { id: cbx; objectName: "w_" + d.id; model: d.options; currentIndex: d.index; enabled: d.enabled
                   font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                   onActivated: (i) => bridge.write(d.id, i)
                   popup.onOpened: { var p = cbx.popup.contentItem.mapToItem(null, 0, 0)
                                     bridge.reportPopup(d.id, p.x, p.y, cbx.popup.width, cbx.popup.height) }
                   Tip { body: d.reason || d.tooltip } } }
    Component { id: num
        SpinBox { objectName: "w_" + d.id; from: d.minimum; to: d.maximum; value: d.value; editable: true
                  enabled: d.enabled; font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                  implicitWidth: tokens.stepperW + 60
                  onValueModified: bridge.write(d.id, value)
                  Tip { body: d.reason || d.tooltip } } }
    Component { id: txt
        TextField { objectName: "w_" + d.id; text: d.value; placeholderText: d.placeholder; enabled: d.enabled
                    font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                    onEditingFinished: if (text !== d.value) bridge.write(d.id, text)
                    // A TextField emits accepted and lets Return go on to the panel too, which pressed the default
                    // twice; it takes the key itself instead.
                    Keys.onReturnPressed: (event) => { event.accepted = true; bridge.activateDefault() }
                    Keys.onEnterPressed: (event) => { event.accepted = true; bridge.activateDefault() }
                    Tip { body: d.reason || d.tooltip } } }
    Component { id: pth
        RowLayout { spacing: tokens.gap
            TextField { objectName: "w_" + d.id; text: d.value; enabled: d.enabled; Layout.fillWidth: true
                        font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                        onEditingFinished: if (text !== d.value) bridge.write(d.id, text) }
            Button { objectName: "browse_" + d.id; text: "Browse…"; enabled: d.enabled
                     font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                     onClicked: bridge.browse(d.id) } } }
    Component { id: act
        Button { objectName: "w_" + d.id; text: d.label; enabled: d.enabled; highlighted: d.isDefault
                 font.pixelSize: tokens.bodySize; implicitHeight: root.rowH
                 onClicked: bridge.press(d.id)
                 Tip { body: d.reason || d.tooltip } } }
    Component { id: unrendered
        Label { text: d.label + " (not rendered)"; color: tokens.muted } }
}

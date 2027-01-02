import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import QtQuick.Layouts
import QtQuick.Shapes
import QtQuick.Window
import org.freedesktop.gstreamer.Qt6GLVideoItem 1.0

Window {
    id: win
    width: 1200; height: 740
    minimumWidth: 860; minimumHeight: 560
    visible: true
    color: "black"
    title: file.open ? file.name + " — qPlayer" : "qPlayer"
    flags: Qt.Window | Qt.FramelessWindowHint

    readonly property var file: backend.file
    readonly property bool full: visibility === Window.FullScreen
    readonly property color ink: "#fcfcfc"
    readonly property color dim: "#cfccd6"
    readonly property color accent: "#3bb4ca"
    readonly property color soft: "#21ffffff"

    // 0 while playing, 1 while editing; everything that opens for editing follows it
    property real editT: backend.editing && file.open ? 1 : 0
    Behavior on editT { NumberAnimation { duration: 280; easing.type: Easing.OutCubic } }

    // ---- controls fade away while a video plays and the mouse rests
    property bool shown: true
    property point pointer
    readonly property bool menuOpen: audioMenu.opened || subMenu.opened || speedMenu.opened || problem.opened
    readonly property bool canHide: backend.playing && file.isVideo && !backend.editing && !menuOpen
    function wake() { shown = true; idle.restart() }
    function toggleFull() { if (full) showNormal(); else showFullScreen() }
    onCanHideChanged: wake()
    // how much of the picture's height the bar covers
    readonly property real covered: shown && file.isVideo ? Math.max(0, bar.height + 24 - (height - picture.height) / 2) / picture.height : 0
    readonly property size picture: { const k = Math.min(width / (file.width || width), height / (file.height || height)); return Qt.size((file.width || width) * k, (file.height || height) * k) }
    onCoveredChanged: backend.liftSubtitles(covered)
    onActiveFocusItemChanged: wake()
    Timer { id: idle; interval: 2500; onTriggered: if (win.canHide && !barHover.hovered && !topHover.hovered && !back.hovered && !forth.hovered) win.shown = false; else if (win.canHide) restart() }

    // ---- building blocks
    component Icon: Image {
        property string shape
        property bool solid: false
        property string tone: "#fcfcfc"
        property int px: 22
        sourceSize: Qt.size(px, px)
        source: "data:image/svg+xml;utf8," + encodeURIComponent("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' "
            + (solid ? "fill='" + tone + "'>" : "fill='none' stroke='" + tone + "' stroke-width='1.8' stroke-linecap='round' stroke-linejoin='round'>") + shape + "</svg>")
    }

    // Frosted panel: a blurred copy of whatever part of the scene is behind it
    component Glass: Item {
        id: glass
        property color tint: "#bc26242a"
        property real place: 0  // bind to anything that moves the panel without resizing it
        readonly property rect behind: {
            place; x; y; win.width; win.height
            const p = glass.mapToItem(scene, 0, 0)
            return Qt.rect(p.x, p.y, width, height)
        }
        Item { id: shape; anchors.fill: parent; layer.enabled: true; visible: false
            Rectangle { anchors.fill: parent; radius: 18 } }
        ShaderEffectSource { id: crop; anchors.fill: parent; visible: false; sourceItem: scene; live: glass.visible
            sourceRect: glass.behind; textureSize: Qt.size(Math.max(1, glass.width / 4), Math.max(1, glass.height / 4)) }
        MultiEffect { anchors.fill: parent; source: crop; autoPaddingEnabled: false
            blurEnabled: true; blur: 1; blurMax: 32; saturation: 0.2; maskEnabled: true; maskSource: shape }
        Rectangle { anchors.fill: parent; radius: 18; color: glass.tint; border.color: "#33ffffff" }
    }

    component Btn: AbstractButton {
        id: b
        property string shape
        property bool solid: false
        property bool lit: checked
        property bool filled: false
        property string tip
        property int size: 44
        implicitHeight: size
        implicitWidth: Math.max(size, row.implicitWidth + (text ? 24 : 0))
        focusPolicy: Qt.TabFocus  // a click must not steal Space from play / pause
        opacity: enabled ? 1 : 0.4
        Accessible.name: tip || text
        ToolTip.visible: hovered && tip !== ""
        ToolTip.delay: 700
        ToolTip.text: tip
        scale: down ? 0.93 : 1
        Behavior on scale { NumberAnimation { duration: 110; easing.type: Easing.OutQuad } }
        Behavior on opacity { NumberAnimation { duration: 150 } }
        background: Rectangle { radius: b.size * 0.27
            Behavior on color { ColorAnimation { duration: 140 } }
            color: b.lit ? "#38ffffff" : b.hovered ? "#29ffffff" : b.filled ? win.soft : "transparent"
            border.width: b.visualFocus ? 2 : 0; border.color: win.accent }
        contentItem: Item { Row { id: row; anchors.centerIn: parent; spacing: 8
            Icon { id: glyph; visible: b.shape !== ""; shape: b.shape; solid: b.solid; px: b.size / 2; anchors.verticalCenter: parent.verticalCenter
                onShapeChanged: swap.restart()
                ParallelAnimation { id: swap
                    NumberAnimation { target: glyph; property: "scale"; from: 0.6; to: 1; duration: 200; easing.type: Easing.OutBack }
                    NumberAnimation { target: glyph; property: "opacity"; from: 0; to: 1; duration: 140 } } }
            Text { visible: b.text !== ""; text: b.text; color: win.ink; font.pixelSize: b.size < 40 ? 14 : 15; anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight; width: Math.min(implicitWidth, 150) } } }
    }

    // At the window's side: the previous or next video in the folder
    component Turn: Item {
        property alias able: turn.enabled
        property alias hovered: over.hovered
        property alias tip: turn.tip
        property alias shape: turn.shape
        signal clicked()
        width: 52; height: 52; y: (win.height - height) / 2
        opacity: 1 - win.editT
        visible: opacity > 0 && (win.file.previous || win.file.next)
        HoverHandler { id: over }
        MouseArea { anchors.fill: parent }  // a click on a dimmed arrow is not a click on the video
        Glass { anchors.fill: parent }
        Btn { id: turn; anchors.centerIn: parent; onClicked: parent.clicked() }
    }

    component Bar: Slider {
        id: s
        implicitHeight: 44
        focusPolicy: Qt.TabFocus
        background: Rectangle { x: s.leftPadding; y: (s.height - height) / 2; width: s.availableWidth; height: 6; radius: 3; color: "#3dffffff"
            Rectangle { width: s.visualPosition * parent.width; height: 6; radius: 3; color: win.ink } }
        handle: Rectangle { x: s.leftPadding + s.visualPosition * (s.availableWidth - width); y: (s.height - height) / 2
            width: 18; height: 18; radius: 9; color: win.ink; border.width: s.visualFocus ? 3 : 0; border.color: win.accent }
    }

    component Menu_: Popup {
        id: menu
        property Item button
        parent: button
        x: button.width - width; y: -height - 18
        padding: 8
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
        focus: true
        transformOrigin: Popup.Bottom
        enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 160 }
            NumberAnimation { property: "scale"; from: 0.92; to: 1; duration: 200; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 120 }
            NumberAnimation { property: "scale"; to: 0.95; duration: 120 } }
        background: Glass { place: menu.y + menu.x + bar.width + bar.height + (menu.opened ? 1 : 0) + menu.button.x }
    }

    component Choice: ComboBox {
        id: c
        implicitHeight: 38
        Layout.preferredWidth: 180
        focusPolicy: Qt.TabFocus
        background: Rectangle { radius: 11; border.width: c.visualFocus ? 2 : 1; border.color: c.visualFocus || c.popup.visible ? win.accent : c.hovered ? "#59ffffff" : "#2effffff"
            Behavior on border.color { ColorAnimation { duration: 140 } }
            gradient: Gradient { GradientStop { position: 0; color: c.hovered || c.popup.visible ? "#38ffffff" : "#26ffffff" }
                GradientStop { position: 1; color: "#12ffffff" } } }
        contentItem: Text { leftPadding: 13; text: c.displayText; color: win.ink; font.pixelSize: 14; elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter }
        indicator: Icon { x: c.width - width - 11; y: (c.height - height) / 2; px: 16; shape: "<path stroke-width='2.4' d='M6 9.5l6 6 6-6'/>"
            rotation: c.popup.visible ? 180 : 0
            Behavior on rotation { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } } }
        delegate: ItemDelegate {
            id: d
            required property int index
            required property var modelData
            readonly property bool current: c.currentIndex === index
            width: ListView.view ? ListView.view.width : 0; height: 38; highlighted: c.highlightedIndex === index
            contentItem: Text { leftPadding: 2; rightPadding: 22; text: d.modelData; color: d.current || d.highlighted ? win.ink : win.dim; font.pixelSize: 14; font.weight: d.current ? Font.DemiBold : Font.Normal
                elide: Text.ElideRight; verticalAlignment: Text.AlignVCenter }
            background: Item { Icon { visible: d.current; x: parent.width - 26; anchors.verticalCenter: parent.verticalCenter; px: 16; tone: "#5fd0e4"; shape: "<path stroke-width='3' d='M5 12.5l4.5 4.5L19 7.5'/>" } }
        }
        popup: Popup {
            id: list
            x: c.width - width; y: c.height + 6; width: 236; padding: 6; margins: 12; height: Math.min(contentItem.implicitHeight + 12, 320)
            transformOrigin: Popup.Top
            enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 150 }
                NumberAnimation { property: "scale"; from: 0.94; to: 1; duration: 200; easing.type: Easing.OutCubic } }
            exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 110 } }
            contentItem: ListView { clip: true; implicitHeight: contentHeight; model: c.delegateModel; currentIndex: c.highlightedIndex
                boundsBehavior: Flickable.StopAtBounds; highlightMoveDuration: 130; highlightResizeDuration: 0
                highlight: Rectangle { radius: 12; color: "#2effffff" } }
            background: Glass { tint: "#d92b2930"; place: list.x + list.y + list.height + (list.opened ? 1 : 0) }
        }
    }

    component Tick: CheckBox {
        id: t
        implicitHeight: 40
        focusPolicy: Qt.TabFocus
        indicator: Rectangle { x: t.leftPadding; y: (t.height - 20) / 2; width: 20; height: 20; radius: 6
            color: t.checked ? win.accent : t.hovered ? "#24ffffff" : "#00ffffff"
            border.width: 2; border.color: t.visualFocus ? win.ink : t.checked ? win.accent : t.hovered ? "#b3ffffff" : "#80ffffff"
            scale: t.down ? 0.82 : 1
            Behavior on color { ColorAnimation { duration: 160 } }
            Behavior on border.color { ColorAnimation { duration: 160 } }
            Behavior on scale { NumberAnimation { duration: 220; easing.type: Easing.OutBack; easing.overshoot: 3 } }
            // the tick is drawn from left to right
            Item { x: 2; y: 2; height: 16; width: t.checked ? 16 : 0; clip: true
                Behavior on width { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
                Icon { px: 16; shape: "<path stroke-width='3.2' d='M5 12.5l4.5 4.5L19 7.5'/>" } } }
        contentItem: Text { leftPadding: 30; text: t.text; color: win.ink; font.pixelSize: 15; verticalAlignment: Text.AlignVCenter }
    }

    // Playback speed: a ruler that slides under a fixed needle
    component SpeedDial: Item {
        id: dial
        objectName: "speedDial"
        readonly property real low: 0.25
        readonly property real high: 3
        readonly property int gap: 13  // pixels per 0.05x
        property real at: backend.speed  // where the ruler is; follows the mouse exactly
        readonly property real value: Math.round(at * 20) / 20
        function go(v) { at = Math.min(Math.max(Math.round(v * 20) / 20, low), high); backend.setSpeed(at) }
        implicitWidth: 300; implicitHeight: 60
        activeFocusOnTab: true
        Accessible.role: Accessible.Slider
        Accessible.name: "Playback speed " + value
        Keys.onLeftPressed: go(value - 0.05)
        Keys.onRightPressed: go(value + 0.05)
        Behavior on at { enabled: !drag.pressed; NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
        Connections { target: backend; function onTracksChanged() { if (!drag.pressed) dial.at = backend.speed } }
        Rectangle { anchors.fill: parent; radius: 14; color: "#14ffffff"; border.color: dial.activeFocus ? win.accent : "#24ffffff" }
        Item { anchors.fill: parent; anchors.margins: 1; clip: true
            Repeater { model: 56
                Rectangle {
                    required property int index
                    readonly property real mark: 0.25 + index * 0.05
                    readonly property real off: (mark - dial.at) * 20 * dial.gap
                    readonly property bool major: index % 5 === 0  // every 0.25x
                    x: dial.width / 2 + off - 2.5; anchors.verticalCenter: parent.verticalCenter
                    width: 3; height: 22; radius: 1.5; color: win.ink; visible: Math.abs(off) < dial.width / 2
                    opacity: Math.max(0, 1 - Math.abs(off) / (dial.width / 2 - 8)) * (major ? 0.95 : 0.38) } } }
        Item { anchors.centerIn: parent; width: 9; height: 44
            Rectangle { anchors.horizontalCenter: parent.horizontalCenter; width: 3; height: 44; color: win.accent }
            Rectangle { width: 9; height: 4; radius: 2; color: win.accent }
            Rectangle { y: 40; width: 9; height: 4; radius: 2; color: win.accent } }
        // every change makes the player re-seek, so while dragging wait for a short rest
        Timer { id: rest; interval: 120; onTriggered: backend.setSpeed(dial.value) }
        MouseArea {
            id: drag
            property real fromX
            property real fromAt
            anchors.fill: parent; preventStealing: true
            cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
            onPressed: (m) => { fromX = m.x; fromAt = dial.at }
            onPositionChanged: (m) => { dial.at = Math.min(Math.max(fromAt - (m.x - fromX) / dial.gap / 20, dial.low), dial.high); rest.restart() }
            onReleased: (m) => { rest.stop()
                // a click without a drag goes to the mark under the mouse
                dial.go(Math.abs(m.x - fromX) < 4 ? dial.at + (m.x - width / 2) / dial.gap / 20 : dial.at) }
            onWheel: (w) => dial.go(dial.value + (w.angleDelta.y > 0 ? 0.05 : -0.05))
        }
    }

    // Two pieces with a cut between them, like the app icon; while exporting the cut is the progress
    component ExportButton: AbstractButton {
        id: go
        readonly property bool busy: backend.progress >= 0
        property real cut: busy ? Math.max(0, backend.progress) * (width + 16) - 8 : width - 58
        property real gap: busy ? 0 : down ? 0 : hovered ? 9 : 4
        implicitHeight: 48; focusPolicy: Qt.TabFocus
        text: busy ? "Cancel   " + backend.progressText : "Export clip"
        onClicked: if (busy) backend.cancelExport(); else backend.export()
        scale: down ? 0.98 : 1
        Behavior on cut { NumberAnimation { duration: 320; easing.type: Easing.OutCubic } }
        Behavior on gap { NumberAnimation { duration: 200; easing.type: Easing.OutBack } }
        Behavior on scale { NumberAnimation { duration: 110 } }
        background: Item {
            Item { id: round; anchors.fill: parent; layer.enabled: true; visible: false
                Rectangle { anchors.fill: parent; radius: 14 } }
            Item { id: pieces; anchors.fill: parent; layer.enabled: true; layer.samples: 4; visible: false
                Rectangle { anchors.fill: parent; color: "#29ffffff"; opacity: go.busy ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 200 } } }
                Shape { anchors.fill: parent
                    ShapePath { strokeWidth: -1
                        fillGradient: LinearGradient { x2: go.width; y2: go.height
                            GradientStop { position: 0; color: go.hovered ? "#1a8ea3" : "#147a8e" }
                            GradientStop { position: 1; color: go.hovered ? "#22a3ba" : "#1a8a9f" } }
                        PathPolyline { path: [Qt.point(-20, 0), Qt.point(go.cut + 8 - go.gap / 2, 0), Qt.point(go.cut - 8 - go.gap / 2, go.height), Qt.point(-20, go.height), Qt.point(-20, 0)] } } }
                Shape { anchors.fill: parent; opacity: go.busy ? 0 : 1; Behavior on opacity { NumberAnimation { duration: 200 } }
                    ShapePath { strokeWidth: -1; fillColor: go.hovered ? "#ffd97a" : "#f9cb5c"
                        PathPolyline { path: [Qt.point(go.cut + 8 + go.gap / 2, 0), Qt.point(go.width + 20, 0), Qt.point(go.width + 20, go.height), Qt.point(go.cut - 8 + go.gap / 2, go.height), Qt.point(go.cut + 8 + go.gap / 2, 0)] } } } }
            MultiEffect { anchors.fill: parent; source: pieces; autoPaddingEnabled: false; maskEnabled: true; maskSource: round; maskThresholdMin: 0.5; maskSpreadAtMin: 1 }
            Rectangle { anchors.fill: parent; radius: 14; color: "transparent"; border.width: go.visualFocus ? 2 : 0; border.color: win.ink }
            Icon { x: go.width - 38 + go.gap / 3; anchors.verticalCenter: parent.verticalCenter; tone: "#2b2208"; opacity: go.busy ? 0 : 1
                shape: "<circle cx='6' cy='6.5' r='2.5'/><circle cx='6' cy='17.5' r='2.5'/><path d='M8 8l12 10'/><path d='M8 16L20 6'/>"
                rotation: go.hovered && !go.busy ? -14 : 0
                Behavior on opacity { NumberAnimation { duration: 160 } }
                Behavior on rotation { NumberAnimation { duration: 220; easing.type: Easing.OutBack } } }
        }
        contentItem: Item {
            Text { id: goText; x: go.busy ? (parent.width - width) / 2 : 10; anchors.verticalCenter: parent.verticalCenter; text: go.text; color: win.ink; font.pixelSize: 15; font.weight: Font.DemiBold; font.features: { "tnum": 1 }
                elide: Text.ElideRight; width: Math.min(implicitWidth, go.width - 24) }
            Text { visible: !go.busy; anchors.left: goText.right; anchors.leftMargin: 10; anchors.verticalCenter: parent.verticalCenter
                text: backend.clock(backend.tOut - backend.tIn); color: "#d9f4f8"; font.pixelSize: 13; font.features: { "tnum": 1 } } }
    }

    // one export setting; fades in when a mode or format brings it up
    component Setting: RowLayout { opacity: visible ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 220 } } }

    component Label_: Text { color: win.ink; font.pixelSize: 15; Layout.fillWidth: true }

    // Waveform with the playhead; while editing, also the trim range and its handles
    component Timeline: Item {
        id: tl
        objectName: "timeline"
        readonly property real len: win.file.duration || 1
        function px(t) { return t / len * width }
        Rectangle { anchors.fill: parent; radius: 12; color: "#14ffffff" }
        Canvas {
            id: canvas; anchors.fill: parent
            onPaint: {
                const g = getContext("2d"), p = backend.peaks, n = p.length
                g.reset(); g.fillStyle = "#e6e9ec"
                for (let x = 0; n && x < width; x += 4) {
                    const h = Math.max(1, p[Math.min(n - 1, Math.floor(x / width * n))] * (height / 2 - 5))
                    g.fillRect(x, height / 2 - h, 2, h * 2)
                }
            }
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            Connections { target: backend; function onPeaksChanged() { canvas.requestPaint(); if (backend.peaks.length) appear.restart() } }
            NumberAnimation { id: appear; target: canvas; property: "opacity"; from: 0; to: 1; duration: 350 }
        }
        Item { anchors.fill: parent; visible: opacity > 0; opacity: win.editT
            Rectangle { width: tl.px(backend.tIn); height: parent.height; radius: 12; color: "#b01e1c22" }
            Rectangle { x: tl.px(backend.tOut); width: parent.width - x; height: parent.height; radius: 12; color: "#b01e1c22" }
            Rectangle { x: tl.px(backend.tIn); width: tl.px(backend.tOut) - x; height: parent.height; radius: 8; color: "transparent"; border.width: 2; border.color: win.ink }
            Rectangle { x: tl.px(backend.tIn); width: 8; height: parent.height; radius: 4; color: win.ink }
            Rectangle { x: tl.px(backend.tOut) - 8; width: 8; height: parent.height; radius: 4; color: win.ink }
        }
        Rectangle { x: Math.min(tl.px(backend.position), parent.width - 2); width: 2; height: parent.height; color: win.accent }
        MouseArea {
            property string target
            anchors.fill: parent; anchors.margins: -4
            preventStealing: true
            cursorShape: Qt.PointingHandCursor
            function apply(x) {
                const t = Math.min(Math.max((x - 4) / tl.width, 0), 1) * tl.len
                if (target === "in") { backend.setIn(t); backend.seek(backend.tIn) }
                else if (target === "out") { backend.setOut(t); backend.seek(backend.tOut) }
                else backend.seek(t)
            }
            onPressed: (m) => {
                const a = Math.abs(m.x - 4 - tl.px(backend.tIn)), b = Math.abs(m.x - 4 - tl.px(backend.tOut))
                target = !backend.editing || Math.min(a, b) > 14 ? "seek" : a < b ? "in" : "out"
                apply(m.x)
            }
            onPositionChanged: (m) => apply(m.x)
        }
    }

    // ---- the picture, and everything the glass blurs
    Item {
        id: scene
        anchors.fill: parent
        Rectangle { anchors.fill: parent; color: win.file.isVideo ? "black" : "#33303c" }
        GstGLQt6VideoItem { objectName: "video"; anchors.fill: parent; visible: win.file.isVideo }
        Column {
            anchors.centerIn: parent; spacing: 14; visible: !win.file.open
            Image { anchors.horizontalCenter: parent.horizontalCenter; source: "qplayer.svg"; sourceSize: Qt.size(112, 112) }
            Text { anchors.horizontalCenter: parent.horizontalCenter; text: "Drop a video or audio file here"; color: win.ink; font.pixelSize: 20 }
        }
    }

    Item {
        id: root
        anchors.fill: parent
        focus: true
        HoverHandler {
            cursorShape: win.shown ? Qt.ArrowCursor : Qt.BlankCursor
            onPointChanged: if (point.position !== win.pointer) { win.pointer = point.position; win.wake() }
        }
        DropArea { anchors.fill: parent; onDropped: (d) => { if (d.hasUrls) backend.openUrl(d.urls[0]) } }

        Keys.onPressed: (e) => {
            win.wake()
            const ctrl = e.modifiers & Qt.ControlModifier, step = e.modifiers & Qt.ShiftModifier ? 1 / 30 : 1, ed = backend.editing
            if (ctrl) {
                if (e.key === Qt.Key_O) backend.chooseFile()
                else if (ed && (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_E)) backend.export()
                else return
            }
            else if (e.key === Qt.Key_Escape) { if (backend.progress >= 0) backend.cancelExport(); else if (win.full) win.showNormal(); else win.close() }
            else if (e.key === Qt.Key_F) win.toggleFull()
            else if (e.key === Qt.Key_M) backend.toggleMute()
            else if (e.key === Qt.Key_Up) backend.setVolume(backend.volume + 0.05)
            else if (e.key === Qt.Key_Down) backend.setVolume(backend.volume - 0.05)
            else if (e.key === Qt.Key_BracketLeft) backend.stepSpeed(-1)
            else if (e.key === Qt.Key_BracketRight) backend.stepSpeed(1)
            else if (!win.file.open) return
            else if (e.key === Qt.Key_Space) backend.togglePlay()
            else if (e.key === Qt.Key_E) backend.toggleEditing()
            else if (e.key === Qt.Key_A) backend.nextAudio()
            else if (e.key === Qt.Key_S) backend.nextSubtitle()
            // one video per press: opening dozens while the key is held would stall playback
            else if (e.key === Qt.Key_PageUp) { if (!e.isAutoRepeat) backend.step(-1) }
            else if (e.key === Qt.Key_PageDown) { if (!e.isAutoRepeat) backend.step(1) }
            else if (e.key === Qt.Key_Left) backend.seek(backend.position - step)
            else if (e.key === Qt.Key_Right) backend.seek(backend.position + step)
            else if (e.key === Qt.Key_Home) backend.seek(ed ? backend.tIn : 0)
            else if (e.key === Qt.Key_End) backend.seek(ed ? backend.tOut : win.file.duration)
            else if (ed && e.key === Qt.Key_I) backend.setIn(backend.position)
            else if (ed && e.key === Qt.Key_O) backend.setOut(backend.position)
            else if (ed && e.key === Qt.Key_L) backend.loop = !backend.loop
            else return
            e.accepted = true
        }

        // below the controls, so dragging a slider or trim handle never moves the window
        Item {
            anchors.fill: parent
            TapHandler {
                onTapped: (e, button) => { root.forceActiveFocus(); if (win.file.isVideo) backend.togglePlay() }
                onDoubleTapped: if (win.file.isVideo) win.toggleFull()  // its two taps cancel out as play / pause
            }
            DragHandler { target: null; grabPermissions: PointerHandler.ApprovesTakeOverByAnything; onActiveChanged: if (active && !win.full) win.startSystemMove() }
        }

        Timeline { visible: win.file.open && !win.file.isVideo
            x: 40; y: 96; width: win.width - 80 - (exportPanel.width + 16) * win.editT; height: bar.y - 128 }

        Item {
            id: controls
            objectName: "controls"
            anchors.fill: parent
            opacity: win.shown ? 1 : 0
            visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 220 } }

            // ---- top: name, open, window buttons
            Item { id: top; x: 16; y: 16; width: win.width - 32; height: 42
                HoverHandler { id: topHover }
                Glass { width: names.width + 17; height: 42 }
                Row { id: names; x: 12; height: 42; spacing: 9
                    Image { source: "qplayer.svg"; sourceSize: Qt.size(20, 20); anchors.verticalCenter: parent.verticalCenter }
                    Text { text: win.file.open ? win.file.name : "qPlayer"; color: win.ink; font.pixelSize: 14; font.weight: Font.DemiBold; elide: Text.ElideMiddle
                        width: Math.min(implicitWidth, win.width - 420); anchors.verticalCenter: parent.verticalCenter }
                    Btn { size: 32; text: "Open"; tip: "Open a file (Ctrl+O)"; filled: true; anchors.verticalCenter: parent.verticalCenter
                        shape: "<path d='M3 19V6h6l2 2.5h9V11'/><path d='M3 19l3-8h16l-3 8z'/>"; onClicked: backend.chooseFile() } }
                Glass { x: parent.width - width; width: 110; height: 42; place: top.width }
                Row { x: parent.width - 105; y: 5; spacing: 2
                    Btn { size: 32; tip: "Minimize"; shape: "<path d='M6 12h12'/>"; onClicked: win.showMinimized() }
                    Btn { size: 32; tip: win.visibility === Window.Windowed ? "Maximize" : "Restore"
                        shape: win.visibility === Window.Windowed ? "<rect x='6' y='6' width='12' height='12' rx='2.5'/>" : "<rect x='5' y='9' width='10' height='10' rx='2.2'/><path d='M9 5.5h7.5a2 2 0 0 1 2 2V15'/>"
                        onClicked: if (win.visibility === Window.Windowed) win.showMaximized(); else win.showNormal() }
                    Btn { size: 32; tip: "Close"; shape: "<path d='M7 7l10 10'/><path d='M17 7L7 17'/>"; onClicked: win.close() } }
            }

            Turn { id: back; objectName: "back"; x: 16; able: win.file.previous; tip: "Previous video (Page Up)"; shape: "<path d='M15 5l-7 7 7 7'/>"; onClicked: backend.step(-1) }
            Turn { id: forth; objectName: "forth"; x: win.width - width - 16; able: win.file.next; tip: "Next video (Page Down)"; shape: "<path d='M9 5l7 7-7 7'/>"; onClicked: backend.step(1) }

            // ---- export settings
            Item {
                id: exportPanel
                visible: win.editT > 0
                opacity: win.editT
                width: 330; height: Math.min(settings.implicitHeight + go.height + 46, bar.y - 82)
                x: win.width - width - 16 + 36 * (1 - win.editT); y: 70
                Behavior on height { enabled: win.editT === 1; NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }
                MouseArea { anchors.fill: parent }  // clicks on the panel are not clicks on the video
                Glass { anchors.fill: parent; place: exportPanel.x + exportPanel.height }
                Flickable {
                    anchors.fill: parent; anchors.margins: 17; anchors.bottomMargin: go.height + 29; clip: true; contentHeight: settings.implicitHeight
                    boundsBehavior: Flickable.StopAtBounds
                    ColumnLayout {
                        id: settings
                        width: parent.width; spacing: 6
                        Label_ { text: "Export"; font.pixelSize: 17; font.weight: Font.DemiBold }
                        Label_ { text: win.file.detail; color: win.dim; font.pixelSize: 13; wrapMode: Text.Wrap }
                        Setting { Label_ { text: "Mode" }
                            Choice { model: backend.choices.modes; currentIndex: backend.mode; onActivated: (i) => backend.mode = i } }
                        Setting { visible: backend.rows.format; Label_ { text: "Format" }
                            Choice { model: win.file.formats; currentIndex: backend.format; onActivated: (i) => backend.format = i } }
                        Setting { visible: backend.rows.quality; Label_ { text: "Quality" }
                            Choice { model: backend.choices.qualities; currentIndex: backend.quality; onActivated: (i) => backend.quality = i } }
                        Setting { visible: backend.rows.target; Label_ { text: "Target size (MB)" }
                            SpinBox { id: mb; from: 1; to: 4000; editable: true; value: backend.targetMb; onValueModified: backend.targetMb = value
                                implicitHeight: 36; Layout.preferredWidth: 130
                                background: Rectangle { radius: 10; color: "#1fffffff"; border.color: mb.activeFocus ? win.accent : "#29ffffff" }
                                contentItem: TextInput { text: mb.textFromValue(mb.value, mb.locale); color: win.ink; font.pixelSize: 14; selectByMouse: true
                                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter; validator: mb.validator; inputMethodHints: Qt.ImhDigitsOnly
                                    onAccepted: root.forceActiveFocus() }
                                up.indicator: Text { x: mb.width - 28; width: 28; height: mb.height; text: "+"; color: win.ink; font.pixelSize: 18; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                down.indicator: Text { width: 28; height: mb.height; text: "−"; color: win.ink; font.pixelSize: 18; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter } } }
                        Setting { visible: backend.rows.resolution; Label_ { text: "Resolution" }
                            Choice { model: backend.choices.resolutions; currentIndex: backend.resolution; onActivated: (i) => backend.resolution = i } }
                        Tick { visible: backend.rows.removeAudio; text: "Remove audio"; leftPadding: 0; checked: backend.removeAudio
                            onToggled: { backend.removeAudio = checked; checked = Qt.binding(() => backend.removeAudio) } }
                        Label_ { text: backend.estimate; color: win.dim; font.pixelSize: 13; wrapMode: Text.Wrap }
                    }
                }
                ExportButton { id: go; x: 17; y: parent.height - height - 17; width: parent.width - 34 }
            }

            // ---- the floating bar
            Item {
                id: bar
                enabled: win.file.open
                width: Math.min(win.width - 32, 1180); height: col.implicitHeight + 12
                x: (win.width - width) / 2; y: win.height - height - 16
                HoverHandler { id: barHover }
                MouseArea { anchors.fill: parent }
                Glass { anchors.fill: parent; place: bar.x + bar.y }
                ColumnLayout {
                    id: col
                    x: 6; y: 6; width: parent.width - 12; spacing: 0
                    Item {
                        Layout.fillWidth: true; implicitHeight: tools.implicitHeight * win.editT
                        visible: win.editT > 0; opacity: win.editT; clip: true
                        ColumnLayout {
                            id: tools
                            width: parent.width; spacing: 4
                            Timeline { visible: win.file.isVideo; Layout.fillWidth: true; Layout.margins: 6; Layout.bottomMargin: 0; implicitHeight: 64 }
                            RowLayout {
                                Layout.bottomMargin: 4; spacing: 4
                                Label_ { leftPadding: 10; font.features: { "tnum": 1 }
                                    text: backend.clock(backend.tIn) + " to " + backend.clock(backend.tOut) + ", " + backend.clock(backend.tOut - backend.tIn) + " long" }
                                Btn { text: "Set start"; filled: true; tip: "Start the clip at the playhead (I)"; onClicked: backend.setIn(backend.position) }
                                Btn { text: "Set end"; filled: true; tip: "End the clip at the playhead (O)"; onClicked: backend.setOut(backend.position) }
                                Btn { tip: "Reset trim"; shape: "<path d='M8 5L4 9l4 4'/><path d='M4 9h10a5 5 0 0 1 0 10h-4'/>"; onClicked: backend.resetTrim() }
                                Btn { tip: "Loop the clip (L)"; lit: backend.loop; onClicked: backend.loop = !backend.loop
                                    shape: "<path d='M5 11V9a2 2 0 0 1 2-2h12'/><path d='M16 4l3 3-3 3'/><path d='M19 13v2a2 2 0 0 1-2 2H5'/><path d='M8 20l-3-3 3-3'/>" }
                            }
                        }
                    }
                    RowLayout {
                        spacing: 4
                        Btn { tip: backend.playing ? "Pause (Space)" : "Play (Space)"; solid: true; onClicked: backend.togglePlay()
                            shape: backend.playing ? "<path d='M6 4.5h4v15H6z'/><path d='M14 4.5h4v15h-4z'/>" : "<path d='M7 4.5v15l12-7.5z'/>" }
                        Text { text: backend.clock(backend.position); color: win.ink; font.pixelSize: 15; font.features: { "tnum": 1 }; leftPadding: 4 }
                        Bar { id: seek; Accessible.name: "Position"; Layout.fillWidth: true; Layout.minimumWidth: 80; to: win.file.duration || 1; onMoved: backend.seek(value)
                            Binding on value { value: backend.position; when: !seek.pressed; restoreMode: Binding.RestoreNone } }
                        Text { text: backend.clock(win.file.duration); color: win.dim; font.pixelSize: 15; font.features: { "tnum": 1 }; rightPadding: 4 }
                        Btn { id: audioBtn; visible: win.file.audio.length > 1; enabled: backend.tracksReady; tip: "Audio tracks (A: next track)"; lit: audioMenu.opened
                            text: backend.audioOn.length === 1 ? win.file.audio[backend.audioOn[0]] : backend.audioOn.length + " tracks"
                            shape: "<path d='M9 18V5l11-2v13'/><circle cx='6' cy='18' r='3'/><circle cx='17' cy='16' r='3'/>"
                            onClicked: audioMenu.opened ? audioMenu.close() : audioMenu.open() }
                        Btn { id: subBtn; visible: win.file.isVideo && win.file.subtitles.length > 0; enabled: backend.tracksReady; tip: "Subtitles (S)"; lit: subMenu.opened || backend.subtitle >= 0
                            shape: "<rect x='3' y='5' width='18' height='14' rx='2'/><path d='M7 11h4'/><path d='M14 11h3'/><path d='M7 15h7'/>"
                            onClicked: subMenu.opened ? subMenu.close() : subMenu.open() }
                        Btn { id: speedBtn; text: backend.speed + "×"; tip: "Playback speed ([ and ])"; lit: speedMenu.opened; Layout.minimumWidth: 56
                            onClicked: speedMenu.opened ? speedMenu.close() : speedMenu.open() }
                        Btn { visible: win.file.hasAudio; tip: "Mute (M)"; onClicked: backend.toggleMute()
                            shape: "<path d='M4 9.5v5h3.5L12 18.5v-13L7.5 9.5z'/>" + (backend.muted ? "<path d='M16 9.5l5 5'/><path d='M21 9.5l-5 5'/>" : "<path d='M15.5 9a4.5 4.5 0 0 1 0 6'/><path d='M18 6.5a8 8 0 0 1 0 11'/>") }
                        Bar { id: vol; visible: win.file.hasAudio; Accessible.name: "Volume"; Layout.preferredWidth: 96; onMoved: backend.setVolume(value); opacity: backend.muted ? 0.5 : 1
                            Binding on value { value: backend.volume; when: !vol.pressed; restoreMode: Binding.RestoreNone } }
                        Rectangle { width: 1; height: 24; color: "#33ffffff"; Layout.margins: 6 }
                        Btn { text: "Edit"; tip: "Trim, compress or convert (E)"; lit: backend.editing; onClicked: backend.toggleEditing()
                            shape: "<circle cx='6' cy='6.5' r='2.5'/><circle cx='6' cy='17.5' r='2.5'/><path d='M8 8l12 10'/><path d='M8 16L20 6'/>" }
                        Btn { visible: win.file.isVideo; tip: win.full ? "Leave fullscreen (F)" : "Fullscreen (F)"; onClicked: win.toggleFull()
                            shape: win.full ? "<path d='M9 4v5H4'/><path d='M15 4v5h5'/><path d='M9 20v-5H4'/><path d='M15 20v-5h5'/>" : "<path d='M4 9V4h5'/><path d='M20 9V4h-5'/><path d='M4 15v5h5'/><path d='M20 15v5h-5'/>" }
                    }
                }
            }
        }

        // ---- messages
        Item {
            id: toast
            property string path
            visible: opacity > 0; opacity: 0
            width: toastRow.width + 28; height: 52
            x: (win.width - width) / 2; y: bar.y - height - 16 + 14 * (1 - opacity)
            Behavior on opacity { NumberAnimation { duration: 180 } }
            Glass { anchors.fill: parent; place: toast.x + toast.y }
            Row { id: toastRow; x: 18; height: 52; spacing: 12
                Text { id: toastText; color: win.ink; font.pixelSize: 15; elide: Text.ElideMiddle; width: Math.min(implicitWidth, win.width - 220); anchors.verticalCenter: parent.verticalCenter }
                Btn { visible: toast.path !== ""; text: "Show"; filled: true; anchors.verticalCenter: parent.verticalCenter; onClicked: backend.showInFolder(toast.path) } }
            Timer { id: toastTimer; interval: 8000; onTriggered: toast.opacity = 0 }
        }
        Connections {
            target: backend
            function onToast(text, path) { toastText.text = text; toast.path = path; toast.opacity = 1; toastTimer.restart() }
            function onProblem(heading, details) { problem.heading = heading; problem.details = details; problem.open() }
        }

        // ---- frameless window: resize from the edges
        Repeater {
            model: win.visibility === Window.Windowed ? [Qt.LeftEdge, Qt.RightEdge, Qt.TopEdge, Qt.BottomEdge, Qt.TopEdge | Qt.LeftEdge, Qt.TopEdge | Qt.RightEdge, Qt.BottomEdge | Qt.LeftEdge, Qt.BottomEdge | Qt.RightEdge] : []
            MouseArea {
                required property int modelData
                readonly property bool l: modelData & Qt.LeftEdge
                readonly property bool r: modelData & Qt.RightEdge
                readonly property bool t: modelData & Qt.TopEdge
                readonly property bool b: modelData & Qt.BottomEdge
                readonly property int grip: (l || r) && (t || b) ? 14 : 6
                x: r ? win.width - grip : 0; y: b ? win.height - grip : 0
                width: l || r ? grip : win.width; height: t || b ? grip : win.height
                cursorShape: (l || r) && (t || b) ? (l === t ? Qt.SizeFDiagCursor : Qt.SizeBDiagCursor) : l || r ? Qt.SizeHorCursor : Qt.SizeVerCursor
                onPressed: win.startSystemResize(modelData)
            }
        }
    }

    // ---- menus
    Menu_ { id: audioMenu; objectName: "audioMenu"; button: audioBtn
        Column {
            Text { text: "Tick several to mix them"; color: win.dim; font.pixelSize: 13; padding: 6 }
            Repeater { model: win.file.audio
                Tick { required property int index; required property string modelData
                    text: modelData; checked: backend.audioOn.includes(index)
                    onToggled: { backend.toggleAudio(index); checked = Qt.binding(() => backend.audioOn.includes(index)) } } } } }
    Menu_ { id: subMenu; button: subBtn
        Column {
            Repeater { model: ["Subtitles off"].concat(win.file.subtitles)
                Btn { required property int index; required property string modelData
                    width: 190; text: modelData; lit: backend.subtitle === index - 1; onClicked: { backend.setSubtitle(index - 1); subMenu.close() } } } } }
    Menu_ { id: speedMenu; objectName: "speedMenu"; button: speedBtn
        onOpened: dial.forceActiveFocus()
        Row { spacing: 8
            SpeedDial { id: dial }
            Btn { width: 78; height: 60; filled: true; text: dial.value + "×"; tip: "Back to normal speed"; onClicked: dial.go(1) } } }

    Popup {
        id: problem
        enter: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 160 }
            NumberAnimation { property: "scale"; from: 0.95; to: 1; duration: 200; easing.type: Easing.OutCubic } }
        exit: Transition { NumberAnimation { property: "opacity"; to: 0; duration: 120 } }
        objectName: "problem"
        property string heading
        property string details
        parent: Overlay.overlay; anchors.centerIn: parent; modal: true; focus: true; padding: 22
        width: Math.min(win.width - 80, 520)
        background: Rectangle { radius: 18; color: "#f22b2930"; border.color: "#33ffffff" }
        contentItem: ColumnLayout { spacing: 14
            Label_ { text: problem.heading; font.pixelSize: 18; font.weight: Font.DemiBold }
            Label_ { text: problem.details; textFormat: Text.PlainText; color: win.dim; font.pixelSize: 14; wrapMode: Text.Wrap; maximumLineCount: 16; elide: Text.ElideRight }
            Btn { text: "OK"; filled: true; Layout.alignment: Qt.AlignRight; Layout.minimumWidth: 88; onClicked: problem.close() } }
    }
}

#!/usr/bin/env python3
"""
Cohesive Midnight Obsidian Glass UI redesign for Wild OS Mobile (begonia):
  - wild-ui: Theme, ListGroup, ListRow (vibrant squircle icon badges + chevrons),
             SearchField, Switch (modern pill), Sheet, AppIcon (fallback tile)
  - wild-shell: Theme, Card (translucent glass + hairline rim + top sheen),
                Clock (Russian weekday/date), Home (Hero clock/date header,
                floating frosted glass dock, refined spacing), MediaCard,
                EditPill, AllApps (frosted drawer + count pill + search clear),
                ToolsGroup, AddWidgetSheet (color-coded icon badges + modern pills),
                ControlTile, Pulldown, LongPressMenu, Wallpaper
  - wild-settings: HomePage (section labels + color-coded gradient icon badges),
                   TreeRow (elevated glass slabs + chevrons), TreeStore (RU status labels)
"""
import os
import sys


def replace_exact(path, old, new, label, required=True):
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    if old not in src:
        msg = f"pattern not found for {label} in {path}"
        if required:
            print(f"ERROR: {msg}", file=sys.stderr)
            sys.exit(1)
        print(f"WARN: {msg}")
        return False
    src = src.replace(old, new, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"OK: {label}")
    return True


def write_qml(path, content, label):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content.lstrip("\n"))
    print(f"OK: wrote {label} -> {path}")


# =============================================================================
# 1. WILD-UI REDESIGN (Shared App Framework & Settings Components)
# =============================================================================
def patch_wild_ui(ui_dir):
    # 1a. Theme.qml: richer midnight obsidian palette (less muddy accent tint),
    # crisp luminous hairlines, softer modern corner radii.
    theme_qml = os.path.join(ui_dir, "Theme.qml")
    replace_exact(
        theme_qml,
        """    readonly property color surface0: tinted(dark ? "#0f1115" : "#f3f4f7", 0.07)
    readonly property color surface1: dark ? tinted("#16181d", 0.07) : "#ffffff"
    readonly property color surface2: tinted(dark ? "#1c1f25" : "#eaecf0", 0.07)
    readonly property color surface3: tinted(dark ? "#24272d" : "#dfe2e7", 0.07)
    readonly property color line: tinted(dark ? "#2d3038" : "#d5d8de", 0.12)""",
        """    readonly property color surface0: tinted(dark ? "#090b10" : "#f3f5fa", 0.03)
    readonly property color surface1: dark ? tinted("#121621", 0.035) : "#ffffff"
    readonly property color surface2: dark ? tinted("#181d2b", 0.04) : "#ebeef5"
    readonly property color surface3: dark ? tinted("#21283a", 0.04) : "#dfe4ef"
    readonly property color line: dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(15 / 255, 17 / 255, 25 / 255, 0.09)""",
        "wild-ui Theme.qml midnight obsidian surfaces",
    )
    replace_exact(
        theme_qml,
        '    readonly property color card: dark ? "#1a1d23" : "#ffffff"',
        '    readonly property color card: dark ? "#141824" : "#ffffff"\n'
        '    readonly property color cardBorder: dark ? Qt.rgba(1, 1, 1, 0.075) : Qt.rgba(15 / 255, 17 / 255, 25 / 255, 0.07)',
        "wild-ui Theme.qml card + cardBorder",
    )
    replace_exact(
        theme_qml,
        '    readonly property color switchTrack: dark ? "#2d3038" : "#bfc4cc"\n'
        '    readonly property color sliderTrack: dark ? "#2a2e36" : "#dcdfe5"',
        '    readonly property color switchTrack: dark ? "#272e40" : "#c4cbd8"\n'
        '    readonly property color sliderTrack: dark ? "#252c3d" : "#dce1ec"',
        "wild-ui Theme.qml switch/slider tracks",
    )

    # 1b. ListGroup.qml: elevated rounded-20 outer / 6 inner cards with luminous 1px hairline border
    write_qml(
        os.path.join(ui_dir, "ListGroup.qml"),
        """
import QtQuick

// Elevated grouped list cards with soft outer corners (20pt), clean inner corners (6pt),
// and subtle 1px luminous hairline borders.
Item {
    id: group
    default property alias rows: column.data
    property real padding: 16
    property real verticalPadding: 0
    property var slabs: []

    implicitHeight: column.height + Theme.u(verticalPadding) * 2
    height: implicitHeight

    Repeater {
        model: group.slabs
        Rectangle {
            required property var modelData
            x: 0
            y: modelData.y
            width: group.width
            height: modelData.h
            color: Theme.card
            border.width: 1
            border.color: Theme.cardBorder
            topLeftRadius: Theme.u(modelData.first ? 20 : 6)
            topRightRadius: Theme.u(modelData.first ? 20 : 6)
            bottomLeftRadius: Theme.u(modelData.last ? 20 : 6)
            bottomRightRadius: Theme.u(modelData.last ? 20 : 6)
        }
    }

    Column {
        id: column
        x: Theme.u(group.padding)
        y: Theme.u(group.verticalPadding)
        width: group.width - 2 * x
        spacing: Theme.u(4)
        onPositioningComplete: {
            const shown = []
            for (let i = 0; i < children.length; ++i) {
                const c = children[i]
                if (!c.visible || c.height <= 0) {
                    continue
                }
                if (c.showDivider !== undefined) {
                    c.showDivider = false
                }
                shown.push(c)
            }
            const pad = Theme.u(group.verticalPadding)
            group.slabs = shown.map((c, i) => ({
                first: i === 0,
                last: i === shown.length - 1,
                y: y + c.y - (i === 0 ? pad : 0),
                h: c.height + (i === 0 ? pad : 0) + (i === shown.length - 1 ? pad : 0)
            }))
        }
    }
}
""",
        "wild-ui ListGroup.qml",
    )

    # 1c. ListRow.qml: add optional vibrant squircle icon badge (`badgeColor`) + sleek right chevron
    list_row = os.path.join(ui_dir, "ListRow.qml")
    replace_exact(
        list_row,
        '    property color iconColor: Theme.textPrimary\n'
        '    property bool chevron: true',
        '    property color iconColor: Theme.textPrimary\n'
        '    property color badgeColor: "transparent"\n'
        '    readonly property bool hasBadge: badgeColor.a > 0.01\n'
        '    property bool chevron: true',
        "wild-ui ListRow.qml badgeColor property",
    )
    replace_exact(
        list_row,
        """    Pressable {
        anchors.fill: parent
        anchors.leftMargin: -Theme.u(18)
        anchors.rightMargin: -Theme.u(18)
        radius: Theme.u(4)
        enabled: row.interactive
        cursorShape: row.interactive ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: row.clicked()
    }

    Item {
        id: lead
        anchors.verticalCenter: parent.verticalCenter
        width: row.iconStyle === "none" ? 0 : row.iconStyle === "image" ? Theme.u(Math.max(24, row.imageSize)) : Theme.u(24)
        height: width
        visible: row.iconStyle !== "none"

        Icon {
            anchors.centerIn: parent
            visible: row.iconStyle === "circle" || row.iconStyle === "plain"
            name: row.icon
            path: row.iconPath.length > 0 ? row.iconPath : (row.icon.length > 0 && Icons[row.icon] !== undefined ? Icons[row.icon] : "")
            size: 22
            strokeWidth: 1.8
            color: row.iconColor
        }
        Image {
            anchors.centerIn: parent
            width: Theme.u(row.imageSize)
            height: width
            visible: row.iconStyle === "image"
            source: row.iconStyle === "image" ? row.iconSource : ""
            sourceSize.width: width * 2
            sourceSize.height: height * 2
            smooth: true
            asynchronous: true
            // Line icons (24 points or less) are drawn white for the dark
            // theme; on a light page they would vanish, so they take the
            // ink colour. Bigger images are pictures and keep their colours.
            layer.enabled: !Theme.dark && row.imageSize <= 24
            layer.effect: MultiEffect { brightness: -1 }
        }
    }""",
        """    Pressable {
        anchors.fill: parent
        anchors.leftMargin: -Theme.u(16)
        anchors.rightMargin: -Theme.u(16)
        radius: Theme.u(8)
        enabled: row.interactive
        cursorShape: row.interactive ? Qt.PointingHandCursor : Qt.ArrowCursor
        onClicked: row.clicked()
    }

    Item {
        id: lead
        anchors.verticalCenter: parent.verticalCenter
        width: row.iconStyle === "none" ? 0
             : row.hasBadge ? Theme.u(38)
             : row.iconStyle === "image" ? Theme.u(Math.max(24, row.imageSize)) : Theme.u(24)
        height: width
        visible: row.iconStyle !== "none"

        Rectangle {
            anchors.fill: parent
            visible: row.hasBadge
            radius: Theme.u(12)
            border.width: 1
            border.color: Qt.rgba(1, 1, 1, 0.22)
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.lighter(row.badgeColor, 1.18) }
                GradientStop { position: 1.0; color: Qt.darker(row.badgeColor, 1.16) }
            }
        }

        Icon {
            anchors.centerIn: parent
            visible: row.iconStyle === "circle" || row.iconStyle === "plain"
            name: row.icon
            path: row.iconPath.length > 0 ? row.iconPath : (row.icon.length > 0 && Icons[row.icon] !== undefined ? Icons[row.icon] : "")
            size: row.hasBadge ? 20 : 22
            strokeWidth: 1.9
            color: row.hasBadge ? "#ffffff" : row.iconColor
        }
        Image {
            anchors.centerIn: parent
            width: Theme.u(row.hasBadge ? 20 : row.imageSize)
            height: width
            visible: row.iconStyle === "image"
            source: row.iconStyle === "image" ? row.iconSource : ""
            sourceSize.width: width * 2
            sourceSize.height: height * 2
            smooth: true
            asynchronous: true
            layer.enabled: !Theme.dark && row.imageSize <= 24 && !row.hasBadge
            layer.effect: MultiEffect { brightness: -1 }
        }
    }""",
        "wild-ui ListRow.qml squircle icon badge",
    )
    replace_exact(
        list_row,
        """    Icon {
        id: chev
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        visible: false
        width: 0
        name: "chevron"
        size: row.chevronSize
        opacity: row.chevronOpacity
    }""",
        """    Icon {
        id: chev
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        visible: row.chevron && row.interactive && trailingRow.children.length === 0
        width: visible ? Theme.u(16) : 0
        name: "chevron"
        size: 16
        strokeWidth: 2.0
        color: Theme.textSecondary
        opacity: 0.45
    }""",
        "wild-ui ListRow.qml subtle right chevron",
    )

    # 1d. SearchField.qml: sleek frosted rounded-18 search bar with focus accent glow
    write_qml(
        os.path.join(ui_dir, "SearchField.qml"),
        """
import QtQuick

Rectangle {
    id: field
    property alias text: input.text
    property string placeholder
    property alias input: input
    signal accepted()

    implicitHeight: Theme.u(50)
    height: implicitHeight
    radius: Theme.u(18)
    color: Theme.card
    border.width: 1
    border.color: input.activeFocus ? Theme.accent : Theme.cardBorder
    Behavior on border.color { ColorAnimation { duration: Theme.ms(180) } }

    Icon {
        id: glass
        x: Theme.u(18)
        anchors.verticalCenter: parent.verticalCenter
        name: "search"
        size: 20
        strokeWidth: 2.0
        color: input.activeFocus ? Theme.accent : Theme.textSecondary
        Behavior on color { ColorAnimation { duration: Theme.ms(180) } }
    }

    TextInput {
        id: input
        anchors.left: glass.right
        anchors.leftMargin: Theme.u(12)
        anchors.right: clear.left
        anchors.rightMargin: Theme.u(8)
        anchors.verticalCenter: parent.verticalCenter
        color: Theme.textPrimary
        font.family: Theme.fontUi
        font.pixelSize: Theme.fs(16)
        font.weight: Theme.weight(400)
        selectionColor: Theme.selection
        clip: true
        inputMethodHints: Qt.ImhNoPredictiveText
        onAccepted: {
            field.accepted()
            input.focus = false
            Qt.inputMethod.hide()
        }
        TextSelection { input: input }
        Accessible.role: Accessible.EditableText
        Accessible.name: field.placeholder

        Label {
            anchors.verticalCenter: parent.verticalCenter
            visible: input.text.length === 0
            text: field.placeholder
            size: 16
            color: Theme.textSecondary
        }
    }

    Item {
        id: clear
        anchors.right: parent.right
        anchors.rightMargin: Theme.u(6)
        anchors.verticalCenter: parent.verticalCenter
        width: input.text.length > 0 ? Theme.u(40) : 0
        height: Theme.u(40)
        visible: width > 0
        Rectangle {
            anchors.centerIn: parent
            width: Theme.u(24)
            height: width
            radius: width / 2
            color: Theme.controlFill
            Icon {
                anchors.centerIn: parent
                name: "close"
                size: 14
                opacity: 0.85
            }
        }
        MouseArea {
            anchors.fill: parent
            onClicked: input.text = ""
        }
    }

    MouseArea {
        z: -1
        anchors.fill: parent
        anchors.rightMargin: clear.width
        onClicked: input.forceActiveFocus()
        cursorShape: Qt.IBeamCursor
    }
}
""",
        "wild-ui SearchField.qml",
    )

    # 1e. Switch.qml: sleek pill switch with circular smooth knob
    write_qml(
        os.path.join(ui_dir, "Switch.qml"),
        """
import QtQuick

Item {
    id: sw
    property bool checked: false
    property bool busy: false
    signal toggled(bool checked)

    implicitWidth: Theme.u(52)
    implicitHeight: Theme.u(30)
    opacity: enabled ? 1 : 0.4
    Accessible.role: Accessible.CheckBox
    Accessible.checkable: true
    Accessible.checked: checked

    Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: Theme.switchTrack
        border.width: 1
        border.color: Theme.dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(0, 0, 0, 0.08)
    }
    AccentFill {
        anchors.fill: parent
        radius: height / 2
        opacity: sw.checked ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.ms(260) } }
    }
    Rectangle {
        width: Theme.u(22)
        height: width
        radius: width / 2
        y: Theme.u(4)
        x: sw.checked ? Theme.u(26) : Theme.u(4)
        color: sw.checked ? Theme.accentInk : "#ffffff"
        opacity: sw.busy ? 0.6 : 1
        Behavior on color { ColorAnimation { duration: Theme.ms(260) } }
        Behavior on x { enabled: !Theme.reducedMotion; SpringAnimation { spring: Theme.qtSoft.spring; damping: Theme.qtSoft.damping; epsilon: 0.25 } }
    }
    MouseArea {
        anchors.fill: parent
        anchors.margins: -Theme.u(6)
        cursorShape: Qt.PointingHandCursor
        onClicked: if (!sw.busy) sw.toggled(!sw.checked)
    }
}
""",
        "wild-ui Switch.qml",
    )

    # 1f. AppIcon.qml: graceful styled fallback tile if an app's icon fails to load
    app_icon = os.path.join(ui_dir, "AppIcon.qml")
    replace_exact(
        app_icon,
        """        Image {
            anchors.centerIn: parent
            width: parent.width * 0.62
            height: width
            visible: !icon.known && !icon.tiled
            source: visible ? icon.source : ""
            sourceSize: Qt.size(width * 2, height * 2)
            smooth: true
            mipmap: true
        }""",
        """        Image {
            id: fallbackImg
            anchors.centerIn: parent
            width: parent.width * 0.62
            height: width
            visible: !icon.known && !icon.tiled
            source: visible ? icon.source : ""
            sourceSize: Qt.size(width * 2, height * 2)
            smooth: true
            mipmap: true
        }
        Rectangle {
            anchors.fill: parent
            visible: !icon.known && !icon.tiled
                     && (icon.source.toString() === ""
                         || fallbackImg.status === Image.Error
                         || fallbackImg.status === Image.Null
                         || (fallbackImg.status === Image.Ready && fallbackImg.implicitWidth === 0))
            radius: icon.shape === "circle" ? width / 2 : width * 0.28
            border.width: 1
            border.color: Qt.rgba(1, 1, 1, 0.16)
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#2a334a" }
                GradientStop { position: 1.0; color: "#191f2e" }
            }
            Icon {
                anchors.centerIn: parent
                name: "apps"
                size: Math.max(16, Math.round(icon.size / Math.max(0.5, Theme.scale) * 0.44))
                color: Qt.rgba(1, 1, 1, 0.85)
            }
        }""",
        "wild-ui AppIcon.qml graceful fallback squircle tile",
    )


# =============================================================================
# 2. WILD-SHELL REDESIGN (Home, Clock, Media, App Drawer, Widgets, Quick Controls)
# =============================================================================
def patch_wild_shell(shell_qml_dir):
    # 2a. Theme.qml: Midnight Obsidian Glass palette + glass tokens
    theme_qml = os.path.join(shell_qml_dir, "Theme.qml")
    replace_exact(
        theme_qml,
        """    // The boards' dark tones, for the wallpaper side of the shell.
    readonly property color wallSurface0: tinted("#0f1115", 0.07)
    readonly property color wallSurface1: tinted("#16181d", 0.07)
    readonly property color wallSurface2: tinted("#1c1f25", 0.07)
    readonly property color wallSurface3: tinted("#24272d", 0.07)
    readonly property color wallLine: tinted("#2d3038", 0.12)
    readonly property color wallCard: "#1a1d23" """,
        """    // Midnight Obsidian glass palette with gentle accent harmony.
    readonly property color wallSurface0: tinted("#090b10", 0.03)
    readonly property color wallSurface1: tinted("#121621", 0.035)
    readonly property color wallSurface2: tinted("#181d2b", 0.04)
    readonly property color wallSurface3: tinted("#21283a", 0.04)
    readonly property color wallLine: Qt.rgba(1, 1, 1, 0.10)
    readonly property color wallCard: Qt.rgba(15 / 255, 18 / 255, 28 / 255, 0.74) """,
        "wild-shell Theme.qml obsidian glass surfaces",
        required=False,
    )
    # Exact match without trailing space
    with open(theme_qml, "r", encoding="utf-8") as f:
        tsrc = f.read()
    if 'readonly property color wallCard: "#1a1d23"' in tsrc:
        replace_exact(
            theme_qml,
            """    // The boards' dark tones, for the wallpaper side of the shell.
    readonly property color wallSurface0: tinted("#0f1115", 0.07)
    readonly property color wallSurface1: tinted("#16181d", 0.07)
    readonly property color wallSurface2: tinted("#1c1f25", 0.07)
    readonly property color wallSurface3: tinted("#24272d", 0.07)
    readonly property color wallLine: tinted("#2d3038", 0.12)
    readonly property color wallCard: "#1a1d23\"""",
            """    // Midnight Obsidian glass palette with gentle accent harmony.
    readonly property color wallSurface0: tinted("#090b10", 0.03)
    readonly property color wallSurface1: tinted("#121621", 0.035)
    readonly property color wallSurface2: tinted("#181d2b", 0.04)
    readonly property color wallSurface3: tinted("#21283a", 0.04)
    readonly property color wallLine: Qt.rgba(1, 1, 1, 0.10)
    readonly property color wallCard: Qt.rgba(15 / 255, 18 / 255, 28 / 255, 0.74)""",
            "wild-shell Theme.qml obsidian glass surfaces",
        )
    replace_exact(
        theme_qml,
        '    // Cards: one flat tone, no border, no shadow.\n'
        '    readonly property color card: dark ? wallCard : "#ffffff"',
        '    // Glassmorphic translucent cards with subtle luminous hairline rim.\n'
        '    readonly property color card: dark ? wallCard : Qt.rgba(1, 1, 1, 0.86)\n'
        '    readonly property color glassBorder: dark ? Qt.rgba(1, 1, 1, 0.13) : Qt.rgba(15 / 255, 17 / 255, 25 / 255, 0.09)\n'
        '    readonly property color dockBg: dark ? Qt.rgba(14 / 255, 17 / 255, 26 / 255, 0.68) : Qt.rgba(1, 1, 1, 0.76)\n'
        '    readonly property color dockBorder: dark ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(15 / 255, 17 / 255, 25 / 255, 0.10)',
        "wild-shell Theme.qml card/glassBorder/dock tokens",
    )
    replace_exact(
        theme_qml,
        '    readonly property color panelTile: dark ? Qt.rgba(28 / 255, 31 / 255, 37 / 255, 0.8) : Qt.rgba(1, 1, 1, 0.82)',
        '    readonly property color panelTile: dark ? Qt.rgba(18 / 255, 22 / 255, 34 / 255, 0.78) : Qt.rgba(1, 1, 1, 0.86)',
        "wild-shell Theme.qml panelTile",
    )
    replace_exact(
        theme_qml,
        '    readonly property color sheet: dark ? "#121316" : "#ffffff"\n'
        '    readonly property color sheetEdge: dark ? "#25272a" : line\n'
        '    readonly property color sheetRow: dark ? "#1b1c20" : surface2',
        '    readonly property color sheet: dark ? "#0f121b" : "#ffffff"\n'
        '    readonly property color sheetEdge: dark ? Qt.rgba(1, 1, 1, 0.13) : line\n'
        '    readonly property color sheetRow: dark ? "#171c29" : surface2',
        "wild-shell Theme.qml sheet tokens",
    )
    replace_exact(
        theme_qml,
        '    readonly property real radiusControl: u(14)\n'
        '    readonly property real radiusTile: u(16)\n'
        '    readonly property real radiusCard: u(22)',
        '    readonly property real radiusControl: u(16)\n'
        '    readonly property real radiusTile: u(18)\n'
        '    readonly property real radiusCard: u(24)',
        "wild-shell Theme.qml smoother radii",
    )

    # 2b. Card.qml: Frosted glass surface with subtle 1px hairline border + top sheen
    write_qml(
        os.path.join(shell_qml_dir, "Card.qml"),
        """
import QtQuick
import WildShell

// Glassmorphic card surface with subtle luminous border and soft top sheen.
Rectangle {
    color: Theme.card
    radius: Theme.radiusCard
    border.width: 1
    border.color: Theme.glassBorder

    Rectangle {
        anchors.fill: parent
        anchors.margins: 1
        radius: Math.max(0, parent.radius - 1)
        z: -1
        gradient: Gradient {
            GradientStop { position: 0.0; color: Theme.dark ? Qt.rgba(1, 1, 1, 0.065) : Qt.rgba(1, 1, 1, 0.45) }
            GradientStop { position: 0.45; color: "transparent" }
        }
    }
}
""",
        "wild-shell Card.qml",
    )

    # 2c. Clock.qml: Clean Russian weekdays and months + weekday/dayMonth helpers
    write_qml(
        os.path.join(shell_qml_dir, "Clock.qml"),
        """
pragma Singleton
import QtQuick
import WildShell.Backend

QtObject {
    id: clock
    property date now: new Date()

    readonly property var ruDays: ["Воскресенье", "Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота"]
    readonly property var ruDaysShort: ["Вс", "Пн", "Вт", "Ср", "Чт", "Пт", "Сб"]
    readonly property var ruMonthsGen: [
        "января", "февраля", "марта", "апреля", "мая", "июня",
        "июля", "августа", "сентября", "октября", "ноября", "декабря"
    ]

    readonly property string time: Style.clock24 ? Qt.formatTime(now, "HH:mm")
        : ((now.getHours() % 12) || 12) + Qt.formatTime(now, ":mm")
    readonly property string weekday: ruDays[now.getDay()] || ""
    readonly property string dayMonth: now.getDate() + " " + (ruMonthsGen[now.getMonth()] || "")
    readonly property string date: weekday + ", " + dayMonth
    readonly property string greeting: {
        const h = now.getHours()
        if (h < 5) return "Доброй ночи"
        if (h < 12) return "Доброе утро"
        if (h < 18) return "Добрый день"
        return "Добрый вечер"
    }

    property Timer timer: Timer {
        interval: 1000 * (60 - new Date().getSeconds())
        running: true
        repeat: true
        onTriggered: clock.refresh()
    }
    function refresh() {
        now = new Date()
        timer.interval = 1000 * (60 - now.getSeconds())
        if (timer.running) timer.restart()
    }
    property Connections power: Connections {
        target: Power
        function onScreenOnChanged() { if (Power.screenOn) clock.refresh() }
        function onResumed() { clock.refresh() }
    }
}
""",
        "wild-shell Clock.qml",
    )

    # 2d. EditPill.qml: Frosted glass edit pills with luminous rim
    write_qml(
        os.path.join(shell_qml_dir, "EditPill.qml"),
        """
import QtQuick
import WildShell

Rectangle {
    id: pill
    property string text
    property string glyph
    property real glyphStroke: 2
    signal clicked()

    width: row.implicitWidth + Theme.u(30)
    height: Theme.u(40)
    radius: height / 2
    color: tap.pressed ? Qt.rgba(30 / 255, 36 / 255, 52 / 255, 0.92) : Qt.rgba(16 / 255, 20 / 255, 30 / 255, 0.80)
    border.width: 1
    border.color: Qt.rgba(1, 1, 1, 0.16)
    scale: tap.pressed ? 0.95 : 1
    Behavior on scale { enabled: !Motion.reduced; SpringAnimation { spring: Motion.qtBounce.spring; damping: Motion.qtBounce.damping; epsilon: 0.001 } }

    Row {
        id: row
        anchors.centerIn: parent
        spacing: Theme.u(7)
        Glyph {
            color: Theme.accentText
            anchors.verticalCenter: parent.verticalCenter
            size: Theme.u(17)
            path: pill.glyph
            strokeWidth: pill.glyphStroke
            visible: pill.glyph !== ""
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: pill.text
            color: Theme.wallText
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(14)
            font.weight: Theme.weight(Font.DemiBold)
        }
    }
    MouseArea {
        id: tap
        anchors.fill: parent
        onClicked: pill.clicked()
    }
}
""",
        "wild-shell EditPill.qml",
    )

    # 2e. MediaCard.qml: Translucent glass card + accent squircle Play button + sleek progress
    write_qml(
        os.path.join(shell_qml_dir, "MediaCard.qml"),
        """
import QtQuick
import WildShell
import WildShell.Backend

Card {
    id: card
    property string title
    property string detail
    property real progress: 0
    property bool playing: false
    property string artUrl
    property bool idle: false
    signal toggle()
    signal previous()
    signal next()
    signal open()

    radius: Theme.radiusCard
    height: Theme.u(78)

    TapHandler { onTapped: card.open() }

    Rectangle {
        id: artFrame
        x: Theme.u(12)
        anchors.verticalCenter: parent.verticalCenter
        width: Theme.u(54)
        height: width
        radius: Theme.u(15)
        color: "transparent"
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.16)
        ArtBlob {
            anchors.fill: parent
            anchors.margins: 1
            radius: Theme.u(14)
            source: card.artUrl
        }
    }

    Column {
        anchors.left: artFrame.right
        anchors.leftMargin: Theme.u(13)
        anchors.right: buttons.left
        anchors.rightMargin: Theme.u(12)
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.u(5)
        Text {
            width: parent.width
            text: card.title
            elide: Text.ElideRight
            color: Theme.textPrimary
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(15)
            font.weight: Theme.weight(Font.DemiBold)
        }
        Text {
            width: parent.width
            visible: card.idle
            text: card.detail
            elide: Text.ElideRight
            color: Theme.textSecondary
            font.family: Theme.fontUi
            font.weight: Theme.weight(Font.Normal)
            font.pixelSize: Theme.u(13)
        }
        Rectangle {
            width: parent.width
            visible: !card.idle
            height: Theme.u(4)
            radius: Theme.u(2)
            color: Theme.dark ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(15/255, 17/255, 25/255, 0.12)
            Rectangle {
                width: parent.width * Math.max(0, Math.min(1, card.progress))
                height: parent.height
                radius: parent.radius
                color: Theme.accent
            }
        }
    }

    Row {
        id: buttons
        anchors.right: parent.right
        anchors.rightMargin: Theme.u(12)
        anchors.verticalCenter: parent.verticalCenter
        spacing: Theme.u(8)

        Rectangle {
            width: Theme.u(34)
            height: width
            radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            visible: !card.idle
            color: prevTap.pressed ? Theme.controlPressed : Theme.controlFill
            Glyph {
                anchors.centerIn: parent
                size: Theme.u(16)
                filled: true
                color: Theme.textPrimary
                path: "M19 4 9 12l10 8zM5.8 5h1a.8.8 0 0 1 .8.8v12.4a.8.8 0 0 1 -.8 .8h-1a.8.8 0 0 1 -.8 -.8v-12.4a.8.8 0 0 1 .8 -.8z"
            }
            MouseArea { id: prevTap; anchors.fill: parent; onClicked: card.previous() }
        }
        Rectangle {
            width: Theme.u(46)
            height: width
            radius: Theme.u(16)
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.accent
            scale: playTap.pressed ? 0.92 : 1
            Behavior on scale { enabled: !Motion.reduced; SpringAnimation { spring: Motion.qtBounce.spring; damping: Motion.qtBounce.damping; epsilon: 0.001 } }
            Glyph {
                anchors.centerIn: parent
                size: Theme.u(16)
                filled: true
                color: Theme.accentInk
                path: card.playing
                    ? "M6.5 4h2a1.5 1.5 0 0 1 1.5 1.5v13a1.5 1.5 0 0 1 -1.5 1.5h-2a1.5 1.5 0 0 1 -1.5 -1.5v-13a1.5 1.5 0 0 1 1.5 -1.5zM15.5 4h2a1.5 1.5 0 0 1 1.5 1.5v13a1.5 1.5 0 0 1 -1.5 1.5h-2a1.5 1.5 0 0 1 -1.5 -1.5v-13a1.5 1.5 0 0 1 1.5 -1.5z"
                    : "M7 4.5v15a1 1 0 0 0 1.5 .9l12 -7.5a1 1 0 0 0 0 -1.8l-12 -7.5a1 1 0 0 0 -1.5 .9z"
            }
            MouseArea { id: playTap; anchors.fill: parent; onClicked: card.toggle() }
        }
        Rectangle {
            width: Theme.u(34)
            height: width
            radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            visible: !card.idle
            color: nextTap.pressed ? Theme.controlPressed : Theme.controlFill
            Glyph {
                anchors.centerIn: parent
                size: Theme.u(16)
                filled: true
                color: Theme.textPrimary
                path: "M5 4l10 8-10 8zM17.2 5h1a.8.8 0 0 1 .8.8v12.4a.8.8 0 0 1 -.8 .8h-1a.8.8 0 0 1 -.8 -.8v-12.4a.8.8 0 0 1 .8 -.8z"
            }
            MouseArea { id: nextTap; anchors.fill: parent; onClicked: card.next() }
        }
    }
}
""",
        "wild-shell MediaCard.qml",
    )

    # 2f. Home.qml: Hero Russian Clock+Date header, tightened widget layout,
    # Floating Frosted Glass Dock pill, clean edit hint placement, rounded Done pill.
    home_qml = os.path.join(shell_qml_dir, "Home.qml")
    replace_exact(
        home_qml,
        """    // Geometry in design points (390 wide).
    readonly property real headerTop: 52
    readonly property real widgetsTop: 168
    readonly property real tilesHeight: (showWeather || showFavourites) ? 132 + 12 : 0
    readonly property real sysmonHeight: showSysmon ? 116 + 12 : 0
    readonly property real sysmonTop: widgetsTop + tilesHeight
    readonly property real mediaTop: sysmonTop + sysmonHeight
    readonly property real widgetsBottom: (tilesHeight > 0 || showSysmon || showMedia) ? mediaTop + (showMedia ? 76 + 12 : 0) - 12 : 148""",
        """    // Geometry in design points (390 wide).
    readonly property real headerTop: 50
    readonly property real widgetsTop: 132
    readonly property real tilesHeight: (showWeather || showFavourites) ? 132 + 12 : 0
    readonly property real sysmonHeight: showSysmon ? 124 + 12 : 0
    readonly property real sysmonTop: widgetsTop + tilesHeight
    readonly property real mediaTop: sysmonTop + sysmonHeight
    readonly property real widgetsBottom: (tilesHeight > 0 || showSysmon || showMedia) ? mediaTop + (showMedia ? 78 + 12 : 0) - 12 : 124""",
        "wild-shell Home.qml balanced hero & widget spacing",
    )
    replace_exact(
        home_qml,
        '                height: Theme.u(116)\n                onRemove: home.removeWidget("sysmon")',
        '                height: Theme.u(124)\n                onRemove: home.removeWidget("sysmon")',
        "wild-shell Home.qml SysmonCard height 124",
    )
    replace_exact(
        home_qml,
        '                height: Theme.u(76)\n                onRemove: home.removeWidget("media")',
        '                height: Theme.u(78)\n                onRemove: home.removeWidget("media")',
        "wild-shell Home.qml MediaCard height 78",
    )
    replace_exact(
        home_qml,
        """    readonly property real dockH: 6 + iconDesign + 6
    readonly property real dockTop: designHeight - 8 - 5 - 22 - dockH
    readonly property real gridBottom: dockTop - 18
    readonly property real dotsY: gridBottom + 6""",
        """    readonly property real dockH: 6 + iconDesign + 6
    readonly property real dockTop: designHeight - 8 - 5 - 28 - dockH
    readonly property real gridBottom: dockTop - 22
    readonly property real dotsY: gridBottom + 5""",
        "wild-shell Home.qml floating glass dock vertical rhythm",
    )
    replace_exact(
        home_qml,
        """            // Page one: the at-a-glance line (Home board): the date, a hair
            // divider and the weather when there is one; it opens Calendar.
            Row {
                id: header
                x: Theme.u(24)
                y: Theme.u(home.headerTop)
                spacing: Theme.u(10)
                opacity: home.editing ? 0 : 1
                visible: opacity > 0
                Behavior on opacity { NumberAnimation { duration: Theme.fadeMs } }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: Clock.date
                    color: Theme.wallText
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(20)
                    font.weight: Theme.weight(Font.Medium)
                    font.letterSpacing: -0.01 * Theme.u(20)
                    style: Text.Raised
                    styleColor: Qt.rgba(0, 0, 0, 0.35)
                }
                Rectangle {
                    visible: home.weather !== null
                    anchors.verticalCenter: parent.verticalCenter
                    width: 1
                    height: Theme.u(16)
                    color: Qt.rgba(1, 1, 1, 0.4)
                }
                Text {
                    visible: home.weather !== null
                    anchors.verticalCenter: parent.verticalCenter
                    text: home.weather ? home.weather.temp : ""
                    color: Theme.wallText
                    font.family: Theme.fontUi
                    font.weight: Theme.weight(Font.Normal)
                    font.pixelSize: Theme.u(20)
                    style: Text.Raised
                    styleColor: Qt.rgba(0, 0, 0, 0.35)
                }
                TapHandler {
                    enabled: !home.editing
                    onTapped: home.openFirst(["org.wildos.Calendar", "org.gnome.Calendar"])
                }
            }""",
        """            // Page one: elevated Hero Clock & Russian Date At-a-Glance header.
            Item {
                id: header
                x: Theme.u(20)
                y: Theme.u(home.headerTop)
                width: home.width - Theme.u(40)
                height: Theme.u(64)
                opacity: home.editing ? 0 : 1
                visible: opacity > 0
                Behavior on opacity { NumberAnimation { duration: Theme.fadeMs } }

                Row {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.u(14)

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        text: Clock.time
                        color: Theme.wallText
                        font.family: Theme.fontClock
                        font.pixelSize: Theme.u(42)
                        font.weight: Theme.weight(Font.Light)
                        font.letterSpacing: -0.03 * Theme.u(42)
                        font.features: { "tnum": 1 }
                        style: Text.Raised
                        styleColor: Qt.rgba(0, 0, 0, 0.42)
                    }

                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Theme.u(1.5)
                        height: Theme.u(34)
                        radius: 1
                        color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.55)
                    }

                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.u(2)

                        Text {
                            text: Clock.weekday.toUpperCase()
                            color: Theme.wallAccentText
                            font.family: Theme.fontUi
                            font.pixelSize: Theme.u(11)
                            font.weight: Theme.weight(Font.Bold)
                            font.letterSpacing: 0.08 * Theme.u(11)
                            style: Text.Raised
                            styleColor: Qt.rgba(0, 0, 0, 0.45)
                        }
                        Row {
                            spacing: Theme.u(8)
                            Text {
                                text: Clock.dayMonth
                                color: Theme.wallText
                                font.family: Theme.fontUi
                                font.pixelSize: Theme.u(18)
                                font.weight: Theme.weight(Font.DemiBold)
                                style: Text.Raised
                                styleColor: Qt.rgba(0, 0, 0, 0.40)
                            }
                            Text {
                                visible: home.weather !== null
                                text: home.weather ? ("· " + home.weather.temp) : ""
                                color: Theme.wallTextSecondary
                                font.family: Theme.fontUi
                                font.pixelSize: Theme.u(17)
                                font.weight: Theme.weight(Font.Medium)
                                style: Text.Raised
                                styleColor: Qt.rgba(0, 0, 0, 0.35)
                            }
                        }
                    }
                }

                TapHandler {
                    enabled: !home.editing
                    onTapped: home.openFirst(["org.wildos.Clock", "org.wildos.Calendar", "org.gnome.Calendar"])
                }
            }""",
        "wild-shell Home.qml Hero Clock & Russian Date header",
    )
    replace_exact(
        home_qml,
        """        // The dock: the same row on every page, Android's hotseat. Icons
        // only, as there.
        // Four buttons that stay, each showing whatever its cell holds: a
        // button rebuilt under a dragging finger would lose the drop.
        Repeater {""",
        """        // Floating frosted-glass dock container pill behind the hotseat row.
        Rectangle {
            id: dockPill
            x: Theme.u(12)
            y: Theme.u(home.dockTop - 8)
            width: parent.width - Theme.u(24)
            height: Theme.u(home.dockH + 16)
            radius: Theme.u(28)
            color: Theme.dockBg
            border.width: 1
            border.color: Theme.dockBorder
            Rectangle {
                anchors.fill: parent
                anchors.margins: 1
                radius: parent.radius - 1
                gradient: Gradient {
                    GradientStop { position: 0.0; color: Theme.dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(1, 1, 1, 0.45) }
                    GradientStop { position: 0.5; color: "transparent" }
                }
            }
        }

        // The dock: the same row on every page, Android's hotseat. Icons
        // only, as there.
        // Four buttons that stay, each showing whatever its cell holds: a
        // button rebuilt under a dragging finger would lose the drop.
        Repeater {""",
        "wild-shell Home.qml floating frosted glass dock pill",
    )
    replace_exact(
        home_qml,
        """        Text {
            visible: home.editing && home.dragKey === ""
            anchors.horizontalCenter: parent.horizontalCenter
            y: Theme.u(home.dockTop + home.dockH + 4)""",
        """        Text {
            visible: home.editing && home.dragKey === ""
            anchors.horizontalCenter: parent.horizontalCenter
            y: Theme.u(home.dockTop - 28)""",
        "wild-shell Home.qml edit hint cleanly above dock pill",
    )
    replace_exact(
        home_qml,
        """            Rectangle {
                id: done
                anchors.right: parent.right
                width: doneText.implicitWidth + Theme.u(40)
                height: parent.height
                radius: Theme.radiusTile
                color: Theme.accent""",
        """            Rectangle {
                id: done
                anchors.right: parent.right
                width: doneText.implicitWidth + Theme.u(36)
                height: parent.height
                radius: height / 2
                color: Theme.accent""",
        "wild-shell Home.qml pill Done button",
    )

    # 2g. ToolsGroup.qml: Russian "Утилиты" + frosted glass folder tile
    write_qml(
        os.path.join(shell_qml_dir, "ToolsGroup.qml"),
        """
import QtQuick
import WildShell
import WildShell.Backend

Item {
    id: group
    property var apps: []
    property string name: "Утилиты"
    signal opened()

    height: Theme.u(6 + 60 + 8) + label.implicitHeight + Theme.u(6)

    Rectangle {
        id: tile
        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.u(6)
        width: Theme.u(60)
        height: width
        radius: Theme.u(18)
        color: Theme.dark ? Qt.rgba(28 / 255, 34 / 255, 50 / 255, 0.85) : Qt.rgba(235 / 255, 239 / 255, 248 / 255, 0.92)
        border.width: 1
        border.color: Theme.glassBorder
        scale: tap.pressed ? 0.93 : 1
        Behavior on scale { enabled: !Motion.reduced; SpringAnimation { spring: Motion.qtBounce.spring; damping: Motion.qtBounce.damping; epsilon: 0.001 } }

        Grid {
            anchors.fill: parent
            anchors.margins: Theme.u(6)
            columns: 2
            spacing: Theme.u(3)
            Repeater {
                model: group.apps.slice(0, 4)
                Item {
                    required property string modelData
                    width: (tile.width - Theme.u(15)) / 2
                    height: width
                    AppIcon {
                        anchors.centerIn: parent
                        size: Theme.u(21)
                        shadow: false
                        source: Apps.icon(parent.modelData)
                    }
                }
            }
        }
    }

    Text {
        id: label
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: tile.bottom
        anchors.topMargin: Theme.u(8)
        text: group.name
        color: Theme.textPrimary
        font.family: Theme.fontUi
        font.pixelSize: Theme.u(13)
        font.weight: Theme.weight(Font.Medium)
        style: Theme.dark ? Text.Raised : Text.Normal
        styleColor: Qt.rgba(0, 0, 0, 0.35)
    }

    MouseArea {
        id: tap
        anchors.fill: parent
        onClicked: group.opened()
    }
    Accessible.role: Accessible.Button
    Accessible.name: group.name + ", " + group.apps.length
}
""",
        "wild-shell ToolsGroup.qml",
    )

    # 2h. AllApps.qml: Frosted translucent obsidian drawer, grabber pill,
    # accent count chip, glowing glass search pill with clear button, Russian labels.
    write_qml(
        os.path.join(shell_qml_dir, "AllApps.qml"),
        """
import QtQuick
import WildShell
import WildShell.Backend

// All apps drawer: frosted midnight-obsidian backdrop rising from the bottom.
Rectangle {
    id: all
    property bool shown: false
    signal launch(string appKey, point origin)
    signal closeRequested()

    property real pull: -1
    readonly property real goal: pull >= 0 ? height * (1 - pull) : shown ? down : height
    readonly property bool tracking: pull >= 0 || down > 0
    property real offset: height
    function place() {
        if (tracking) {
            settle.stop()
            offset = goal
        } else if (Math.abs(offset - goal) > 0.5) {
            settle.from = offset
            settle.to = goal
            settle.restart()
        }
    }
    onGoalChanged: place()
    onTrackingChanged: place()
    onHeightChanged: if (!settle.running && !tracking) offset = goal
    NumberAnimation {
        id: settle
        target: all
        property: "offset"
        duration: Theme.moveMs
        easing.type: Easing.Bezier
        easing.bezierCurve: Theme.curve
    }

    readonly property real gridDown: grid.draggingVertically ? Math.max(0, -2 * grid.verticalOvershoot) : 0
    readonly property real headerDown: headerDrag.active ? Math.max(0, headerDrag.translation.y) : 0
    readonly property real down: Math.max(gridDown, headerDown)
    property var downSamples: []
    property real lastDown: 0
    onDownChanged: {
        if (!grid.draggingVertically && !headerDrag.active) return
        const now = Date.now()
        lastDown = down
        downSamples = downSamples.filter(p => now - p.t < 100).concat([{ t: now, y: down }])
    }
    function downEnded() {
        const now = Date.now()
        const recent = downSamples.filter(p => now - p.t < 100)
        let v = 0
        if (recent.length > 1) v = (recent[recent.length - 1].y - recent[0].y) * 1000 / Math.max(40, now - recent[0].t)
        const dist = lastDown
        downSamples = []
        lastDown = 0
        if ((dist > Theme.u(80) || v > Theme.u(350)) && v > -Theme.u(300)) all.closeRequested()
    }

    color: Theme.dark ? Qt.rgba(9 / 255, 11 / 255, 18 / 255, 0.93) : Qt.rgba(244 / 255, 246 / 255, 251 / 255, 0.96)
    visible: offset < height
    y: offset
    onShownChanged: {
        if (!shown) {
            search.text = ""
            folder.open = false
            menu.close()
        }
    }

    readonly property var toolKeys: ["calculator", "clock", "files", "notes", "voice"]
    readonly property string query: search.text.trim().toLowerCase()

    readonly property var tools: {
        Apps.count
        return Apps.ids().filter(id => toolKeys.indexOf(Apps.iconKey(id)) >= 0)
    }
    readonly property var entries: {
        Apps.count
        const ids = Apps.ids()
        if (query !== "") return ids.filter(id => Apps.name(id).toLowerCase().indexOf(query) >= 0)
        if (tools.length < 2) return ids
        const out = ids.filter(id => tools.indexOf(id) < 0)
        let at = out.findIndex(id => Apps.name(id).localeCompare("Утилиты") > 0)
        if (at < 0) at = out.length
        out.splice(at, 0, "")
        return out
    }

    property var home: null
    function isOnHome(id) {
        return !!home && home.isOnHome(id)
    }
    function addToHome(id) {
        if (home) home.addApp(id)
    }

    // Subtle top ambient accent glow
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: Theme.u(200)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, Theme.dark ? 0.10 : 0.08) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    StatusBar {
        id: status
        anchors.left: parent.left
        anchors.right: parent.right
        ink: Theme.textPrimary
    }

    // Grabber pill
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.u(42)
        width: Theme.u(38)
        height: Theme.u(4)
        radius: height / 2
        color: Theme.dark ? Qt.rgba(1, 1, 1, 0.22) : Qt.rgba(15/255, 17/255, 25/255, 0.18)
    }

    Item {
        id: header
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: Theme.u(56)
        anchors.leftMargin: Theme.u(20)
        anchors.rightMargin: Theme.u(20)
        height: Theme.u(38)

        Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "Все приложения"
            color: Theme.textPrimary
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(28)
            font.weight: Theme.weight(Font.DemiBold)
            font.letterSpacing: -0.02 * Theme.u(28)
        }

        Rectangle {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            height: Theme.u(26)
            width: countText.implicitWidth + Theme.u(18)
            radius: height / 2
            color: Theme.accentSoft
            border.width: 1
            border.color: Theme.accentBorder

            Text {
                id: countText
                anchors.centerIn: parent
                text: Apps.count + " прилож."
                color: Theme.accentText
                font.family: Theme.fontUi
                font.pixelSize: Theme.u(12)
                font.weight: Theme.weight(Font.DemiBold)
            }
        }
    }

    // Frosted glass search bar with focus accent border & clear button
    Rectangle {
        id: field
        anchors.top: header.bottom
        anchors.topMargin: Theme.u(16)
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: Theme.u(16)
        anchors.rightMargin: Theme.u(16)
        height: Theme.u(50)
        radius: Theme.u(18)
        color: Theme.dark ? Qt.rgba(22 / 255, 27 / 255, 40 / 255, 0.85) : "#ffffff"
        border.width: 1
        border.color: search.activeFocus ? Theme.accent : Theme.glassBorder
        Behavior on border.color { ColorAnimation { duration: Theme.ms(180) } }

        Glyph {
            id: glass
            anchors.left: parent.left
            anchors.leftMargin: Theme.u(16)
            anchors.verticalCenter: parent.verticalCenter
            path: Glyphs.search
            size: Theme.u(20)
            color: search.activeFocus ? Theme.accent : Theme.textSecondary
            Behavior on color { ColorAnimation { duration: Theme.ms(180) } }
        }
        TextInput {
            id: search
            anchors.left: glass.right
            anchors.leftMargin: Theme.u(12)
            anchors.right: clearBtn.left
            anchors.rightMargin: Theme.u(8)
            anchors.verticalCenter: parent.verticalCenter
            color: Theme.textPrimary
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(16)
            inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText
            Text {
                visible: search.text === "" && search.preeditText === ""
                text: "Поиск приложений"
                color: Theme.textSecondary
                font: search.font
            }
        }
        Item {
            id: clearBtn
            anchors.right: parent.right
            anchors.rightMargin: Theme.u(6)
            anchors.verticalCenter: parent.verticalCenter
            width: search.text !== "" ? Theme.u(36) : 0
            height: Theme.u(36)
            visible: width > 0
            Rectangle {
                anchors.centerIn: parent
                width: Theme.u(22)
                height: width
                radius: width / 2
                color: Theme.controlFill
                Glyph {
                    anchors.centerIn: parent
                    size: Theme.u(13)
                    path: Glyphs.close
                    color: Theme.textPrimary
                }
            }
            MouseArea {
                anchors.fill: parent
                onClicked: search.text = ""
            }
        }
    }

    Row {
        id: section
        anchors.top: field.bottom
        anchors.topMargin: Theme.u(16)
        anchors.left: parent.left
        anchors.leftMargin: Theme.u(20)
        spacing: Theme.u(7)

        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: Theme.u(6)
            height: width
            radius: width / 2
            color: Theme.accent
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: all.query === "" ? "А — Я" : (all.entries.length === 0 ? "Ничего не найдено" : "Результаты")
            color: Theme.textSecondary
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(12)
            font.weight: Theme.weight(Font.Bold)
            font.letterSpacing: 0.06 * Theme.u(12)
        }
    }

    GridView {
        id: grid
        anchors.top: section.bottom
        anchors.topMargin: Theme.u(10)
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: Theme.u(8)
        anchors.rightMargin: Theme.u(8)
        bottomMargin: Theme.u(32) + Keyboard.height
        clip: true
        cellWidth: width / 4
        cellHeight: Theme.u(102)
        model: all.entries
        boundsBehavior: Flickable.DragAndOvershootBounds
        boundsMovement: Flickable.StopAtBounds
        onDraggingVerticallyChanged: if (!draggingVertically) all.downEnded()
        delegate: Item {
            id: cell
            required property string modelData
            width: grid.cellWidth
            height: grid.cellHeight

            AppButton {
                onWall: false
                visible: cell.modelData !== ""
                width: parent.width
                appKey: cell.modelData
                dense: false
                onLaunch: (key, origin) => all.launch(key, origin)
                onHeld: (b) => menu.openFor(b, all.isOnHome(b.appKey))
            }
            ToolsGroup {
                visible: cell.modelData === ""
                width: parent.width
                apps: all.tools
                onOpened: folder.open = true
            }
        }
    }

    DragHandler {
        id: headerDrag
        target: null
        xAxis.enabled: false
        onActiveChanged: if (!active) all.downEnded()
    }

    // The Tools group, opened.
    Item {
        id: folder
        property bool open: false
        anchors.fill: parent
        visible: open || dim.opacity > 0

        Rectangle {
            id: dim
            anchors.fill: parent
            color: "black"
            opacity: folder.open ? 0.65 : 0
            Behavior on opacity { NumberAnimation { duration: Theme.fadeMs } }
            MouseArea { anchors.fill: parent; onClicked: folder.open = false }
        }
        Column {
            anchors.horizontalCenter: parent.horizontalCenter
            y: Theme.u(200)
            spacing: Theme.u(16)
            opacity: folder.open ? 1 : 0
            scale: folder.open ? 1 : 0.9
            Behavior on opacity { NumberAnimation { duration: Theme.fadeMs } }
            Behavior on scale { enabled: !Motion.reduced; SpringAnimation { spring: Motion.qtBounce.spring; damping: Motion.qtBounce.damping; epsilon: 0.001 } }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                text: "Утилиты"
                color: Theme.wallText
                font.family: Theme.fontUi
                font.pixelSize: Theme.u(22)
                font.weight: Theme.weight(Font.DemiBold)
            }
            Rectangle {
                width: Theme.u(320)
                height: toolsGrid.height + Theme.u(32)
                radius: Theme.u(32)
                color: Theme.dark ? Qt.rgba(20 / 255, 24 / 255, 36 / 255, 0.94) : "#ffffff"
                border.width: 1
                border.color: Theme.glassBorder
                Grid {
                    id: toolsGrid
                    anchors.centerIn: parent
                    columns: 3
                    rowSpacing: Theme.u(6)
                    Repeater {
                        model: folder.open ? all.tools : []
                        AppButton {
                            required property string modelData
                            onWall: false
                            width: Theme.u(96)
                            appKey: modelData
                            dense: false
                            onLaunch: (key, origin) => {
                                folder.open = false
                                all.launch(key, origin)
                            }
                            onHeld: (b) => menu.openFor(b, all.isOnHome(b.appKey))
                        }
                    }
                }
            }
        }
    }

    LongPressMenu {
        id: menu
        anchors.fill: parent
        fromHome: false
        onLaunchApp: (key) => all.launch(key, Qt.point(all.width / 2, all.height / 2))
        onAddToHome: (key) => all.addToHome(key)
        onRemoveFromHome: (key) => { if (all.home) all.home.removeApp(key) }
        onAppInfoOpened: all.closeRequested()
    }
}
""",
        "wild-shell AllApps.qml",
    )

    # 2i. AddWidgetSheet.qml: Complete flagship redesign with color-coded squircle icon badges,
    # active widget accent border/glow, status count badge, crisp pills, Russian UI.
    write_qml(
        os.path.join(shell_qml_dir, "AddWidgetSheet.qml"),
        """
import QtQuick
import WildShell
import WildShell.Backend

Item {
    id: sheet
    property bool shown: false
    property bool hasWeather: false
    property bool hasTimer: false

    visible: shown || panel.y < height

    readonly property var widgets: [
        {
            id: "sysmon", name: "Монитор системы",
            about: "Графики CPU, GPU, RAM и температуры",
            absent: "", ready: true,
            badge: "#10B981",
            glyph: "M3 12h4l2.5-6 4 12 2.5-6H21"
        },
        {
            id: "media", name: "Музыка",
            about: "Текущий трек, обложка и управление",
            absent: "", ready: true,
            badge: "#8B5CF6",
            glyph: "M9 18V5l12-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zM21 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0z"
        },
        {
            id: "favourites", name: "Избранное",
            about: "Быстрые звонки и сообщения контактам",
            absent: "", ready: true,
            badge: "#F43F5E",
            glyph: "M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"
        },
        {
            id: "weather", name: "Погода",
            about: "Температура и прогноз на день",
            absent: "Нужна служба погоды", ready: hasWeather,
            badge: "#F59E0B",
            glyph: "M12 3v2M12 19v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M3 12h2M19 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z"
        },
        {
            id: "timer", name: "Таймер",
            about: "Активный таймер на главном экране",
            absent: "Нужно приложение часов", ready: hasTimer,
            badge: "#3B82F6",
            glyph: "M10 2h4M12 14l3-3M12 6a8 8 0 1 0 0 16 8 8 0 0 0 0-16z"
        }
    ]

    readonly property int activeCount: {
        let c = 0
        for (let i = 0; i < widgets.length; i++) {
            if (widgets[i].ready && HomeLayout.widgets.indexOf(widgets[i].id) >= 0) c++
        }
        return c
    }

    Rectangle {
        anchors.fill: parent
        color: "black"
        opacity: sheet.shown ? 0.56 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.sheetFadeMs } }
        MouseArea { anchors.fill: parent; onClicked: sheet.shown = false }
    }

    Rectangle {
        id: panel
        width: parent.width
        height: column.height + Theme.u(68)
        y: sheet.shown ? parent.height - height + radius : parent.height
        radius: Theme.u(32)
        color: Theme.sheet
        border.color: Theme.sheetEdge
        border.width: 1
        Behavior on y { enabled: !Motion.reduced; SpringAnimation { spring: Motion.qtPanel.spring; damping: Motion.qtPanel.damping; epsilon: 0.25 } }

        // Subtle top glass sheen
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 1
            height: Theme.u(80)
            radius: parent.radius - 1
            gradient: Gradient {
                GradientStop { position: 0.0; color: Theme.dark ? Qt.rgba(1, 1, 1, 0.06) : Qt.rgba(1, 1, 1, 0.5) }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }

        DragHandler {
            target: null
            xAxis.enabled: false
            property real dy: 0
            onTranslationChanged: if (active) dy = translation.y
            onActiveChanged: if (!active && dy > Theme.u(60)) sheet.shown = false
        }

        Column {
            id: column
            x: Theme.u(18)
            y: Theme.u(12)
            width: parent.width - Theme.u(36)
            spacing: Theme.u(12)

            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                width: Theme.u(42)
                height: Theme.u(4.5)
                radius: height / 2
                color: Theme.dark ? Qt.rgba(1, 1, 1, 0.24) : Theme.skeleton
            }

            Item {
                width: parent.width
                height: Theme.u(42)

                Column {
                    anchors.left: parent.left
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.u(2)
                    Text {
                        text: "Виджеты"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(22)
                        font.weight: Theme.weight(Font.DemiBold)
                        font.letterSpacing: -0.015 * Theme.u(22)
                    }
                    Text {
                        text: "Настройте карточки главного экрана"
                        color: Theme.textSecondary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(12)
                    }
                }

                Rectangle {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    height: Theme.u(26)
                    width: actTxt.implicitWidth + Theme.u(16)
                    radius: height / 2
                    color: Theme.accentSoft
                    border.width: 1
                    border.color: Theme.accentBorder
                    Text {
                        id: actTxt
                        anchors.centerIn: parent
                        text: "Активно: " + sheet.activeCount
                        color: Theme.accentText
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(12)
                        font.weight: Theme.weight(Font.DemiBold)
                    }
                }
            }

            Repeater {
                model: sheet.widgets
                Rectangle {
                    id: rowCard
                    required property var modelData
                    readonly property bool added: modelData.ready && HomeLayout.widgets.indexOf(modelData.id) >= 0
                    readonly property color badgeCol: Qt.color(modelData.badge)
                    width: column.width
                    height: Theme.u(78)
                    radius: Theme.u(20)
                    opacity: modelData.ready ? 1.0 : 0.56
                    color: added ? Theme.accentSoft : Theme.sheetRow
                    border.width: 1
                    border.color: added ? Theme.accentBorder : (Theme.dark ? Qt.rgba(1, 1, 1, 0.08) : Theme.line)
                    Behavior on color { ColorAnimation { duration: Theme.ms(180) } }
                    Behavior on border.color { ColorAnimation { duration: Theme.ms(180) } }

                    // Colored squircle icon badge
                    Rectangle {
                        id: iconBadge
                        anchors.left: parent.left
                        anchors.leftMargin: Theme.u(13)
                        anchors.verticalCenter: parent.verticalCenter
                        width: Theme.u(44)
                        height: width
                        radius: Theme.u(14)
                        border.width: 1
                        border.color: Qt.rgba(1, 1, 1, 0.22)
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: Qt.lighter(rowCard.badgeCol, 1.18) }
                            GradientStop { position: 1.0; color: Qt.darker(rowCard.badgeCol, 1.16) }
                        }
                        Glyph {
                            anchors.centerIn: parent
                            size: Theme.u(21)
                            strokeWidth: 2.0
                            color: "#ffffff"
                            path: rowCard.modelData.glyph
                        }
                    }

                    Column {
                        anchors.left: iconBadge.right
                        anchors.leftMargin: Theme.u(13)
                        anchors.right: actionSlot.left
                        anchors.rightMargin: Theme.u(10)
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: Theme.u(2)
                        Text {
                            width: parent.width
                            elide: Text.ElideRight
                            text: rowCard.modelData.name
                            color: Theme.textPrimary
                            font.family: Theme.fontUi
                            font.pixelSize: Theme.u(15)
                            font.weight: Theme.weight(Font.DemiBold)
                        }
                        Text {
                            width: parent.width
                            text: rowCard.modelData.ready ? rowCard.modelData.about : rowCard.modelData.absent
                            color: Theme.textSecondary
                            font.family: Theme.fontUi
                            font.weight: Theme.weight(Font.Normal)
                            font.pixelSize: Theme.u(12)
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                    }

                    Item {
                        id: actionSlot
                        anchors.right: parent.right
                        anchors.rightMargin: Theme.u(12)
                        anchors.verticalCenter: parent.verticalCenter
                        width: rowCard.modelData.ready ? toggle.width : soonPill.width
                        height: Theme.u(38)

                        Rectangle {
                            id: toggle
                            visible: rowCard.modelData.ready
                            anchors.centerIn: parent
                            width: label.implicitWidth + Theme.u(26)
                            height: Theme.u(38)
                            radius: Theme.u(13)
                            color: rowCard.added ? Qt.rgba(255/255, 143/255, 135/255, 0.14) : Theme.accent
                            border.color: rowCard.added ? Qt.rgba(255/255, 143/255, 135/255, 0.34) : "transparent"
                            border.width: rowCard.added ? 1 : 0
                            scale: btnTap.pressed ? 0.93 : 1
                            Behavior on scale { enabled: !Motion.reduced; SpringAnimation { spring: Motion.qtBounce.spring; damping: Motion.qtBounce.damping; epsilon: 0.001 } }

                            Text {
                                id: label
                                anchors.centerIn: parent
                                text: rowCard.added ? "Убрать" : "Добавить"
                                color: rowCard.added ? Theme.textDestructive : Theme.accentInk
                                font.family: Theme.fontUi
                                font.pixelSize: Theme.u(13)
                                font.weight: Theme.weight(Font.Bold)
                            }
                            MouseArea {
                                id: btnTap
                                anchors.fill: parent
                                onClicked: {
                                    const id = rowCard.modelData.id
                                    const list = HomeLayout.widgets.filter(w => w !== id)
                                    if (!rowCard.added) list.push(id)
                                    HomeLayout.widgets = list
                                }
                            }
                        }

                        Rectangle {
                            id: soonPill
                            visible: !rowCard.modelData.ready
                            anchors.centerIn: parent
                            width: soonTxt.implicitWidth + Theme.u(18)
                            height: Theme.u(28)
                            radius: height / 2
                            color: Theme.controlFill
                            Text {
                                id: soonTxt
                                anchors.centerIn: parent
                                text: "Скоро"
                                color: Theme.textSecondary
                                font.family: Theme.fontUi
                                font.pixelSize: Theme.u(11)
                                font.weight: Theme.weight(Font.DemiBold)
                            }
                        }
                    }
                }
            }
        }
    }
}
""",
        "wild-shell AddWidgetSheet.qml",
    )

    # 2j. ControlTile.qml: Glassmorphic quick-settings tiles with crisp 1px rim & subtle accent glow when ON
    control_tile = os.path.join(shell_qml_dir, "ControlTile.qml")
    replace_exact(
        control_tile,
        """        Rectangle {
            anchors.fill: parent
            radius: Theme.u(14)
            color: Theme.panelTile
        }""",
        """        Rectangle {
            anchors.fill: parent
            radius: Theme.u(18)
            color: tile.on ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, Theme.dark ? 0.16 : 0.18) : Theme.panelTile
            border.width: 1
            border.color: tile.on ? Theme.accentBorder : Theme.glassBorder
            Behavior on color { ColorAnimation { duration: Motion.effectsFastMs } }
            Behavior on border.color { ColorAnimation { duration: Motion.effectsFastMs } }
        }""",
        "wild-shell ControlTile.qml glassmorphic accent tile",
    )

    # 2k. Pulldown.qml: glass header buttons with hairline rim + Russian swipe hint
    pulldown = os.path.join(shell_qml_dir, "Pulldown.qml")
    replace_exact(
        pulldown,
        """        width: Theme.u(44)
        height: width
        radius: Theme.u(12)
        color: Theme.panelTile""",
        """        width: Theme.u(44)
        height: width
        radius: Theme.u(15)
        color: Theme.panelTile
        border.width: 1
        border.color: Theme.glassBorder""",
        "wild-shell Pulldown.qml glass header button",
    )
    replace_exact(
        pulldown,
        '                text: "Swipe up to close"',
        '                text: "Смахните вверх, чтобы закрыть"',
        "wild-shell Pulldown.qml Russian swipe hint",
        required=False,
    )

    # 2l. LongPressMenu.qml: luminous border + rounded-20 glass menu card
    lp = os.path.join(shell_qml_dir, "LongPressMenu.qml")
    replace_exact(
        lp,
        """        radius: Theme.radiusControl
        color: Theme.card""",
        """        radius: Theme.u(20)
        color: Theme.dark ? Qt.rgba(16 / 255, 20 / 255, 31 / 255, 0.94) : "#ffffff"
        border.width: 1
        border.color: Theme.glassBorder""",
        "wild-shell LongPressMenu.qml frosted glass card",
    )


# =============================================================================
# 3. WILD-SETTINGS REDESIGN (Color-coded Badges, Section Headers, Chevrons, RU)
# =============================================================================
def patch_wild_settings(settings_qml_dir):
    # 3a. HomePage.qml: structured section headers + vibrant color-coded squircle icon badges
    write_qml(
        os.path.join(settings_qml_dir, "HomePage.qml"),
        """
import QtQuick
import Wild.Ui
import WildSettings.Backend

Item {
    id: page
    objectName: "settings-home"
    property string title: qsTr("Настройки")
    property Item pageStack
    signal back()

    function openPage(key) {
        search.input.focus = false
        Qt.inputMethod.hide()
        if (!TreeStore.openScreen(pageStack, key)) pageStack.push(Qt.resolvedUrl("TreePage.qml"), { key: key })
    }

    readonly property var sections: [
        { label: "ПОДКЛЮЧЕНИЯ", keys: ["net", "devices", "computer"] },
        { label: "УСТРОЙСТВО", keys: ["apps", "notif", "battery", "storage"] },
        { label: "ЭКРАН И ЗВУК", keys: ["sound", "display", "wallpaper", "a11y"] },
        { label: "БЕЗОПАСНОСТЬ", keys: ["security", "location", "safety", "accounts"] },
        { label: "СИСТЕМА", keys: ["modes", "desktop", "system", "updates", "about"] }
    ].map(s => ({ label: s.label, keys: s.keys.filter(k => !TreeStore.pageAbsent(k)) }))
     .filter(s => s.keys.length > 0)

    readonly property var icons: ({
        net: "wifi", devices: "devices", computer: "computer",
        apps: "apps", notif: "notifications", battery: "battery", storage: "storage",
        sound: "sound", display: "display", wallpaper: "style", a11y: "accessibility",
        security: "privacy", location: "location", safety: "safety", accounts: "passwords",
        modes: "modes", desktop: "desktop", system: "system", updates: "updates", about: "about"
    })

    readonly property var badgeColors: ({
        net: "#2563EB",
        devices: "#6366F1",
        computer: "#0284C7",
        apps: "#7C3AED",
        notif: "#E11D48",
        battery: "#059669",
        storage: "#D97706",
        sound: "#DB2777",
        display: "#0891B2",
        wallpaper: "#EA580C",
        a11y: "#0D9488",
        security: "#2563EB",
        location: "#16A34A",
        safety: "#DC2626",
        accounts: "#9333EA",
        modes: "#4F46E5",
        desktop: "#0284C7",
        system: "#475569",
        updates: "#2563EB",
        about: "#64748B"
    })

    readonly property var results: TreeStore.search(search.text)

    Rectangle {
        anchors.fill: parent
        color: Theme.bgPage
    }

    // Subtle top ambient accent wash
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: Theme.u(190)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, Theme.dark ? 0.08 : 0.06) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    component SectionRow: ListRow {
        required property string key
        objectName: "row-" + key
        title: TreeStore.pages[key] ? TreeStore.pages[key].title : key
        value: TreeStore.summary(key)
        iconSource: Qt.resolvedUrl("../assets/rows/" + (page.icons[key] || "system") + ".svg")
        badgeColor: page.badgeColors[key] || "#475569"
        imageSize: 20
        chevron: true
        minHeight: 66
        verticalPadding: 11
        titleSize: 16
        titleWeight: 600
        onClicked: page.openPage(key)
    }

    Flickable {
        id: list
        objectName: "settings-list"
        anchors.top: parent.top
        anchors.topMargin: Theme.topInset
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.bottomInset
        clip: true
        contentWidth: width
        contentHeight: top.height + Theme.u(18) + column.height + Theme.u(44)

        Column {
            id: top
            width: list.width
            Text {
                x: Theme.u(20)
                topPadding: Theme.u(24)
                text: page.title
                color: Theme.textPrimary
                font.family: Theme.fontUi
                font.pixelSize: Theme.fs(34)
                font.weight: Theme.weight(Font.DemiBold)
                font.letterSpacing: -0.025 * Theme.fs(34)
            }
            Item { width: 1; height: Theme.u(18) }
            SearchField {
                id: search
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: Theme.u(16)
                anchors.rightMargin: Theme.u(16)
                placeholder: qsTr("Поиск настроек")
                onTextChanged: list.contentY = 0
            }
        }

        Column {
            id: column
            x: Theme.u(16)
            y: top.height + Theme.u(18)
            width: list.width - Theme.u(32)
            spacing: Theme.u(18)

            Repeater {
                model: search.text.trim().length >= 2 ? [] : page.sections
                Column {
                    required property var modelData
                    width: column.width
                    spacing: Theme.u(8)

                    Text {
                        x: Theme.u(6)
                        text: modelData.label
                        color: Theme.textSecondary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.fs(11)
                        font.weight: Theme.weight(Font.Bold)
                        font.letterSpacing: 0.08 * Theme.fs(11)
                    }
                    ListGroup {
                        width: parent.width
                        Repeater {
                            model: modelData.keys
                            SectionRow { required property string modelData; key: modelData }
                        }
                    }
                }
            }

            ListGroup {
                visible: search.text.trim().length >= 2 && page.results.length > 0
                width: column.width
                Repeater {
                    model: page.results
                    ListRow {
                        required property var modelData
                        title: modelData.title
                        value: modelData.where
                        chevron: true
                        onClicked: page.openPage(modelData.page)
                    }
                }
            }
            Label {
                visible: search.text.trim().length >= 2 && page.results.length === 0
                x: Theme.u(6)
                text: qsTr("Ничего не найдено")
                size: 15
                color: Theme.textSecondary
            }
        }
    }
}
""",
        "wild-settings HomePage.qml",
    )

    # 3b. TreeRow.qml: matching elevated rounded-20/6 glass slabs with hairline border + right chevron
    tree_row = os.path.join(settings_qml_dir, "TreeRow.qml")
    replace_exact(
        tree_row,
        """    Rectangle {
        anchors.fill: parent
        anchors.leftMargin: -Theme.u(18)
        anchors.rightMargin: -Theme.u(18)
        color: tap.pressed && r.tappable ? Qt.tint(Theme.card, Qt.rgba(Theme.textPrimary.r, Theme.textPrimary.g, Theme.textPrimary.b, 0.04)) : Theme.card
        topLeftRadius: Theme.u(r.first ? 16 : 4)
        topRightRadius: Theme.u(r.first ? 16 : 4)
        bottomLeftRadius: Theme.u(r.last ? 16 : 4)
        bottomRightRadius: Theme.u(r.last ? 16 : 4)
    }""",
        """    Rectangle {
        anchors.fill: parent
        anchors.leftMargin: -Theme.u(18)
        anchors.rightMargin: -Theme.u(18)
        color: tap.pressed && r.tappable ? Qt.tint(Theme.card, Qt.rgba(Theme.textPrimary.r, Theme.textPrimary.g, Theme.textPrimary.b, 0.05)) : Theme.card
        border.width: 1
        border.color: Theme.cardBorder
        topLeftRadius: Theme.u(r.first ? 20 : 6)
        topRightRadius: Theme.u(r.first ? 20 : 6)
        bottomLeftRadius: Theme.u(r.last ? 20 : 6)
        bottomRightRadius: Theme.u(r.last ? 20 : 6)
    }""",
        "wild-settings TreeRow.qml elevated glass slabs",
    )
    replace_exact(
        tree_row,
        """            border.width: on ? Theme.u(7) : Theme.u(2)
            border.color: on ? Theme.accent : Qt.rgba(Theme.textPrimary.r, Theme.textPrimary.g, Theme.textPrimary.b, 0.4)
            Behavior on border.width { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        }
    }""",
        """            border.width: on ? Theme.u(7) : Theme.u(2)
            border.color: on ? Theme.accent : Qt.rgba(Theme.textPrimary.r, Theme.textPrimary.g, Theme.textPrimary.b, 0.4)
            Behavior on border.width { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        }
        Icon {
            visible: (r.kind === "nav" || r.kind === "link") && r.why === ""
            anchors.verticalCenter: parent.verticalCenter
            name: "chevron"
            size: 16
            strokeWidth: 2.0
            color: Theme.textSecondary
            opacity: 0.45
        }
    }""",
        "wild-settings TreeRow.qml navigation chevrons",
    )

    # 3c. TreeStore.qml: translate remaining English live summaries ("Ring and vibrate", "Not paired")
    tree_store = os.path.join(settings_qml_dir, "TreeStore.qml")
    with open(tree_store, "r", encoding="utf-8") as f:
        ts = f.read()
    changed = 0
    for old, new in [
        ('full: "Ring and vibrate", quiet: "Vibrate only", silent: "Silent"',
         'full: "Звонок и вибрация", quiet: "Только вибрация", silent: "Без звука"'),
        ('|| "Ring and vibrate"', '|| "Звонок и вибрация"'),
        ('"Ring and vibrate": "full", "Vibrate only": "quiet", "Silent": "silent"',
         '"Звонок и вибрация": "full", "Только вибрация": "quiet", "Без звука": "silent"'),
        ('qsTr("Not paired")', 'qsTr("Не подключён")'),
        ('"Not paired"', '"Не подключён"'),
    ]:
        if old in ts:
            ts = ts.replace(old, new)
            changed += 1
    if changed:
        with open(tree_store, "w", encoding="utf-8") as f:
            f.write(ts)
        print(f"OK: wild-settings TreeStore.qml Russian summaries ({changed} replacements)")


def main():
    if len(sys.argv) < 2:
        print("Usage: patch-wild-ui-redesign.py <wildos-mobile-repo-root>")
        sys.exit(1)
    root = sys.argv[1]
    ui_dir = os.path.join(root, "packages", "wild-ui", "Ui")
    shell_qml_dir = os.path.join(root, "packages", "wild-shell", "qml")
    settings_qml_dir = os.path.join(root, "packages", "wild-settings", "qml")

    patch_wild_ui(ui_dir)
    patch_wild_shell(shell_qml_dir)
    patch_wild_settings(settings_qml_dir)
    print("ALL UI REDESIGN PATCHES APPLIED SUCCESSFULLY!")


if __name__ == "__main__":
    main()

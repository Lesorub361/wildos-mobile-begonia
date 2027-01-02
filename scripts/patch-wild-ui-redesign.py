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

    # 1f. AppIcon.qml: fix Qt6 Panfrost hidden-layer invisibility bug (which caused
    # icons dragged into empty dock slots to disappear!) by always rendering `art`
    # directly with a lightweight shadow Rectangle underneath instead of hiding `art`
    # behind a MultiEffect FBO, plus add a graceful fallback squircle tile.
    app_icon = os.path.join(ui_dir, "AppIcon.qml")
    replace_exact(
        app_icon,
        """    Item {
        id: art
        anchors.fill: parent
        visible: !icon.shadow
        layer.enabled: icon.shadow""",
        """    Rectangle {
        visible: icon.shadow && (icon.known || icon.tiled || icon.source.toString() !== "")
        x: 0
        y: Math.max(1, 2.5 * icon.size / 60)
        width: icon.width
        height: icon.height
        radius: icon.shape === "circle" ? width / 2 : width * 0.27
        color: Qt.rgba(0, 0, 0, 0.28)
    }

    Item {
        id: art
        anchors.fill: parent
        visible: true""",
        "wild-ui AppIcon.qml fix hidden-layer MultiEffect invisibility bug",
    )
    replace_exact(
        app_icon,
        """    MultiEffect {
        visible: icon.shadow
        source: art
        anchors.fill: art
        autoPaddingEnabled: true
        shadowEnabled: true
        shadowColor: "#000000"
        shadowOpacity: 0.22
        shadowBlur: 1
        blurMax: Math.max(1, Math.round(8 * icon.size / 60))
        shadowVerticalOffset: 3 * icon.size / 60
    }""",
        """    // Shadow rendered natively behind art above (immune to Qt6 FBO hidden-layer bug).""",
        "wild-ui AppIcon.qml remove buggy MultiEffect FBO shadow",
    )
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

    # 2b. Card.qml: Frosted glass surface with subtle 1px hairline border, top sheen & gentle accent tint
    write_qml(
        os.path.join(shell_qml_dir, "Card.qml"),
        """
import QtQuick
import WildShell

// Glassmorphic card surface with luminous border, soft top sheen & subtle accent harmony.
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
            GradientStop { position: 0.0; color: Theme.dark ? Qt.rgba(1, 1, 1, 0.075) : Qt.rgba(1, 1, 1, 0.50) }
            GradientStop { position: 0.42; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, Theme.dark ? 0.035 : 0.025) }
            GradientStop { position: 1.0; color: "transparent" }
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
                        font.pixelSize: Theme.u(44)
                        font.weight: Theme.weight(Font.Light)
                        font.letterSpacing: -0.03 * Theme.u(44)
                        font.features: { "tnum": 1 }
                        style: Text.Raised
                        styleColor: Qt.rgba(0, 0, 0, 0.48)
                    }

                    Rectangle {
                        anchors.verticalCenter: parent.verticalCenter
                        width: Theme.u(2)
                        height: Theme.u(36)
                        radius: 1
                        gradient: Gradient {
                            GradientStop { position: 0.0; color: Theme.accent }
                            GradientStop { position: 1.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.20) }
                        }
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
                            font.letterSpacing: 0.09 * Theme.u(11)
                            style: Text.Raised
                            styleColor: Qt.rgba(0, 0, 0, 0.48)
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
                                styleColor: Qt.rgba(0, 0, 0, 0.45)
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

                // Sleek frosted greeting chip on the right
                Rectangle {
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    height: Theme.u(28)
                    width: greetTxt.implicitWidth + Theme.u(18)
                    radius: height / 2
                    color: Qt.rgba(14 / 255, 18 / 255, 28 / 255, 0.56)
                    border.width: 1
                    border.color: Qt.rgba(1, 1, 1, 0.16)
                    Text {
                        id: greetTxt
                        anchors.centerIn: parent
                        text: Clock.greeting
                        color: Theme.wallText
                        opacity: 0.92
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(11)
                        font.weight: Theme.weight(Font.DemiBold)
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
        '        const d = fitDock(Defaults.dock(HomeLayout, Apps).map(id => id !== "" && Apps.installed(id) ? id : ""))',
        '        const d = fitDock(Defaults.dock(HomeLayout, Apps, cols).map(id => id !== "" && Apps.installed(id) ? id : ""))',
        "wild-shell Home.qml preserve all 5 dock slots in dense mode",
    )
    replace_exact(
        home_qml,
        """        // The dock: the same row on every page, Android's hotseat. Icons
        // only, as there.
        // Four buttons that stay, each showing whatever its cell holds: a
        // button rebuilt under a dragging finger would lose the drop.
        Repeater {""",
        """        // Floating 3D layered frosted-glass dock container pill behind the hotseat row.
        Item {
            id: dockPillWrap
            x: Theme.u(10)
            y: Theme.u(home.dockTop - 10)
            width: parent.width - Theme.u(20)
            height: Theme.u(home.dockH + 20)

            // Soft ambient drop shadow halo for floating 3D depth
            Rectangle {
                anchors.fill: parent
                anchors.topMargin: Theme.u(4)
                anchors.bottomMargin: -Theme.u(3)
                anchors.leftMargin: Theme.u(3)
                anchors.rightMargin: Theme.u(3)
                radius: Theme.u(30)
                color: Qt.rgba(0, 0, 0, 0.34)
            }

            Rectangle {
                id: dockPill
                anchors.fill: parent
                radius: Theme.u(29)
                color: Theme.dark ? Qt.rgba(14 / 255, 18 / 255, 29 / 255, 0.72) : Qt.rgba(1, 1, 1, 0.80)
                border.width: 1
                border.color: Theme.dark ? Qt.rgba(1, 1, 1, 0.20) : Qt.rgba(15 / 255, 17 / 255, 25 / 255, 0.12)
                clip: true

                // Top specular glass highlight
                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 1
                    radius: parent.radius - 1
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Theme.dark ? Qt.rgba(1, 1, 1, 0.11) : Qt.rgba(1, 1, 1, 0.55) }
                        GradientStop { position: 0.45; color: "transparent" }
                        GradientStop { position: 1.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, Theme.dark ? 0.09 : 0.06) }
                    }
                }
            }
        }

        // The dock: the same row on every page, Android's hotseat. Icons
        // only, as there.
        // Four buttons that stay, each showing whatever its cell holds: a
        // button rebuilt under a dragging finger would lose the drop.
        Repeater {""",
        "wild-shell Home.qml floating 3D frosted glass dock pill",
    )
    replace_exact(
        home_qml,
        """                appKey: cellKey
                opacity: cellKey === "" || ghost ? 0 : 1""",
        """                appKey: cellKey
                opacity: cellKey === "" || ghost ? 0 : 1""",
        "wild-shell Home.qml dock button keeps opacity-based ghosting for smooth drag",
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
            y: Theme.u(home.dotsY - 24)""",
        "wild-shell Home.qml edit hint cleanly above page dots and dock pill",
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

    color: Theme.dark ? Qt.rgba(9 / 255, 11 / 255, 18 / 255, 0.985) : Qt.rgba(244 / 255, 246 / 255, 251 / 255, 0.985)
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

    # 2m. AppButton.qml: hide stray RemoveBadge on empty dock slots + crisper labels on wallpaper
    app_btn = os.path.join(shell_qml_dir, "AppButton.qml")
    replace_exact(
        app_btn,
        '            visible: button.canRemove && !button.ghost',
        '            visible: button.canRemove && !button.ghost && button.appKey !== ""',
        "wild-shell AppButton.qml hide RemoveBadge on empty slots",
    )
    replace_exact(
        app_btn,
        """            font.weight: Theme.weight(Font.Medium)
            style: button.onWall ? Text.Raised : Text.Normal
            styleColor: Qt.rgba(0, 0, 0, 0.45)""",
        """            font.weight: Theme.weight(button.onWall ? Font.DemiBold : Font.Medium)
            style: button.onWall ? Text.Raised : Text.Normal
            styleColor: Qt.rgba(0, 0, 0, 0.68)""",
        "wild-shell AppButton.qml crisper wallpaper labels",
    )

    # 2m2. homedefaults.js: preserve all `size` dock slots (fixes 5th dock app vanishing in dense mode!)
    home_defaults = os.path.join(shell_qml_dir, "homedefaults.js")
    replace_exact(
        home_defaults,
        """function dock(layout, apps) {
    var cells = layout.dockSaved ? layout.dock.slice() : firstInstalled(DOCK, apps)
    while (cells.length < DOCK_SIZE) cells.push("")
    return cells.slice(0, DOCK_SIZE)
}""",
        """function dock(layout, apps, size) {
    var n = (size && size > 0) ? size : DOCK_SIZE
    var cells = layout.dockSaved ? layout.dock.slice() : firstInstalled(DOCK, apps)
    while (cells.length < n) cells.push("")
    return cells.slice(0, n)
}""",
        "wild-shell homedefaults.js preserve all dock slots for 5-col dense grid",
    )

    # 2m3. StatusBar.qml: Live network speed indicator next to the clock!
    # Reads net_bps from /run/begonia-sysmon/status.json (regular tmpfs file -> 100% reliable
    # with Qt6 XMLHttpRequest, unlike 0-byte /proc/net/dev).
    status_bar = os.path.join(shell_qml_dir, "StatusBar.qml")
    replace_exact(
        status_bar,
        """    Row {
        anchors.left: parent.left
        anchors.leftMargin: Theme.u(30)""",
        """    // Live network speed monitor (Wi-Fi + SIM ccmni0 + USB) from begonia-sysmon status.json.
    property string netSpeed: "0 КБ/с"
    function pollNetSpeed() {
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "file:///run/begonia-sysmon/status.json", true)
        xhr.onreadystatechange = function() {
            if (xhr.readyState === XMLHttpRequest.DONE && (xhr.status === 200 || xhr.status === 0)) {
                try {
                    var d = JSON.parse(xhr.responseText)
                    var bps = Number(d.net_bps || 0)
                    if (bps >= 1048576) bar.netSpeed = (bps / 1048576).toFixed(1) + " МБ/с"
                    else if (bps >= 10240) bar.netSpeed = Math.round(bps / 1024) + " КБ/с"
                    else if (bps >= 1024) bar.netSpeed = (bps / 1024).toFixed(1) + " КБ/с"
                    else if (bps >= 100) bar.netSpeed = Math.round(bps) + " Б/с"
                    else bar.netSpeed = "0 КБ/с"
                } catch (e) {}
            }
        }
        xhr.send()
    }
    Timer {
        interval: 1500
        running: Power.screenOn && !bar.locked && bar.showTime
        repeat: true
        triggeredOnStart: true
        onTriggered: bar.pollNetSpeed()
    }

    Row {
        anchors.left: parent.left
        anchors.leftMargin: Theme.u(20)""",
        "wild-shell StatusBar.qml live sysmon net speed poller",
    )
    with open(status_bar, "r", encoding="utf-8") as f:
        sb_src = f.read()
    locked_str = 'qsTr("Заблокировано")' if 'qsTr("Заблокировано")' in sb_src else 'qsTr("Locked")'
    replace_exact(
        status_bar,
        f"""        Text {{
            text: bar.locked ? {locked_str} : Clock.time
            visible: bar.locked || bar.showTime
            color: bar.ink
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(15)
            font.weight: Theme.weight(Font.DemiBold)
        }}""",
        f"""        Text {{
            text: bar.locked ? {locked_str} : Clock.time
            visible: bar.locked || bar.showTime
            color: bar.ink
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(15)
            font.weight: Theme.weight(Font.DemiBold)
        }}
        Rectangle {{
            visible: !bar.locked && bar.showTime && bar.netSpeed !== "" && !ScreenRecorder.recording
            anchors.verticalCenter: parent.verticalCenter
            height: Theme.u(18)
            width: speedTxt.implicitWidth + Theme.u(10)
            radius: height / 2
            color: Qt.rgba(bar.ink.r, bar.ink.g, bar.ink.b, 0.12)
            border.width: 1
            border.color: Qt.rgba(bar.ink.r, bar.ink.g, bar.ink.b, 0.16)
            Text {{
                id: speedTxt
                anchors.centerIn: parent
                text: bar.netSpeed
                color: bar.ink
                opacity: 0.92
                font.family: Theme.fontUi
                font.pixelSize: Theme.u(10.5)
                font.weight: Theme.weight(Font.DemiBold)
                font.features: {{ "tnum": 1 }}
            }}
        }}""",
        "wild-shell StatusBar.qml live internet speed pill next to clock",
    )

    # 2m4. HorizontalSlider.qml: sleek glass-bordered rounded-18 sliders + % badge
    slider_qml = os.path.join(shell_qml_dir, "HorizontalSlider.qml")
    replace_exact(
        slider_qml,
        """    Rectangle {
        anchors.fill: parent
        radius: Theme.u(12)
        color: Theme.panelTile
    }
    Rectangle {
        id: fill
        width: slider.width * Math.max(slider.minimum, slider.shown)
        height: parent.height
        color: Theme.accent
        topLeftRadius: Theme.u(12)
        bottomLeftRadius: Theme.u(12)
        // Square at the leading edge until it reaches the track's corner.
        readonly property real endRadius: Math.max(0, Theme.u(12) - (slider.width - width))
        topRightRadius: endRadius
        bottomRightRadius: endRadius
    }""",
        """    Rectangle {
        anchors.fill: parent
        radius: Theme.u(16)
        color: Theme.panelTile
        border.width: 1
        border.color: Theme.glassBorder
    }
    Rectangle {
        id: fill
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.margins: 1
        x: 1
        width: Math.max(Theme.u(42), (slider.width - 2) * Math.max(slider.minimum, slider.shown))
        color: Theme.accent
        radius: Theme.u(15)
    }
    Text {
        anchors.right: parent.right
        anchors.rightMargin: Theme.u(14)
        anchors.verticalCenter: parent.verticalCenter
        text: Math.round(slider.shown * 100) + "%"
        color: slider.shown > 0.85 ? "#13161b" : Theme.textSecondary
        font.family: Theme.fontUi
        font.pixelSize: Theme.u(12)
        font.weight: Theme.weight(Font.DemiBold)
        font.features: { "tnum": 1 }
    }""",
        "wild-shell HorizontalSlider.qml glass track + rounded accent fill + % readout",
    )

    # 2m5. LockScreen.qml: frosted glass notification cards & media pill
    lock_qml = os.path.join(shell_qml_dir, "LockScreen.qml")
    replace_exact(
        lock_qml,
        """                radius: Theme.u(22)
                color: "#1a1d23\"""",
        """                radius: Theme.u(22)
                color: Theme.wallCard
                border.width: 1
                border.color: Theme.glassBorder""",
        "wild-shell LockScreen.qml frosted glass count card",
        required=False,
    )
    replace_exact(
        lock_qml,
        """                        radius: Theme.u(22)
                        color: "#1a1d23\"""",
        """                        radius: Theme.u(22)
                        color: Theme.wallCard
                        border.width: 1
                        border.color: Theme.glassBorder""",
        "wild-shell LockScreen.qml frosted glass notification card",
        required=False,
    )

    # 2n. tiles.js: Russian Quick Settings tile labels
    tiles_js = os.path.join(shell_qml_dir, "tiles.js")
    write_qml(
        tiles_js,
        """
.pragma library

var TILES = {
    wifi: { label: "Wi-Fi", glyph: "M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M2 9a15 15 0 0 1 20 0M12 18.5a1 1 0 1 1 0 2a1 1 0 1 1 0 -2z" },
    bluetooth: { label: "Bluetooth", glyph: "M7 7l10 10-5 5V2l5 5L7 17" },
    quiet: { label: "Тишина", glyph: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" },
    torch: { label: "Фонарик", glyph: "M18 6c0 2-2 2-2 4v10a2 2 0 0 1-2 2h-4a2 2 0 0 1-2-2V10c0-2-2-2-2-4V2h12zM6 6h12" },
    camera: { label: "Камера", glyph: "M23 7l-7 5 7 5V7zM3 5h11a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-11a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2z" },
    mic: { label: "Микрофон", glyph: "M12 2h0a3 3 0 0 1 3 3v6a3 3 0 0 1 -3 3h-0a3 3 0 0 1 -3 -3v-6a3 3 0 0 1 3 -3zM5 10a7 7 0 0 0 14 0M12 17v4M8 21h8" },
    location: { label: "Геолокация", glyph: "M12 22s-7-6.1-7-12a7 7 0 0 1 14 0c0 5.9-7 12-7 12zM12 7.5a2.5 2.5 0 1 1 0 5a2.5 2.5 0 1 1 0 -5z" },
    hotspot: { label: "Точка доступа", glyph: "M12 10a2 2 0 1 1 0 4a2 2 0 1 1 0 -4zM16.2 7.8a6 6 0 0 1 0 8.4M7.8 16.2a6 6 0 0 1 0-8.4M19 5a10 10 0 0 1 0 14M5 19A10 10 0 0 1 5 5" },
    data: { label: "Мобильная сеть", glyph: "M7 20V8M3 12l4-4 4 4M17 4v12M13 12l4 4 4-4" },
    rotate: { label: "Поворот", glyph: "M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5M10 9h4a1 1 0 0 1 1 1v5a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-5a1 1 0 0 1 1 -1z" },
    airplane: { label: "В самолёте", glyph: "M10.5 21l1.5-1 1.5 1V17l7 2v-2l-7-4.5V5a1.5 1.5 0 0 0-3 0v7.5L3 17v2l7.5-2z" },
    cast: { label: "Трансляция", glyph: "M2 16.1A5 5 0 0 1 5.9 20M2 12.05A9 9 0 0 1 9.95 20M2 8V6a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-6M2 20h.01" },
    saver: { label: "Экономия", glyph: "M4 7h14a2 2 0 0 1 2 2v6a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-6a2 2 0 0 1 2 -2zM22 11v2M7 10v4M11 10v4" },
    night: { label: "Ночной свет", glyph: "M12 3v1M12 20v1M4.2 4.2l.7.7M19.1 19.1l.7.7M3 12h1M20 12h1M12 8a4 4 0 1 1 0 8a4 4 0 1 1 0 -8z" },
    record: { label: "Запись экрана", glyph: "M12 3a9 9 0 1 1 0 18a9 9 0 1 1 0 -18zM12 9a3 3 0 1 1 0 6a3 3 0 1 1 0 -6zM12 10.5a1.5 1.5 0 1 1 0 3a1.5 1.5 0 1 1 0 -3z" },
    scan: { label: "Сканер кода", glyph: "M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2M7 12h10" }
}

var PRIVACY = { camera: true, mic: true, location: true }

function label(id) { return TILES[id] ? TILES[id].label : id }
function glyph(id) { return TILES[id] ? TILES[id].glyph : "" }
function privacy(id) { return PRIVACY[id] === true }
""",
        "wild-shell tiles.js Russian quick-settings labels",
    )

    # 2o. Embed crisp SVG tile icons for htop, begonia-update, foot directly in wild-shell resources
    shell_pkg_dir = os.path.dirname(shell_qml_dir)
    icons_dir = os.path.join(shell_pkg_dir, "assets", "icons")
    os.makedirs(icons_dir, exist_ok=True)
    write_qml(
        os.path.join(icons_dir, "sysmon.svg"),
        """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#10B981"/><stop offset="100%" stop-color="#047857"/></linearGradient></defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <path d="M10 34h10l5-14 8 28 6-14h15" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
""",
        "wild-shell assets/icons/sysmon.svg",
    )
    write_qml(
        os.path.join(icons_dir, "begoniaupdate.svg"),
        """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#3B82F6"/><stop offset="100%" stop-color="#1D4ED8"/></linearGradient></defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <path d="M32 16v24M22 30l10 10 10-10M18 48h28" fill="none" stroke="#fff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
""",
        "wild-shell assets/icons/begoniaupdate.svg",
    )
    write_qml(
        os.path.join(icons_dir, "footterm.svg"),
        """
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#334155"/><stop offset="100%" stop-color="#0F172A"/></linearGradient></defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <path d="M18 24l10 8-10 8M32 42h14" fill="none" stroke="#38BDF8" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
""",
        "wild-shell assets/icons/footterm.svg",
    )
    apps_cpp = os.path.join(shell_pkg_dir, "src", "apps.cpp")
    replace_exact(
        apps_cpp,
        '    {"org.wildos.Maps", "maps"},\n};',
        '    {"org.wildos.Maps", "maps"},\n'
        '    {"htop", "sysmon"},\n'
        '    {"begonia-update", "begoniaupdate"},\n'
        '    {"foot", "footterm"},\n};',
        "wild-shell apps.cpp embedded icons for htop, begonia-update, foot",
    )
    shell_app_icon = os.path.join(shell_qml_dir, "AppIcon.qml")
    replace_exact(
        shell_app_icon,
        '        tiled: /[?&]tile$/.test(icon.source)',
        '        tiled: /[?&]tile$/.test(icon.source) || icon.key === "sysmon" || icon.key === "begoniaupdate" || icon.key === "footterm"',
        "wild-shell AppIcon.qml full-tile custom SVG icons",
    )

    # 2p. main.cpp: always default QT_IM_MODULES=wildos so Qt6 never falls back to generic
    # text-input-v3 (which popped up wild-keyboard over LockScreen PinPad!).
    main_cpp = os.path.join(shell_pkg_dir, "src", "main.cpp")
    replace_exact(
        main_cpp,
        '    qputenv("QML_XHR_ALLOW_FILE_READ", "1");\n    QGuiApplication app(argc, argv);',
        '    qputenv("QML_XHR_ALLOW_FILE_READ", "1");\n'
        '    if (!qEnvironmentVariableIsSet("QT_IM_MODULES")) qputenv("QT_IM_MODULES", "wildos");\n'
        '    QGuiApplication app(argc, argv);',
        "wild-shell main.cpp enforce QT_IM_MODULES=wildos",
    )

    # 2q. LockScreen.qml: strictly hide on-screen keyboard on lock/PIN pad & disable hidden passwordInput
    lock_qml = os.path.join(shell_qml_dir, "LockScreen.qml")
    replace_exact(
        lock_qml,
        """    function reset() {
        stage = "lock"
        dragY = 0
        entry.clear()""",
        """    function reset() {
        Keyboard.hide()
        Qt.inputMethod.hide()
        stage = "lock"
        dragY = 0
        entry.clear()""",
        "wild-shell LockScreen.qml hide keyboard on reset",
    )
    replace_exact(
        lock_qml,
        """        if (lock.lockType === "password") passwordInput.forceActiveFocus()
        else entry.forceActiveFocus()""",
        """        if (lock.lockType === "password") passwordInput.forceActiveFocus()
        else {
            Keyboard.hide()
            Qt.inputMethod.hide()
            entry.forceActiveFocus()
        }""",
        "wild-shell LockScreen.qml hide keyboard on PIN unlock",
    )
    replace_exact(
        lock_qml,
        """                focus: lock.stage === "pin" && lock.lockType === "password"
                enabled: !Auth.busy""",
        """                focus: lock.stage === "pin" && lock.lockType === "password"
                enabled: lock.lockType === "password" && !Auth.busy""",
        "wild-shell LockScreen.qml disable passwordInput when lockType is pin",
    )

    # 2r. QuickSettings C++: native ModemManager1 SIM PIN detection & async SendPin + Enable
    qs_h = os.path.join(shell_pkg_dir, "src", "quicksettings.h")
    replace_exact(
        qs_h,
        """    Q_PROPERTY(int signalLevel READ signalLevel NOTIFY changed)
    Q_PROPERTY(QString network READ network NOTIFY changed)
    Q_PROPERTY(bool noService READ noService NOTIFY changed)""",
        """    Q_PROPERTY(int signalLevel READ signalLevel NOTIFY changed)
    Q_PROPERTY(QString network READ network NOTIFY changed)
    Q_PROPERTY(bool noService READ noService NOTIFY changed)
    Q_PROPERTY(bool simPinRequired READ simPinRequired NOTIFY changed)
    Q_PROPERTY(int simPinRetries READ simPinRetries NOTIFY changed)
    Q_PROPERTY(bool simPinBusy READ simPinBusy NOTIFY simPinChanged)
    Q_PROPERTY(QString simPinError READ simPinError NOTIFY simPinChanged)""",
        "wild-shell quicksettings.h SIM PIN properties",
    )
    replace_exact(
        qs_h,
        """    int signalLevel() const { return m_signalLevel; }
    QString network() const { return m_network; }
    bool noService() const { return m_noService; }""",
        """    int signalLevel() const { return m_signalLevel; }
    QString network() const { return m_network; }
    bool noService() const { return m_noService; }
    bool simPinRequired() const { return m_simPinRequired; }
    int simPinRetries() const { return m_simPinRetries; }
    bool simPinBusy() const { return m_simPinBusy; }
    QString simPinError() const { return m_simPinError; }
    Q_INVOKABLE void unlockSimPin(const QString &pin);
    Q_INVOKABLE void clearSimPinError();""",
        "wild-shell quicksettings.h SIM PIN methods",
    )
    replace_exact(
        qs_h,
        """signals:
    void changed();
    void layoutChanged();""",
        """signals:
    void changed();
    void layoutChanged();
    void simPinChanged();
    void simPinSucceeded();
    void simPinFailed(const QString &error);""",
        "wild-shell quicksettings.h SIM PIN signals",
    )
    replace_exact(
        qs_h,
        """    void readModems();
    void readProfiles();

    bool m_airplane = false;
    bool m_hasAirplane = false;
    bool m_mobileData = false;
    bool m_hasModem = false;
    int m_signalLevel = 0;
    QString m_network;
    bool m_noService = true;""",
        """    void readModems();
    void enableModemsAfterUnlock();
    void readProfiles();

    bool m_airplane = false;
    bool m_hasAirplane = false;
    bool m_mobileData = false;
    bool m_hasModem = false;
    int m_signalLevel = 0;
    QString m_network;
    bool m_noService = true;
    bool m_simPinRequired = false;
    int m_simPinRetries = 3;
    bool m_simPinBusy = false;
    QString m_simPinError;
    QString m_simPath;""",
        "wild-shell quicksettings.h SIM PIN private fields",
    )

    qs_cpp = os.path.join(shell_pkg_dir, "src", "quicksettings.cpp")
    replace_exact(
        qs_cpp,
        """             bool any = false;
             int level = 0;
             QString network;
             bool noService = true;
             if (reply.type() == QDBusMessage::ReplyMessage && !reply.arguments().isEmpty()) {
                 const QDBusArgument arg = reply.arguments().first().value<QDBusArgument>();
                 QMap<QDBusObjectPath, QMap<QString, QVariantMap>> objects;
                 arg >> objects;
                 any = !objects.isEmpty();
                 if (any) {
                     const QVariantMap modem = objects.first().value("org.freedesktop.ModemManager1.Modem");
                     // MM_MODEM_STATE_REGISTERED and up have a network;
                     // below it (no SIM, failed, searching) there is none.
                     noService = modem.value("State").toInt() < 8;
                     if (!noService) {
                         uint percent = 0;
                         bool recent = false;
                         const QDBusArgument quality = modem.value("SignalQuality").value<QDBusArgument>();
                         quality.beginStructure();
                         quality >> percent >> recent;
                         quality.endStructure();
                         level = percent >= 70 ? 4 : percent >= 50 ? 3 : percent >= 30 ? 2 : percent >= 10 ? 1 : 0;
                         const uint tech = modem.value("AccessTechnologies").toUInt();
                         network = (tech & (1u << 15)) ? "5G"
                                 : (tech & ((1u << 14) | (1u << 16) | (1u << 17))) ? "LTE"
                                 : (tech & (0xfu << 6)) ? "H+"
                                 : (tech & (1u << 5)) ? "3G"
                                 : (tech & (1u << 4)) ? "E"
                                 : (tech & ((1u << 1) | (1u << 2) | (1u << 3))) ? "G" : "";
                     }
                 }
             }
             if (any != m_hasModem || level != m_signalLevel || network != m_network || noService != m_noService) {
                 m_hasModem = any;
                 m_signalLevel = level;
                 m_network = network;
                 m_noService = noService;
                 emit changed();
             }""",
        """             bool any = false;
             int level = 0;
             QString network;
             bool noService = true;
             bool simPinReq = false;
             int simRetries = 3;
             QString simPath;
             if (reply.type() == QDBusMessage::ReplyMessage && !reply.arguments().isEmpty()) {
                 const QDBusArgument arg = reply.arguments().first().value<QDBusArgument>();
                 QMap<QDBusObjectPath, QMap<QString, QVariantMap>> objects;
                 arg >> objects;
                 any = !objects.isEmpty();
                 if (any) {
                     const QVariantMap modem = objects.first().value("org.freedesktop.ModemManager1.Modem");
                     const int mstate = modem.value("State").toInt();
                     const uint unlockReq = modem.value("UnlockRequired").toUInt();
                     const QString sp = modem.value("Sim").value<QDBusObjectPath>().path();
                     // MediaTek generic MM plugin leaves UnlockRequired==0 (UNKNOWN) while State==2 (LOCKED)
                     if (!sp.isEmpty() && sp != "/" && (unlockReq == 2u || (mstate == 2 && unlockReq == 0u))) {
                         simPinReq = true;
                         simPath = sp;
                         const QVariant rv = modem.value("UnlockRetries");
                         if (rv.canConvert<QDBusArgument>()) {
                             const QDBusArgument rarg = rv.value<QDBusArgument>();
                             rarg.beginMap();
                             while (!rarg.atEnd()) {
                                 uint k = 0, v = 0;
                                 rarg.beginMapEntry();
                                 rarg >> k >> v;
                                 rarg.endMapEntry();
                                 if (k == 2u) {
                                     simRetries = int(v);
                                 }
                             }
                             rarg.endMap();
                         }
                     }
                     // MM_MODEM_STATE_REGISTERED and up have a network;
                     // below it (no SIM, failed, searching) there is none.
                     noService = modem.value("State").toInt() < 8;
                     if (!noService) {
                         uint percent = 0;
                         bool recent = false;
                         const QDBusArgument quality = modem.value("SignalQuality").value<QDBusArgument>();
                         quality.beginStructure();
                         quality >> percent >> recent;
                         quality.endStructure();
                         level = percent >= 70 ? 4 : percent >= 50 ? 3 : percent >= 30 ? 2 : percent >= 10 ? 1 : 0;
                         const uint tech = modem.value("AccessTechnologies").toUInt();
                         network = (tech & (1u << 15)) ? "5G"
                                 : (tech & ((1u << 14) | (1u << 16) | (1u << 17))) ? "LTE"
                                 : (tech & (0xfu << 6)) ? "H+"
                                 : (tech & (1u << 5)) ? "3G"
                                 : (tech & (1u << 4)) ? "E"
                                 : (tech & ((1u << 1) | (1u << 2) | (1u << 3))) ? "G" : "";
                     }
                 }
             }
             m_simPath = simPath;
             if (any != m_hasModem || level != m_signalLevel || network != m_network || noService != m_noService
                 || simPinReq != m_simPinRequired || simRetries != m_simPinRetries) {
                 m_hasModem = any;
                 m_signalLevel = level;
                 m_network = network;
                 m_noService = noService;
                 m_simPinRequired = simPinReq;
                 m_simPinRetries = simRetries;
                 if (!simPinReq && !m_simPinError.isEmpty()) {
                     m_simPinError.clear();
                     emit simPinChanged();
                 }
                 emit changed();
             }""",
        "wild-shell quicksettings.cpp detect SIM PIN lock & retries",
    )
    replace_exact(
        qs_cpp,
        """void QuickSettings::modemsChanged()
{
    readModems();
}""",
        """void QuickSettings::modemsChanged()
{
    readModems();
}

void QuickSettings::clearSimPinError()
{
    if (!m_simPinError.isEmpty()) {
        m_simPinError.clear();
        emit simPinChanged();
    }
}

void QuickSettings::enableModemsAfterUnlock()
{
    call(QDBusConnection::systemBus(), MM, MM_PATH, "org.freedesktop.DBus.ObjectManager",
         "GetManagedObjects", {}, this, [this](const QDBusMessage &reply) {
             if (reply.type() == QDBusMessage::ReplyMessage && !reply.arguments().isEmpty()) {
                 const QDBusArgument arg = reply.arguments().first().value<QDBusArgument>();
                 QMap<QDBusObjectPath, QMap<QString, QVariantMap>> objects;
                 arg >> objects;
                 for (auto it = objects.cbegin(); it != objects.cend(); ++it) {
                     const QVariantMap m = it.value().value("org.freedesktop.ModemManager1.Modem");
                     if (!m.isEmpty() && m.value("State").toInt() < 6) {
                         call(QDBusConnection::systemBus(), MM, it.key().path(),
                              "org.freedesktop.ModemManager1.Modem", "Enable", {true},
                              this, [this](const QDBusMessage &) { readModems(); }, false, 15000);
                     }
                 }
             }
             readModems();
         }, false);
}

void QuickSettings::unlockSimPin(const QString &pin)
{
    const QString clean = pin.trimmed();
    if (m_simPinBusy || clean.size() < 4 || m_simPath.isEmpty()) {
        return;
    }
    m_simPinBusy = true;
    m_simPinError.clear();
    emit simPinChanged();
    call(QDBusConnection::systemBus(), MM, m_simPath,
         "org.freedesktop.ModemManager1.Sim", "SendPin", {clean},
         this, [this](const QDBusMessage &reply) {
             m_simPinBusy = false;
             if (reply.type() == QDBusMessage::ReplyMessage) {
                 m_simPinError.clear();
                 m_simPinRequired = false;
                 emit simPinChanged();
                 emit simPinSucceeded();
                 emit changed();
                 QTimer::singleShot(1800, this, &QuickSettings::enableModemsAfterUnlock);
                 QTimer::singleShot(4500, this, &QuickSettings::enableModemsAfterUnlock);
             } else {
                 const QString err = reply.errorName() + " " + reply.errorMessage();
                 if (err.contains("IncorrectPassword", Qt::CaseInsensitive)
                     || err.contains("incorrect", Qt::CaseInsensitive)) {
                     m_simPinError = QStringLiteral("Неверный PIN-код");
                 } else if (err.contains("SimPuk", Qt::CaseInsensitive)) {
                     m_simPinError = QStringLiteral("SIM заблокирована — нужен PUK");
                 } else {
                     m_simPinError = QStringLiteral("Ошибка разблокировки SIM");
                 }
                 emit simPinChanged();
                 emit simPinFailed(m_simPinError);
                 QTimer::singleShot(350, this, &QuickSettings::readModems);
             }
         }, false, 20000);
}""",
        "wild-shell quicksettings.cpp async SIM SendPin & Enable",
    )

    # 2s. SimPinOverlay.qml: Native flagship Obsidian Glass SIM PIN pad inside wild-shell!
    write_qml(
        os.path.join(shell_qml_dir, "SimPinOverlay.qml"),
        """
import QtQuick
import WildShell
import WildShell.Backend

// Native full-screen SIM PIN unlock overlay in Midnight Obsidian Glass.
// Zero TextInput -> on-screen keyboard NEVER pops up over the numeric keypad!
Item {
    id: overlay
    signal dismissed()

    property string pin: ""
    property bool busy: QuickSettings.simPinBusy
    property string errorMsg: QuickSettings.simPinError
    readonly property int dotCount: Math.max(4, Math.min(8, pin.length))
    readonly property var keyOrder: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "del", "0", "enter"]

    function clear() {
        pin = ""
        QuickSettings.clearSimPinError()
    }
    function press(d) {
        if (busy || pin.length >= 8) return
        QuickSettings.clearSimPinError()
        pin += d
    }
    function back() {
        if (busy || pin.length === 0) return
        pin = pin.slice(0, -1)
    }
    function submit() {
        if (busy || pin.length < 4) return
        QuickSettings.unlockSimPin(pin)
    }

    onVisibleChanged: {
        if (visible) {
            Keyboard.hide()
            Qt.inputMethod.hide()
            clear()
        }
    }

    Connections {
        target: QuickSettings
        function onSimPinSucceeded() {
            Haptics.success()
            flash.restart()
        }
        function onSimPinFailed(err) {
            Haptics.error()
            shakeAnim.restart()
        }
    }

    // Deep obsidian backdrop
    Rectangle {
        anchors.fill: parent
        color: "#080b12"
    }

    // Subtle top ambient accent glow
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: Theme.u(280)
        gradient: Gradient {
            GradientStop { position: 0.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.16) }
            GradientStop { position: 0.6; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.04) }
            GradientStop { position: 1.0; color: "transparent" }
        }
    }

    StatusBar {
        anchors.left: parent.left
        anchors.right: parent.right
        ink: Theme.wallText
    }

    // Header: SIM icon squircle + title + retries/error pill
    Column {
        id: headerCol
        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.u(78)
        width: parent.width - Theme.u(48)
        spacing: Theme.u(10)

        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Theme.u(54)
            height: width
            radius: Theme.u(18)
            color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.16)
            border.width: 1
            border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.36)

            Glyph {
                anchors.centerIn: parent
                size: Theme.u(26)
                strokeWidth: 2.0
                color: Theme.accent
                // Crisp SIM card outline + contact pins
                path: "M6 3h8l4 4v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM8 11h8v7H8zM12 11v7M8 14.5h8"
            }
        }

        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "PIN-код SIM-карты"
            color: Theme.wallText
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(22)
            font.weight: Theme.weight(Font.DemiBold)
            font.letterSpacing: -0.015 * Theme.u(22)
        }

        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            height: Theme.u(28)
            width: Math.min(parent.width, subTxt.implicitWidth + Theme.u(24))
            radius: height / 2
            color: overlay.errorMsg !== ""
                ? Qt.rgba(255 / 255, 110 / 255, 104 / 255, 0.16)
                : overlay.busy
                    ? Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.16)
                    : Qt.rgba(1, 1, 1, 0.08)
            border.width: 1
            border.color: overlay.errorMsg !== ""
                ? Qt.rgba(255 / 255, 130 / 255, 124 / 255, 0.36)
                : Qt.rgba(1, 1, 1, 0.12)

            Text {
                id: subTxt
                anchors.centerIn: parent
                text: overlay.busy ? "Проверка PIN-кода..."
                    : overlay.errorMsg !== "" ? (overlay.errorMsg + " · попыток: " + QuickSettings.simPinRetries)
                    : ("Осталось попыток: " + QuickSettings.simPinRetries)
                color: overlay.errorMsg !== "" ? "#ff9b95"
                    : overlay.busy ? Theme.accent
                    : Qt.rgba(1, 1, 1, 0.78)
                font.family: Theme.fontUi
                font.pixelSize: Theme.u(12.5)
                font.weight: Theme.weight(Font.Medium)
            }
        }
    }

    // Dynamic 4-8 PIN dots with spring pop-in & shake on wrong PIN
    Row {
        id: dots
        anchors.horizontalCenter: parent.horizontalCenter
        y: Theme.u(222)
        spacing: Theme.u(18)
        transform: Translate { id: shakeX }

        Repeater {
            model: overlay.dotCount
            Item {
                id: dot
                required property int index
                readonly property bool filled: index < overlay.pin.length
                width: Theme.u(13)
                height: width

                Rectangle {
                    anchors.fill: parent
                    radius: width / 2
                    color: "transparent"
                    border.width: Math.max(1, Theme.u(1.6))
                    border.color: overlay.errorMsg !== "" ? Qt.rgba(1, 0.55, 0.52, 0.75) : Qt.rgba(1, 1, 1, 0.48)
                    opacity: 1 - dotFill.opacity
                }
                Rectangle {
                    id: dotFill
                    anchors.fill: parent
                    radius: width / 2
                    color: flash.running ? flashColour.value : "#ffffff"
                    scale: dotGrow.value
                    opacity: dot.filled ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: Motion.effectsFastMs; easing.type: Motion.effectsEasing } }
                }
                Spring {
                    id: dotGrow
                    token: Motion.spatialFast
                    precision: 0.002
                    to: 1
                }
                onFilledChanged: {
                    if (filled) {
                        dotGrow.jump(0)
                        dotGrow.release(1, 34)
                    } else {
                        dotGrow.release(0.6)
                    }
                }
            }
        }
    }

    QtObject { id: flashColour; property color value: "#ffffff" }
    SequentialAnimation {
        id: flash
        ColorAnimation { target: flashColour; property: "value"; from: "#ffffff"; to: Theme.accent; duration: Motion.effectsFastMs }
        ColorAnimation { target: flashColour; property: "value"; to: "#ffffff"; duration: Motion.effectsDefaultMs }
    }
    SequentialAnimation {
        id: shakeAnim
        NumberAnimation { target: shakeX; property: "x"; to: Theme.u(11); duration: 50; easing.type: Easing.OutSine }
        NumberAnimation { target: shakeX; property: "x"; to: -Theme.u(9); duration: 70; easing.type: Easing.InOutSine }
        NumberAnimation { target: shakeX; property: "x"; to: Theme.u(7); duration: 70; easing.type: Easing.InOutSine }
        NumberAnimation { target: shakeX; property: "x"; to: -Theme.u(4); duration: 65; easing.type: Easing.InOutSine }
        NumberAnimation { target: shakeX; property: "x"; to: 0; duration: 70; easing.type: Easing.InSine }
        PauseAnimation { duration: 90 }
        ScriptAction { script: overlay.pin = "" }
    }

    // 3 x 4 Glass numeric keypad (identical tactile language to LockScreen PinPad)
    Grid {
        id: keys
        anchors.top: dots.bottom
        anchors.topMargin: Theme.u(34)
        anchors.horizontalCenter: parent.horizontalCenter
        columns: 3
        rowSpacing: Theme.u(14)

        Repeater {
            model: overlay.keyOrder
            Item {
                id: cell
                required property string modelData
                readonly property bool digit: modelData !== "enter" && modelData !== "del"
                width: Theme.u(302 / 3)
                height: Theme.u(76)

                Item {
                    id: key
                    visible: cell.digit
                    anchors.centerIn: parent
                    width: Theme.u(76)
                    height: width
                    scale: press.value
                    property real lit: 0

                    Rectangle {
                        id: ring
                        anchors.centerIn: parent
                        width: parent.width + 2 * ringSize
                        height: width
                        radius: Theme.cornerFor(width)
                        color: "transparent"
                        border.width: Theme.u(2)
                        border.color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, 0.55 * ringFade)
                        property real ringSize: 0
                        property real ringFade: 0
                    }
                    Rectangle {
                        anchors.fill: parent
                        radius: Theme.cornerFor(width)
                        color: Qt.rgba(1, 1, 1, 0.09 + 0.45 * key.lit)
                        border.width: 1
                        border.color: Qt.rgba(1, 1, 1, 0.14 + 0.30 * key.lit)
                    }
                    Text {
                        anchors.centerIn: parent
                        text: cell.modelData
                        color: Qt.tint(Theme.wallText, Qt.rgba(16 / 255, 20 / 255, 28 / 255, key.lit))
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(28)
                        font.weight: Theme.weight(Font.Light)
                    }
                    Spring {
                        id: press
                        token: Motion.spatialFast
                        precision: 0.001
                        to: digitTap.pressed ? 0.92 : 1
                    }
                    ParallelAnimation {
                        id: hit
                        NumberAnimation { target: key; property: "lit"; from: 1; to: 0; duration: 420; easing.type: Easing.OutCubic }
                        NumberAnimation { target: ring; property: "ringSize"; from: 0; to: Theme.u(15); duration: 420; easing.type: Easing.OutCubic }
                        NumberAnimation { target: ring; property: "ringFade"; from: 1; to: 0; duration: 420; easing.type: Easing.OutQuad }
                    }
                    Connections {
                        target: digitTap
                        function onPressedChanged() {
                            if (digitTap.pressed) {
                                hit.stop()
                                key.lit = 1
                            } else {
                                hit.restart()
                            }
                        }
                    }
                }

                // Confirm button (->), lights up once 4+ digits are entered
                Rectangle {
                    visible: cell.modelData === "enter"
                    anchors.centerIn: parent
                    width: Theme.u(76)
                    height: width
                    radius: Theme.cornerFor(width)
                    color: Theme.accent
                    opacity: overlay.pin.length >= 4 && !overlay.busy ? 1.0 : 0.36
                    Behavior on opacity { NumberAnimation { duration: 150 } }
                    scale: enterPress.value
                    Spring {
                        id: enterPress
                        token: Motion.spatialFast
                        precision: 0.001
                        to: enterTap.pressed ? 0.92 : 1
                    }
                    Glyph {
                        anchors.centerIn: parent
                        path: "M5 12h14M13 6l6 6-6 6"
                        size: Theme.u(28)
                        color: Theme.accentInk
                    }
                }
                TapHandler {
                    id: enterTap
                    enabled: cell.modelData === "enter" && !overlay.busy && overlay.pin.length >= 4
                    onPressedChanged: if (pressed) Haptics.tick()
                    onTapped: overlay.submit()
                }
                TapHandler {
                    id: digitTap
                    enabled: cell.digit && !overlay.busy
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onPressedChanged: if (pressed) Haptics.tick()
                    onTapped: overlay.press(cell.modelData)
                }

                // Backspace key
                Rectangle {
                    visible: cell.modelData === "del"
                    anchors.centerIn: parent
                    width: Theme.u(76)
                    height: width
                    radius: Theme.cornerFor(width)
                    color: delTap.pressed ? Qt.rgba(1, 1, 1, 0.14) : "transparent"
                    Glyph {
                        anchors.centerIn: parent
                        path: Glyphs.backspace
                        size: Theme.u(26)
                        color: Theme.wallText
                        opacity: overlay.pin.length > 0 ? 0.92 : 0.35
                    }
                }
                TapHandler {
                    id: delTap
                    enabled: cell.modelData === "del" && !overlay.busy
                    longPressThreshold: 0.4
                    onPressedChanged: if (pressed && overlay.pin.length > 0) Haptics.tick()
                    onTapped: overlay.back()
                    onLongPressed: overlay.pin = ""
                }
            }
        }
    }

    // Bottom glass pill: Skip
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.u(36)
        height: Theme.u(42)
        width: skipTxt.implicitWidth + Theme.u(44)
        radius: height / 2
        color: skipTap.pressed ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(1, 1, 1, 0.08)
        border.width: 1
        border.color: Qt.rgba(1, 1, 1, 0.14)

        Text {
            id: skipTxt
            anchors.centerIn: parent
            text: "Пропустить"
            color: Qt.rgba(1, 1, 1, 0.85)
            font.family: Theme.fontUi
            font.pixelSize: Theme.u(14.5)
            font.weight: Theme.weight(Font.Medium)
        }
        TapHandler {
            id: skipTap
            onTapped: {
                Haptics.tick()
                overlay.dismissed()
            }
        }
    }
}
""",
        "wild-shell SimPinOverlay.qml native Obsidian Glass SIM PIN pad",
    )

    # 2t. Main.qml: hide keyboard when locking + mount native simPinWindow overlay
    main_qml = os.path.join(shell_qml_dir, "Main.qml")
    replace_exact(
        main_qml,
        """            if (root.locked) {
                lockScreen.reset()
                lockWindow.visible = true""",
        """            if (root.locked) {
                Keyboard.hide()
                lockScreen.reset()
                lockWindow.visible = true""",
        "wild-shell Main.qml hide keyboard on lock",
    )
    replace_exact(
        main_qml,
        """    // The dim before the screen goes off (behaviour spec: 30% over 400 ms,""",
        """    property bool simPinDismissed: false
    property Connections simPinWatch: Connections {
        target: QuickSettings
        function onChanged() {
            if (!QuickSettings.simPinRequired) root.simPinDismissed = false
        }
    }
    property Window simPinWindow: Window {
        id: simPinWindow
        visible: !root.locked && !lockWindow.visible && QuickSettings.simPinRequired && !root.simPinDismissed
        color: "#080b12"
        title: "wild-shell sim pin"
        LayerShell.Window.scope: "wild-sim-pin"
        LayerShell.Window.layer: LayerShell.Window.LayerOverlay
        LayerShell.Window.anchors: LayerShell.Window.AnchorTop | LayerShell.Window.AnchorBottom
                                   | LayerShell.Window.AnchorLeft | LayerShell.Window.AnchorRight
        LayerShell.Window.exclusionZone: -1
        LayerShell.Window.keyboardInteractivity: LayerShell.Window.KeyboardInteractivityNone
        onVisibleChanged: if (visible) Keyboard.hide()

        SimPinOverlay {
            anchors.fill: parent
            onDismissed: root.simPinDismissed = true
        }
    }

    // The dim before the screen goes off (behaviour spec: 30% over 400 ms,""",
        "wild-shell Main.qml mount native SimPinOverlay window",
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

    # 3d. link.cpp & apps.cpp: translate remaining C++ backend strings to Russian
    settings_pkg_dir = os.path.dirname(settings_qml_dir)
    link_cpp = os.path.join(settings_pkg_dir, "src", "link.cpp")
    if os.path.isfile(link_cpp):
        replace_exact(
            link_cpp,
            'return tr("Not paired");',
            'return QStringLiteral("Не подключён");',
            "wild-settings link.cpp Russian Not paired",
            required=False,
        )
    apps_settings_cpp = os.path.join(settings_pkg_dir, "src", "apps.cpp")
    if os.path.isfile(apps_settings_cpp):
        with open(apps_settings_cpp, "r", encoding="utf-8") as f:
            asrc = f.read()
        acount = 0
        for old, new in [
            ('tr("Part of Wild OS")', 'QStringLiteral("Компонент Wild OS")'),
            ('tr("Installed locally")', 'QStringLiteral("Установлено локально")'),
            ('tr("From Debian")', 'QStringLiteral("Из Debian")'),
            ('tr("Made for Wild OS")', 'QStringLiteral("Для Wild OS")'),
            ('tr("From Flathub")', 'QStringLiteral("Из Flathub")'),
            ('tr("All your files")', 'QStringLiteral("Все файлы")'),
            ('tr("Some folders")', 'QStringLiteral("Выбранные папки")'),
            ('tr("Only what you pick")', 'QStringLiteral("Только выбранные")'),
            ('tr("Not asked for")', 'QStringLiteral("Не запрашивается")'),
            ('tr("Files")', 'QStringLiteral("Файлы")'),
            ('tr("Internet")', 'QStringLiteral("Интернет")'),
            ('tr("Camera")', 'QStringLiteral("Камера")'),
            ('tr("Microphone")', 'QStringLiteral("Микрофон")'),
            ('tr("Location")', 'QStringLiteral("Геолокация")'),
            ('tr("Contacts")', 'QStringLiteral("Контакты")'),
            ('tr("Allowed")', 'QStringLiteral("Разрешено")'),
            ('tr("Off")', 'QStringLiteral("Выкл")'),
        ]:
            if old in asrc:
                asrc = asrc.replace(old, new)
                acount += 1
        if acount:
            with open(apps_settings_cpp, "w", encoding="utf-8") as f:
                f.write(asrc)
            print(f"OK: wild-settings apps.cpp Russian AppInfo strings ({acount} replacements)")

    # 3e. AboutPage.qml: Complete flagship redesign with Redmi Note 8 Pro hero card,
    # accurate GitHub release version, live hardware & cellular specs, colored badges, 100% Russian.
    git_ver = os.environ.get("BEGONIA_GIT_VERSION", "v0.1.0-alpha-124").strip() or "v0.1.0-alpha-124"
    git_build = os.environ.get("BEGONIA_BUILD_ID", git_ver).strip() or git_ver
    about_src = """
import QtQuick
import Wild.Ui
import WildSettings.Backend

Page {
    id: page
    title: qsTr("О телефоне")

    readonly property bool emulator: /QEMU|KVM|Virtual|Bochs|Standard PC/i.test(Device.model)
    readonly property bool isBegonia: /MT6785|begonia/i.test(Device.model) || /begonia/i.test(Sys.readFile("/etc/hostname"))
    readonly property string prettyModel: page.emulator ? "Эмулятор"
        : page.isBegonia ? "Redmi Note 8 Pro"
        : (Device.model.length > 0 ? Device.model : "Неизвестно")
    readonly property string osName: Sys.osRelease("NAME") || "Wild OS Mobile"
    readonly property string bakedVersion: "__BEGONIA_GIT_VERSION__"
    readonly property string bakedBuild: "__BEGONIA_BUILD_ID__"
    readonly property string osVersion: {
        const bv = Sys.osRelease("BEGONIA_VERSION")
        if (bv && bv.length > 0) return bv
        const iv = Sys.osRelease("IMAGE_VERSION")
        if (iv && iv.indexOf("alpha") >= 0) return iv
        return bakedVersion
    }
    readonly property string build: {
        const bid = Sys.osRelease("BEGONIA_BUILD_ID")
        if (bid && bid.length > 0) return bid
        return bakedBuild
    }
    readonly property string ramText: {
        const raw = Sys.readFile("/proc/meminfo") || ""
        const m = /MemTotal:\\s+(\\d+)\\s+kB/.exec(raw)
        if (!m) return "6 ГБ"
        const kb = parseInt(m[1], 10)
        const gb = Math.round(kb / 1048576)
        return (gb > 0 ? gb : (kb / 1048576).toFixed(1)) + " ГБ"
    }
    readonly property string cellularText: {
        if (!Mobile.present) return "Модем не найден"
        if (!Mobile.simPresent) return "Нет SIM-карты"
        if (Mobile.lock === "pin") return "Требуется PIN SIM"
        if (Mobile.lock === "puk") return "Требуется PUK SIM"
        const op = Mobile.operatorName || "Поиск сети..."
        const nt = Mobile.networkType ? (" · " + Mobile.networkType) : ""
        return op + nt
    }

    component Fact: ListRow {
        iconStyle: "circle"
        titleWeight: 500
        chevron: false
        interactive: false
        minHeight: 60
        verticalPadding: 10
    }

    Gap { size: 12 }

    // Hero Device Card
    Rectangle {
        x: Theme.u(16)
        width: page.width - Theme.u(32)
        height: heroCol.height + Theme.u(32)
        radius: Theme.u(24)
        color: Theme.card
        border.width: 1
        border.color: Theme.accentBorder
        clip: true

        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: Qt.rgba(Theme.accent.r, Theme.accent.g, Theme.accent.b, Theme.dark ? 0.16 : 0.12) }
                GradientStop { position: 0.65; color: "transparent" }
            }
        }

        Column {
            id: heroCol
            x: Theme.u(18)
            y: Theme.u(16)
            width: parent.width - Theme.u(36)
            spacing: Theme.u(12)

            Row {
                width: parent.width
                spacing: Theme.u(14)

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.u(54)
                    height: width
                    radius: Theme.u(16)
                    border.width: 1
                    border.color: Qt.rgba(1, 1, 1, 0.24)
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Qt.lighter(Theme.accent, 1.12) }
                        GradientStop { position: 1.0; color: Qt.darker(Theme.accent, 1.25) }
                    }
                    Icon {
                        anchors.centerIn: parent
                        name: "phone"
                        size: 26
                        strokeWidth: 2.0
                        color: Theme.accentInk
                    }
                }

                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - Theme.u(68)
                    spacing: Theme.u(3)

                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: page.prettyModel
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.fs(21)
                        font.weight: Theme.weight(Font.Bold)
                        font.letterSpacing: -0.015 * Theme.fs(21)
                    }
                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: page.isBegonia ? "Xiaomi · begonia · MediaTek Helio G90T" : Device.model
                        color: Theme.textSecondary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.fs(13)
                    }
                }
            }

            Flow {
                width: parent.width
                spacing: Theme.u(8)

                Rectangle {
                    height: Theme.u(26)
                    width: osChip.implicitWidth + Theme.u(16)
                    radius: height / 2
                    color: Theme.accentSoft
                    border.width: 1
                    border.color: Theme.accentBorder
                    Text {
                        id: osChip
                        anchors.centerIn: parent
                        text: page.osName + " " + page.osVersion
                        color: Theme.accentText
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.fs(12)
                        font.weight: Theme.weight(Font.DemiBold)
                    }
                }
                Rectangle {
                    height: Theme.u(26)
                    width: kernChip.implicitWidth + Theme.u(16)
                    radius: height / 2
                    color: Theme.controlFill
                    border.width: 1
                    border.color: Theme.cardBorder
                    Text {
                        id: kernChip
                        anchors.centerIn: parent
                        text: "Linux " + Device.kernel
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.fs(12)
                        font.weight: Theme.weight(Font.DemiBold)
                    }
                }
            }
        }
    }

    Gap { size: 18 }

    Text {
        x: Theme.u(22)
        text: "ЖЕЛЕЗО"
        color: Theme.textSecondary
        font.family: Theme.fontUi
        font.pixelSize: Theme.fs(11)
        font.weight: Theme.weight(Font.Bold)
        font.letterSpacing: 0.08 * Theme.fs(11)
    }
    Gap { size: 8 }

    Group {
        Fact {
            objectName: "about-model"
            icon: "phone"
            badgeColor: "#2563EB"
            title: "Модель"
            value: page.isBegonia ? "Redmi Note 8 Pro (begonia)" : page.prettyModel
        }
        Fact {
            visible: page.isBegonia
            icon: "desktop"
            badgeColor: "#7C3AED"
            title: "Процессор"
            value: "Helio G90T (MT6785)"
        }
        Fact {
            visible: page.isBegonia
            icon: "sun"
            badgeColor: "#D97706"
            title: "Графика (GPU)"
            value: "Mali-G76 MC4"
        }
        Fact {
            icon: "storage"
            badgeColor: "#059669"
            title: "Оперативная память"
            value: page.ramText
        }
        Fact {
            visible: page.isBegonia
            icon: "apps"
            badgeColor: "#0891B2"
            title: "Дисплей"
            value: "1080 × 2340 · FHD+"
        }
    }

    Gap { size: 18 }

    Text {
        x: Theme.u(22)
        text: "СИСТЕМА И СВЯЗЬ"
        color: Theme.textSecondary
        font.family: Theme.fontUi
        font.pixelSize: Theme.fs(11)
        font.weight: Theme.weight(Font.Bold)
        font.letterSpacing: 0.08 * Theme.fs(11)
    }
    Gap { size: 8 }

    Group {
        Fact {
            objectName: "about-version"
            icon: "info"
            badgeColor: "#3B82F6"
            title: page.osName
            value: page.osVersion
        }
        Fact {
            icon: "download"
            badgeColor: "#6366F1"
            title: "Сборка"
            value: page.build
        }
        Fact {
            icon: "settings"
            badgeColor: "#475569"
            title: "Ядро Linux"
            value: Device.kernel
        }
        Fact {
            icon: "network"
            badgeColor: "#10B981"
            title: "Мобильная сеть"
            value: page.cellularText
        }
        Fact {
            icon: "lock"
            badgeColor: "#F59E0B"
            title: "Шифрование хранилища"
            value: Device.encrypted ? "Вкл" : "Выкл"
        }
        Fact {
            icon: "shield"
            badgeColor: "#0D9488"
            title: "Статус поддержки"
            value: page.emulator ? "Отладка" : "Экспериментальная"
        }
    }

    Gap { size: 18 }

    Text {
        x: Theme.u(22)
        text: "ДОПОЛНИТЕЛЬНО"
        color: Theme.textSecondary
        font.family: Theme.fontUi
        font.pixelSize: Theme.fs(11)
        font.weight: Theme.weight(Font.Bold)
        font.letterSpacing: 0.08 * Theme.fs(11)
    }
    Gap { size: 8 }

    Group {
        ListRow {
            iconStyle: "circle"; icon: "folder"; badgeColor: "#64748B"; titleWeight: 500
            objectName: "about-legal"
            title: "Правовая информация"
            onClicked: page.pageStack.push(Qt.resolvedUrl("LegalPage.qml"))
        }
        ListRow {
            iconStyle: "circle"; icon: "shield"; badgeColor: "#2563EB"; titleWeight: 500
            title: "От чего защищает Wild OS"
            onClicked: page.pageStack.push(Qt.resolvedUrl("ProtectionInfoPage.qml"))
        }
        ListRow {
            iconStyle: "circle"; icon: "restart"; badgeColor: "#8B5CF6"; titleWeight: 500
            title: "Показать приветствие снова"
            onClicked: page.pageStack.replaceAll(Qt.resolvedUrl("Welcome.qml"), { exitOnFinish: false })
        }
    }

    Gap { size: 24 }
}
""".replace("__BEGONIA_GIT_VERSION__", git_ver).replace("__BEGONIA_BUILD_ID__", git_build)
    write_qml(
        os.path.join(settings_qml_dir, "AboutPage.qml"),
        about_src,
        "wild-settings AboutPage.qml",
    )

    # 3f. Main.qml: include "about" in dedicated screens so `--page about` opens flagship AboutPage.qml
    settings_main = os.path.join(settings_qml_dir, "Main.qml")
    replace_exact(
        settings_main,
        '"fingerprint", "computer"]',
        '"fingerprint", "computer", "about"]',
        "wild-settings Main.qml route --page about to dedicated AboutPage.qml",
        required=False,
    )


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

#!/usr/bin/env python3
"""Integrate begonia-sysmon widget (SysmonCard.qml) and Recents RAM badge into wild-shell."""
import os
import shutil
import sys


def patch_file(path, old, new, label):
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    if old not in src:
        print(f"WARN: pattern not found for {label} in {path}")
        return False
    src = src.replace(old, new, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"OK: {label}")
    return True


def main():
    if len(sys.argv) < 2:
        print("Usage: patch-wild-shell-sysmon.py <wild-shell-pkg-dir>")
        sys.exit(1)

    pkg_dir = sys.argv[1]
    script_dir = os.path.dirname(os.path.abspath(__file__))

    # 1. Copy SysmonCard.qml into wild-shell/qml/
    src_qml = os.path.join(script_dir, "SysmonCard.qml")
    dst_qml = os.path.join(pkg_dir, "qml", "SysmonCard.qml")
    shutil.copy2(src_qml, dst_qml)
    print(f"OK: copied SysmonCard.qml -> {dst_qml}")

    # 2. Enable QML_XHR_ALLOW_FILE_READ=1 in src/main.cpp
    main_cpp = os.path.join(pkg_dir, "src", "main.cpp")
    patch_file(
        main_cpp,
        "int main(int argc, char *argv[])\n{\n    QGuiApplication app(argc, argv);",
        'int main(int argc, char *argv[])\n{\n    qputenv("QML_XHR_ALLOW_FILE_READ", "1");\n    QGuiApplication app(argc, argv);',
        "enable QML_XHR_ALLOW_FILE_READ in main.cpp",
    )

    # 3. Register "sysmon" and translate AddWidgetSheet.qml + bottom safe area
    sheet = os.path.join(pkg_dir, "qml", "AddWidgetSheet.qml")
    patch_file(
        sheet,
        '    readonly property var widgets: [\n'
        '        { id: "weather", name: "Weather", about: "Temperature and the day ahead.",\n'
        '          absent: "Not on this phone yet. There is no weather service.", ready: hasWeather },\n'
        '        { id: "favourites", name: "Favourites", about: "Call or text the people you star in Contacts.",\n'
        '          absent: "", ready: true },\n'
        '        { id: "media", name: "Music", about: "What is playing, with play and pause.",\n'
        '          absent: "", ready: true },\n'
        '        { id: "timer", name: "Timer", about: "A running timer at the foot of home.",\n'
        '          absent: "Not on this phone yet. There is no clock app.", ready: hasTimer }\n'
        '    ]',
        '    readonly property var widgets: [\n'
        '        { id: "weather", name: "Погода", about: "Температура и прогноз на день.",\n'
        '          absent: "Пока недоступно: нет службы погоды.", ready: hasWeather },\n'
        '        { id: "favourites", name: "Избранное", about: "Звонки и сообщения избранным контактам.",\n'
        '          absent: "", ready: true },\n'
        '        { id: "media", name: "Музыка", about: "Текущий трек, пауза и запуск.",\n'
        '          absent: "", ready: true },\n'
        '        { id: "timer", name: "Таймер", about: "Активный таймер на главном экране.",\n'
        '          absent: "Пока недоступно: нет приложения часов.", ready: hasTimer },\n'
        '        { id: "sysmon", name: "Монитор системы", about: "Графики CPU, GPU, RAM и температуры.",\n'
        '          absent: "", ready: true }\n'
        '    ]',
        "AddWidgetSheet.qml Russian widgets + sysmon entry",
    )
    patch_file(
        sheet,
        '                text: "WIDGETS"',
        '                text: "ВИДЖЕТЫ"',
        "AddWidgetSheet.qml WIDGETS header",
    )
    patch_file(
        sheet,
        '                            text: parent.parent.added ? "Remove" : "Add"',
        '                            text: parent.parent.added ? "Убрать" : "Добавить"',
        "AddWidgetSheet.qml Add/Remove button",
    )
    patch_file(
        sheet,
        '        height: column.height + Theme.u(40)',
        '        height: column.height + Theme.u(64)',
        "AddWidgetSheet.qml bottom safe-area padding",
    )

    # 4. Wire showSysmon & SysmonCard into Home.qml
    home = os.path.join(pkg_dir, "qml", "Home.qml")
    patch_file(
        home,
        '    readonly property bool showTimer: widgetOn("timer") && timer !== null',
        '    readonly property bool showTimer: widgetOn("timer") && timer !== null\n'
        '    readonly property bool showSysmon: widgetOn("sysmon")',
        "Home.qml showSysmon property",
    )
    patch_file(
        home,
        '    readonly property real mediaTop: widgetsTop + tilesHeight\n'
        '    readonly property real widgetsBottom: (tilesHeight > 0 || showMedia) ? mediaTop + (showMedia ? 76 + 12 : 0) - 12 : 148',
        '    readonly property real sysmonHeight: showSysmon ? 116 + 12 : 0\n'
        '    readonly property real sysmonTop: widgetsTop + tilesHeight\n'
        '    readonly property real mediaTop: sysmonTop + sysmonHeight\n'
        '    readonly property real widgetsBottom: (tilesHeight > 0 || showSysmon || showMedia) ? mediaTop + (showMedia ? 76 + 12 : 0) - 12 : 148',
        "Home.qml sysmon layout math",
    )
    patch_file(
        home,
        '            WidgetFrame {\n                visible: home.showMedia',
        '            WidgetFrame {\n'
        '                visible: home.showSysmon\n'
        '                editing: home.editing\n'
        '                wiggleIndex: 2\n'
        '                x: Theme.u(16)\n'
        '                y: Theme.u(home.sysmonTop)\n'
        '                width: home.width - Theme.u(32)\n'
        '                height: Theme.u(116)\n'
        '                onRemove: home.removeWidget("sysmon")\n'
        '                SysmonCard { anchors.fill: parent }\n'
        '            }\n'
        '            WidgetFrame {\n                visible: home.showMedia',
        "Home.qml SysmonCard frame",
    )

    # 5. Add per-app RAM badge to Recents.qml
    recents = os.path.join(pkg_dir, "qml", "Recents.qml")
    patch_file(
        recents,
        '    signal appInfo(string appId)',
        '    signal appInfo(string appId)\n\n'
        '    property var appRamMap: ({})\n'
        '    function refreshSysmonApps() {\n'
        '        var xhr = new XMLHttpRequest()\n'
        '        xhr.open("GET", "file:///run/begonia-sysmon/status.json", true)\n'
        '        xhr.onreadystatechange = function() {\n'
        '            if (xhr.readyState === XMLHttpRequest.DONE && (xhr.status === 200 || xhr.status === 0)) {\n'
        '                try {\n'
        '                    var d = JSON.parse(xhr.responseText)\n'
        '                    var m = {}\n'
        '                    var arr = d.apps || []\n'
        '                    for (var i = 0; i < arr.length; i++) {\n'
        '                        m[arr[i].id] = arr[i].ram_mb\n'
        '                    }\n'
        '                    recents.appRamMap = m\n'
        '                } catch (e) {}\n'
        '            }\n'
        '        }\n'
        '        xhr.send()\n'
        '    }\n'
        '    Timer {\n'
        '        interval: 1000\n'
        '        running: recents.shown\n'
        '        repeat: true\n'
        '        triggeredOnStart: true\n'
        '        onTriggered: recents.refreshSysmonApps()\n'
        '    }',
        "Recents.qml sysmon apps reader",
    )
    patch_file(
        recents,
        '                Text {\n'
        '                    anchors.verticalCenter: parent.verticalCenter\n'
        '                    text: Apps.name(card.appId)\n'
        '                    color: Theme.wallText\n'
        '                    font.family: Theme.fontUi\n'
        '                    font.pixelSize: Theme.u(15)\n'
        '                    font.weight: Theme.weight(Font.DemiBold)\n'
        '                }\n'
        '            }',
        '                Text {\n'
        '                    anchors.verticalCenter: parent.verticalCenter\n'
        '                    text: Apps.name(card.appId)\n'
        '                    color: Theme.wallText\n'
        '                    font.family: Theme.fontUi\n'
        '                    font.pixelSize: Theme.u(15)\n'
        '                    font.weight: Theme.weight(Font.DemiBold)\n'
        '                }\n'
        '                Rectangle {\n'
        '                    readonly property var mb: recents.appRamMap[card.appId]\n'
        '                    visible: mb !== undefined && mb > 0\n'
        '                    anchors.verticalCenter: parent.verticalCenter\n'
        '                    height: Theme.u(20)\n'
        '                    width: ramLbl.implicitWidth + Theme.u(12)\n'
        '                    radius: Theme.u(10)\n'
        '                    color: Qt.rgba(0.1, 0.12, 0.15, 0.78)\n'
        '                    Text {\n'
        '                        id: ramLbl\n'
        '                        anchors.centerIn: parent\n'
        '                        text: (parent.mb || 0) + " МБ"\n'
        '                        color: "#81C784"\n'
        '                        font.family: Theme.fontUi\n'
        '                        font.pixelSize: Theme.u(11)\n'
        '                        font.weight: Theme.weight(Font.DemiBold)\n'
        '                    }\n'
        '                }\n'
        '            }',
        "Recents.qml RAM badge pill",
    )


if __name__ == "__main__":
    main()

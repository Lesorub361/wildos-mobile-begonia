import QtQuick
import WildShell

// Live system monitor widget fed by begonia-sysmon (/run/begonia-sysmon/status.json).
Card {
    id: root
    clip: true

    property int cpuPct: 0
    property real cpuTemp: 0
    property var cpuHist: []
    property int gpuPct: 0
    property int gpuMhz: 0
    property real gpuTemp: 0
    property var gpuHist: []
    property int ramPct: 0
    property int ramUsedMb: 0
    property int ramTotalMb: 0
    property var ramHist: []
    property int batPct: 0
    property real batTemp: 0
    property bool live: false

    function refresh() {
        var xhr = new XMLHttpRequest()
        xhr.open("GET", "file:///run/begonia-sysmon/status.json", true)
        xhr.onreadystatechange = function() {
            if (xhr.readyState === XMLHttpRequest.DONE) {
                if (xhr.status === 200 || xhr.status === 0) {
                    try {
                        var d = JSON.parse(xhr.responseText)
                        root.cpuPct = d.cpu_pct || 0
                        root.cpuTemp = d.cpu_temp || 0
                        root.cpuHist = d.cpu_hist || []
                        root.gpuPct = d.gpu_pct || 0
                        root.gpuMhz = d.gpu_mhz || 0
                        root.gpuTemp = d.gpu_temp || 0
                        root.gpuHist = d.gpu_hist || []
                        root.ramPct = d.ram_pct || 0
                        root.ramUsedMb = d.ram_used_mb || 0
                        root.ramTotalMb = d.ram_total_mb || 0
                        root.ramHist = d.ram_hist || []
                        root.batPct = d.bat_pct || 0
                        root.batTemp = d.bat_temp || 0
                        root.live = true
                        cpuCanvas.requestPaint()
                        gpuCanvas.requestPaint()
                        ramCanvas.requestPaint()
                    } catch (e) {}
                }
            }
        }
        xhr.send()
    }

    function drawSpark(canvas, hist, strokeCol, fillCol) {
        var ctx = canvas.getContext("2d")
        var w = canvas.width
        var h = canvas.height
        ctx.clearRect(0, 0, w, h)
        if (!hist || hist.length < 2 || w <= 0 || h <= 0) return

        var maxPts = Math.max(hist.length, 2)
        var step = w / (maxPts - 1)
        var pad = 2

        ctx.beginPath()
        for (var i = 0; i < hist.length; i++) {
            var v = Math.max(0, Math.min(100, hist[i]))
            var x = i * step
            var y = h - pad - ((h - pad * 2) * v / 100.0)
            if (i === 0) ctx.moveTo(x, y)
            else ctx.lineTo(x, y)
        }
        ctx.lineTo((hist.length - 1) * step, h)
        ctx.lineTo(0, h)
        ctx.closePath()
        ctx.fillStyle = fillCol
        ctx.fill()

        ctx.beginPath()
        for (var j = 0; j < hist.length; j++) {
            var vj = Math.max(0, Math.min(100, hist[j]))
            var xj = j * step
            var yj = h - pad - ((h - pad * 2) * vj / 100.0)
            if (j === 0) ctx.moveTo(xj, yj)
            else ctx.lineTo(xj, yj)
        }
        ctx.strokeStyle = strokeCol
        ctx.lineWidth = Math.max(1.5, Theme.u(1.8))
        ctx.lineJoin = "round"
        ctx.stroke()
    }

    Timer {
        interval: 1000
        running: root.visible && Power.screenOn
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    Column {
        anchors.fill: parent
        anchors.margins: Theme.u(12)
        spacing: Theme.u(8)

        Row {
            width: parent.width
            height: Theme.u(18)

            Text {
                text: "МОНИТОР СИСТЕМЫ"
                color: Theme.textSecondary
                font.family: Theme.fontUi
                font.pixelSize: Theme.u(11)
                font.weight: Theme.weight(Font.DemiBold)
                font.letterSpacing: 0.05 * Theme.u(11)
                anchors.verticalCenter: parent.verticalCenter
            }

            Item { width: Math.max(0, parent.width - Theme.u(190)); height: 1 }

            Text {
                visible: root.live
                text: root.batPct + "% · " + root.batTemp.toFixed(0) + "°C"
                color: Theme.textSecondary
                font.family: Theme.fontUi
                font.pixelSize: Theme.u(11)
                font.weight: Theme.weight(Font.Medium)
                anchors.verticalCenter: parent.verticalCenter
            }
        }

        Row {
            width: parent.width
            height: parent.height - Theme.u(26)
            spacing: Theme.u(8)

            // CPU
            Rectangle {
                width: (parent.width - Theme.u(16)) / 3
                height: parent.height
                radius: Theme.u(12)
                color: Qt.rgba(1, 1, 1, 0.05)

                Canvas {
                    id: cpuCanvas
                    anchors.fill: parent
                    anchors.topMargin: Theme.u(42)
                    onPaint: root.drawSpark(cpuCanvas, root.cpuHist, "#4FC3F7", "rgba(79,195,247,0.18)")
                }
                Column {
                    x: Theme.u(8)
                    y: Theme.u(6)
                    spacing: Theme.u(1)
                    Text {
                        text: "CPU"
                        color: "#4FC3F7"
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(10)
                        font.weight: Theme.weight(Font.DemiBold)
                    }
                    Text {
                        text: root.cpuPct + "%"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(15)
                        font.weight: Theme.weight(Font.Bold)
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(7)
                    y: Theme.u(6)
                    text: root.cpuTemp.toFixed(0) + "°"
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(10)
                }
            }

            // GPU
            Rectangle {
                width: (parent.width - Theme.u(16)) / 3
                height: parent.height
                radius: Theme.u(12)
                color: Qt.rgba(1, 1, 1, 0.05)

                Canvas {
                    id: gpuCanvas
                    anchors.fill: parent
                    anchors.topMargin: Theme.u(42)
                    onPaint: root.drawSpark(gpuCanvas, root.gpuHist, "#FFB74D", "rgba(255,183,77,0.18)")
                }
                Column {
                    x: Theme.u(8)
                    y: Theme.u(6)
                    spacing: Theme.u(1)
                    Text {
                        text: "GPU"
                        color: "#FFB74D"
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(10)
                        font.weight: Theme.weight(Font.DemiBold)
                    }
                    Text {
                        text: root.gpuPct + "%"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(15)
                        font.weight: Theme.weight(Font.Bold)
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(7)
                    y: Theme.u(6)
                    text: root.gpuMhz + "M"
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(10)
                }
            }

            // RAM
            Rectangle {
                width: (parent.width - Theme.u(16)) / 3
                height: parent.height
                radius: Theme.u(12)
                color: Qt.rgba(1, 1, 1, 0.05)

                Canvas {
                    id: ramCanvas
                    anchors.fill: parent
                    anchors.topMargin: Theme.u(42)
                    onPaint: root.drawSpark(ramCanvas, root.ramHist, "#81C784", "rgba(129,199,132,0.18)")
                }
                Column {
                    x: Theme.u(8)
                    y: Theme.u(6)
                    spacing: Theme.u(1)
                    Text {
                        text: "RAM"
                        color: "#81C784"
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(10)
                        font.weight: Theme.weight(Font.DemiBold)
                    }
                    Text {
                        text: root.ramPct + "%"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(15)
                        font.weight: Theme.weight(Font.Bold)
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(7)
                    y: Theme.u(6)
                    text: (root.ramUsedMb / 1024).toFixed(1) + "G"
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(10)
                }
            }
        }
    }
}

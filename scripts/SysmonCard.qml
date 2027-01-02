import QtQuick
import WildShell
import WildShell.Backend

// Live glassmorphic system monitor widget fed by begonia-sysmon (/run/begonia-sysmon/status.json).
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

    function drawSpark(canvas, hist, strokeCol, fillTop, fillBot) {
        var ctx = canvas.getContext("2d")
        var w = canvas.width
        var h = canvas.height
        ctx.clearRect(0, 0, w, h)
        if (!hist || hist.length < 2 || w <= 0 || h <= 0) return

        var maxPts = Math.max(hist.length, 2)
        var step = w / (maxPts - 1)
        var pad = 2

        var grad = ctx.createLinearGradient(0, 0, 0, h)
        grad.addColorStop(0, fillTop)
        grad.addColorStop(1, fillBot)

        ctx.beginPath()
        for (var i = 0; i < hist.length; i++) {
            var v = Math.max(2, Math.min(100, hist[i]))
            var x = i * step
            var y = h - pad - ((h - pad * 2) * v / 100.0)
            if (i === 0) ctx.moveTo(x, y)
            else ctx.lineTo(x, y)
        }
        ctx.lineTo((hist.length - 1) * step, h)
        ctx.lineTo(0, h)
        ctx.closePath()
        ctx.fillStyle = grad
        ctx.fill()

        ctx.beginPath()
        for (var j = 0; j < hist.length; j++) {
            var vj = Math.max(2, Math.min(100, hist[j]))
            var xj = j * step
            var yj = h - pad - ((h - pad * 2) * vj / 100.0)
            if (j === 0) ctx.moveTo(xj, yj)
            else ctx.lineTo(xj, yj)
        }
        ctx.strokeStyle = strokeCol
        ctx.lineWidth = Math.max(1.6, Theme.u(2.0))
        ctx.lineJoin = "round"
        ctx.lineCap = "round"
        ctx.stroke()
    }

    Component.onCompleted: refresh()

    Timer {
        interval: 1500
        running: root.visible && Power.screenOn
        repeat: true
        triggeredOnStart: true
        onTriggered: root.refresh()
    }

    Column {
        anchors.fill: parent
        anchors.margins: Theme.u(12)
        spacing: Theme.u(9)

        Item {
            width: parent.width
            height: Theme.u(20)

            Row {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.u(6)

                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.u(7)
                    height: width
                    radius: width / 2
                    color: root.live ? "#34D399" : Theme.textFaint
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "МОНИТОР СИСТЕМЫ"
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(11)
                    font.weight: Theme.weight(Font.DemiBold)
                    font.letterSpacing: 0.06 * Theme.u(11)
                }
            }

            Rectangle {
                visible: root.live
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                height: Theme.u(20)
                width: batTxt.implicitWidth + Theme.u(14)
                radius: height / 2
                color: Theme.dark ? Qt.rgba(1, 1, 1, 0.08) : Qt.rgba(15/255, 17/255, 21/255, 0.07)
                border.width: 1
                border.color: Theme.dark ? Qt.rgba(1, 1, 1, 0.10) : Qt.rgba(15/255, 17/255, 21/255, 0.08)

                Text {
                    id: batTxt
                    anchors.centerIn: parent
                    text: root.batPct + "% · " + root.batTemp.toFixed(0) + "°C"
                    color: Theme.textPrimary
                    opacity: 0.85
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(11)
                    font.weight: Theme.weight(Font.DemiBold)
                    font.features: { "tnum": 1 }
                }
            }
        }

        Row {
            width: parent.width
            height: parent.height - Theme.u(29)
            spacing: Theme.u(8)

            // CPU
            Rectangle {
                width: (parent.width - Theme.u(16)) / 3
                height: parent.height
                radius: Theme.u(14)
                color: Theme.dark ? Qt.rgba(56/255, 189/255, 248/255, 0.08) : Qt.rgba(14/255, 165/255, 233/255, 0.09)
                border.width: 1
                border.color: Theme.dark ? Qt.rgba(56/255, 189/255, 248/255, 0.22) : Qt.rgba(14/255, 165/255, 233/255, 0.24)
                clip: true

                Canvas {
                    id: cpuCanvas
                    anchors.fill: parent
                    anchors.topMargin: Theme.u(42)
                    onPaint: root.drawSpark(cpuCanvas, root.cpuHist, "#38BDF8", "rgba(56,189,248,0.34)", "rgba(56,189,248,0.02)")
                }
                Column {
                    x: Theme.u(9)
                    y: Theme.u(7)
                    spacing: Theme.u(1)
                    Text {
                        text: "CPU"
                        color: "#38BDF8"
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(10)
                        font.weight: Theme.weight(Font.Bold)
                        font.letterSpacing: 0.04 * Theme.u(10)
                    }
                    Text {
                        text: root.cpuPct + "%"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(16)
                        font.weight: Theme.weight(Font.Bold)
                        font.features: { "tnum": 1 }
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(8)
                    y: Theme.u(7)
                    text: root.cpuTemp.toFixed(0) + "°"
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(11)
                    font.weight: Theme.weight(Font.Medium)
                    font.features: { "tnum": 1 }
                }
            }

            // GPU
            Rectangle {
                width: (parent.width - Theme.u(16)) / 3
                height: parent.height
                radius: Theme.u(14)
                color: Theme.dark ? Qt.rgba(251/255, 191/255, 36/255, 0.08) : Qt.rgba(245/255, 158/255, 11/255, 0.09)
                border.width: 1
                border.color: Theme.dark ? Qt.rgba(251/255, 191/255, 36/255, 0.22) : Qt.rgba(245/255, 158/255, 11/255, 0.24)
                clip: true

                Canvas {
                    id: gpuCanvas
                    anchors.fill: parent
                    anchors.topMargin: Theme.u(42)
                    onPaint: root.drawSpark(gpuCanvas, root.gpuHist, "#FBBF24", "rgba(251,191,36,0.34)", "rgba(251,191,36,0.02)")
                }
                Column {
                    x: Theme.u(9)
                    y: Theme.u(7)
                    spacing: Theme.u(1)
                    Text {
                        text: "GPU"
                        color: "#FBBF24"
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(10)
                        font.weight: Theme.weight(Font.Bold)
                        font.letterSpacing: 0.04 * Theme.u(10)
                    }
                    Text {
                        text: root.gpuPct + "%"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(16)
                        font.weight: Theme.weight(Font.Bold)
                        font.features: { "tnum": 1 }
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(8)
                    y: Theme.u(7)
                    text: root.gpuMhz > 0 ? (root.gpuMhz + "M") : (root.gpuTemp.toFixed(0) + "°")
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(11)
                    font.weight: Theme.weight(Font.Medium)
                    font.features: { "tnum": 1 }
                }
            }

            // RAM
            Rectangle {
                width: (parent.width - Theme.u(16)) / 3
                height: parent.height
                radius: Theme.u(14)
                color: Theme.dark ? Qt.rgba(52/255, 211/255, 153/255, 0.08) : Qt.rgba(16/255, 185/255, 129/255, 0.09)
                border.width: 1
                border.color: Theme.dark ? Qt.rgba(52/255, 211/255, 153/255, 0.22) : Qt.rgba(16/255, 185/255, 129/255, 0.24)
                clip: true

                Canvas {
                    id: ramCanvas
                    anchors.fill: parent
                    anchors.topMargin: Theme.u(42)
                    onPaint: root.drawSpark(ramCanvas, root.ramHist, "#34D399", "rgba(52,211,153,0.34)", "rgba(52,211,153,0.02)")
                }
                Column {
                    x: Theme.u(9)
                    y: Theme.u(7)
                    spacing: Theme.u(1)
                    Text {
                        text: "RAM"
                        color: "#34D399"
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(10)
                        font.weight: Theme.weight(Font.Bold)
                        font.letterSpacing: 0.04 * Theme.u(10)
                    }
                    Text {
                        text: root.ramPct + "%"
                        color: Theme.textPrimary
                        font.family: Theme.fontUi
                        font.pixelSize: Theme.u(16)
                        font.weight: Theme.weight(Font.Bold)
                        font.features: { "tnum": 1 }
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(8)
                    y: Theme.u(7)
                    text: (root.ramUsedMb / 1024).toFixed(1) + "G"
                    color: Theme.textSecondary
                    font.family: Theme.fontUi
                    font.pixelSize: Theme.u(11)
                    font.weight: Theme.weight(Font.Medium)
                    font.features: { "tnum": 1 }
                }
            }
        }
    }
}

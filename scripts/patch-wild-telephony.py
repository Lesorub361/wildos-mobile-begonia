#!/usr/bin/env python3
"""
Patch wild-phone, wild-messages, and wild-contacts in wildos-mobile for Redmi Note 8 Pro (begonia):
  1. wild-phone:
     - Fix Modem::readState() so SIM unlock (LOCKED -> REGISTERED on same MM path) emits modemChanged().
     - Add SQLite call history store (~/.local/share/wildos/phone/calls.db) tracking incoming,
       outgoing, and missed calls, with desktop Missed Call notifications (org.freedesktop.Notifications).
     - Integrate org.wildos.Pim.Contacts lookup & live contact list inside wild-phone.
     - Upgrade DialerPage.qml with a 3-tab Midnight Obsidian Glass bottom bar:
       Клавиатура / Журнал (Все + Пропущенные) / Контакты (while keeping emergency mode pure dialpad).
  2. wild-messages:
     - Fix Modem::readState() so SIM unlock immediately triggers Texts::watchMessaging() & Messaging.List().
     - Resolve sender phone numbers to contact names via org.wildos.Pim.Contacts.Lookup.
     - Localize C++ date/sender labels and QML UI to Russian.
  3. wild-contacts:
     - Localize QML UI strings to Russian.
"""
import os
import sys


def replace_exact(path: str, old: str, new: str, label: str):
    with open(path, "r", encoding="utf-8") as f:
        src = f.read()
    if old not in src:
        raise RuntimeError(f"PATCH FAILED [{label}]: exact target not found in {path}")
    src = src.replace(old, new, 1)
    with open(path, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"  [ok] {label}")


def patch_modem_cpp(path: str, pkg: str):
    replace_exact(
        path,
        """    if (state != m_state || reason != m_failedReason || op != m_operator) {
        m_state = state;
        m_failedReason = reason;
        m_operator = op;
    }
    emit changed();""",
        """    const bool becameReady = (m_state < 6 && state >= 6);
    if (state != m_state || reason != m_failedReason || op != m_operator) {
        m_state = state;
        m_failedReason = reason;
        m_operator = op;
    }
    if (becameReady) {
        emit modemChanged();
    }
    emit changed();""",
        f"{pkg} modem.cpp emit modemChanged on SIM unlock",
    )
    replace_exact(
        path,
        """QString Modem::status() const
{
    if (!present()) {
        return tr("No mobile modem found on this phone");
    }
    // MMModemState and MMModemStateFailedReason.
    if (m_state == -1) {
        return m_failedReason == 2 ? tr("No SIM card") : tr("The mobile modem is not working");
    }
    switch (m_state) {
    case 2: return tr("SIM card is locked");
    case 3: return tr("Mobile network is turned off");
    case 1: case 4: case 5: return tr("Starting the mobile modem");
    case 6: case 7: return tr("Looking for a mobile network");
    }
    return m_operator.isEmpty() ? tr("Connected") : m_operator;
}""",
        """QString Modem::status() const
{
    if (!present()) {
        return QStringLiteral("Модем не найден");
    }
    // MMModemState and MMModemStateFailedReason.
    if (m_state == -1) {
        return m_failedReason == 2 ? QStringLiteral("Нет SIM-карты") : QStringLiteral("Модем не работает");
    }
    switch (m_state) {
    case 2: return QStringLiteral("SIM-карта заблокирована");
    case 3: return QStringLiteral("Мобильная сеть выключена");
    case 1: case 4: case 5: return QStringLiteral("Запуск модема…");
    case 6: case 7: return QStringLiteral("Поиск мобильной сети…");
    }
    return m_operator.isEmpty() ? QStringLiteral("Подключено") : m_operator;
}""",
        f"{pkg} modem.cpp Russian status messages",
    )


def patch_wild_phone(root: str):
    pkg = os.path.join(root, "packages", "wild-phone")
    print("[patch-wild-telephony] Patching wild-phone...")

    # 1. CMakeLists.txt & debian/control: link Qt6::Sql for calls.db
    replace_exact(
        os.path.join(pkg, "CMakeLists.txt"),
        "find_package(Qt6 6.4 REQUIRED COMPONENTS Core Gui Qml Quick DBus Positioning)",
        "find_package(Qt6 6.4 REQUIRED COMPONENTS Core Gui Qml Quick DBus Positioning Sql)",
        "wild-phone CMakeLists find Qt6::Sql",
    )
    replace_exact(
        os.path.join(pkg, "CMakeLists.txt"),
        "    Qt6::Core Qt6::Gui Qt6::Qml Qt6::Quick Qt6::DBus Qt6::Positioning",
        "    Qt6::Core Qt6::Gui Qt6::Qml Qt6::Quick Qt6::DBus Qt6::Positioning Qt6::Sql",
        "wild-phone CMakeLists link Qt6::Sql",
    )
    replace_exact(
        os.path.join(pkg, "debian", "control"),
        "         wild-ui,\n         qml6-module-qtquick,",
        "         wild-ui,\n         libqt6sql6-sqlite,\n         qml6-module-qtquick,",
        "wild-phone debian/control add libqt6sql6-sqlite",
    )

    # 2. modem.cpp
    patch_modem_cpp(os.path.join(pkg, "src", "modem.cpp"), "wild-phone")

    # 3. calls.h: add history, missedCount, contacts properties & helpers
    replace_exact(
        os.path.join(pkg, "src", "calls.h"),
        """#include <QFileSystemWatcher>
#include <QTimer>""",
        """#include <QFileSystemWatcher>
#include <QSqlDatabase>
#include <QTimer>
#include <QVariantList>""",
        "wild-phone calls.h includes",
    )
    replace_exact(
        os.path.join(pkg, "src", "calls.h"),
        """    // Ringing in Do not disturb from someone modes.conf does not let
    // through: no sound, no window.
    Q_PROPERTY(bool silenced READ silenced NOTIFY changed)""",
        """    // Ringing in Do not disturb from someone modes.conf does not let
    // through: no sound, no window.
    Q_PROPERTY(bool silenced READ silenced NOTIFY changed)
    Q_PROPERTY(QVariantList history READ history NOTIFY historyChanged)
    Q_PROPERTY(int missedCount READ missedCount NOTIFY historyChanged)
    Q_PROPERTY(QVariantList contacts READ contacts NOTIFY contactsChanged)""",
        "wild-phone calls.h properties",
    )
    replace_exact(
        os.path.join(pkg, "src", "calls.h"),
        """    // Emergency location (aml.h) for calls to emergency numbers.
    void setEmergencyLocation(class EmergencyLocation *location) { m_location = location; }

signals:
    void changed();
    void secondsChanged();
    void audioChanged();
    // An incoming call or a call started elsewhere: bring the window up.
    void showRequested();
    void failed(const QString &message);

private slots:
    void onCallAdded();
    void onCallChanged();""",
        """    // Emergency location (aml.h) for calls to emergency numbers.
    void setEmergencyLocation(class EmergencyLocation *location) { m_location = location; }

    QVariantList history() const { return m_history; }
    int missedCount() const { return m_missedCount; }
    QVariantList contacts() const { return m_contacts; }
    Q_INVOKABLE void refreshHistory();
    Q_INVOKABLE void refreshContacts(const QString &filter = QString());
    Q_INVOKABLE void markHistorySeen();
    Q_INVOKABLE void deleteHistoryEntry(int id);
    Q_INVOKABLE void clearHistory();
    Q_INVOKABLE void openContactsApp();
    Q_INVOKABLE QString lookupContactName(const QString &number) const;

signals:
    void changed();
    void secondsChanged();
    void audioChanged();
    void historyChanged();
    void contactsChanged();
    // An incoming call or a call started elsewhere: bring the window up.
    void showRequested();
    void failed(const QString &message);

private slots:
    void onCallAdded();
    void onCallChanged();
    void onContactsChanged();""",
        "wild-phone calls.h methods & signals",
    )
    replace_exact(
        os.path.join(pkg, "src", "calls.h"),
        """    QTimer m_endLinger;
    uint m_ringId = 0;
};""",
        """    void initHistoryDb();
    void recordCurrentCall();
    void notifyMissedCall(const QString &displayName, const QString &number);

    QTimer m_endLinger;
    uint m_ringId = 0;
    uint m_missedNotifId = 0;
    QSqlDatabase m_histDb;
    QVariantList m_history;
    int m_missedCount = 0;
    QVariantList m_contacts;
    QString m_contactsFilter;
    QString m_callDir;
    bool m_callWasActive = false;
    bool m_callLogged = false;
    qint64 m_callStartSec = 0;
};""",
        "wild-phone calls.h private members",
    )

    # 4. calls.cpp: SQLite call log + missed call notifications + Pim Contacts lookup
    replace_exact(
        os.path.join(pkg, "src", "calls.cpp"),
        """#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusReply>
#include <QSettings>""",
        """#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusReply>
#include <QDBusVariant>
#include <QDir>
#include <QFile>
#include <QLocale>
#include <QSettings>
#include <QSqlError>
#include <QSqlQuery>

namespace {
QVariant pimReadArg(const QDBusArgument &arg);
QVariant pimPlain(const QVariant &v)
{
    if (v.metaType() == QMetaType::fromType<QDBusVariant>())
        return pimPlain(v.value<QDBusVariant>().variant());
    if (v.metaType() == QMetaType::fromType<QDBusArgument>())
        return pimReadArg(v.value<QDBusArgument>());
    return v;
}
QVariant pimReadArg(const QDBusArgument &arg)
{
    switch (arg.currentType()) {
    case QDBusArgument::BasicType:
        return arg.asVariant();
    case QDBusArgument::VariantType: {
        QDBusVariant dv;
        arg >> dv;
        return pimPlain(dv.variant());
    }
    case QDBusArgument::MapType: {
        QVariantMap m;
        arg.beginMap();
        while (!arg.atEnd()) {
            arg.beginMapEntry();
            QString k;
            arg >> k;
            m.insert(k, pimReadArg(arg));
            arg.endMapEntry();
        }
        arg.endMap();
        return m;
    }
    case QDBusArgument::ArrayType: {
        QVariantList l;
        arg.beginArray();
        while (!arg.atEnd())
            l << pimReadArg(arg);
        arg.endArray();
        return l;
    }
    case QDBusArgument::StructureType: {
        QVariantList l;
        arg.beginStructure();
        while (!arg.atEnd())
            l << pimReadArg(arg);
        arg.endStructure();
        return l;
    }
    default:
        return {};
    }
}
QString formatHistoryTime(qint64 epochSec)
{
    const QDateTime t = QDateTime::fromSecsSinceEpoch(epochSec).toLocalTime();
    const QDateTime now = QDateTime::currentDateTime();
    if (t.date() == now.date())
        return t.toString(QStringLiteral("HH:mm"));
    if (t.date() == now.date().addDays(-1))
        return QStringLiteral("Вчера, ") + t.toString(QStringLiteral("HH:mm"));
    if (t.date().year() == now.date().year())
        return t.toString(QStringLiteral("dd.MM, HH:mm"));
    return t.toString(QStringLiteral("dd.MM.yy"));
}
} // namespace""",
        "wild-phone calls.cpp D-Bus Pim & SQLite helpers",
    )

    replace_exact(
        os.path.join(pkg, "src", "calls.cpp"),
        """    watchVoice();
}""",
        """    initHistoryDb();
    refreshHistory();
    QDBusConnection::sessionBus().connect(
        QStringLiteral("org.wildos.Pim"), QStringLiteral("/org/wildos/Pim"),
        QStringLiteral("org.wildos.Pim.Contacts"), QStringLiteral("Changed"),
        this, SLOT(onContactsChanged()));
    refreshContacts();
    watchVoice();
}""",
        "wild-phone calls.cpp constructor init history & contacts",
    )

    replace_exact(
        os.path.join(pkg, "src", "calls.cpp"),
        """    m_callPath = callPath;
    m_clock.invalidate();
    m_secondsBase = 0;
    m_muted = m_speaker = false;
    emit audioChanged();""",
        """    m_callPath = callPath;
    m_clock.invalidate();
    m_secondsBase = 0;
    m_muted = m_speaker = false;
    m_callDir.clear();
    m_callWasActive = false;
    m_callLogged = false;
    m_callStartSec = QDateTime::currentSecsSinceEpoch();
    emit audioChanged();""",
        "wild-phone calls.cpp reset call tracking in track()",
    )

    replace_exact(
        os.path.join(pkg, "src", "calls.cpp"),
        """    m_number = p.value("Number").toString();
    // Without a contacts store the number is the name.
    m_name = m_number;
    m_label.clear();
    switch (p.value("State").toInt()) {
    case CallDialing: setState("dialing"); break;
    case CallRingingOut: setState("ringing"); break;
    case CallRingingIn: case CallWaiting: setState("incoming"); break;
    case CallActive: setState("active"); break;
    case CallHeld: setState("held"); break;
    case CallTerminated: setState("ended"); break;
    default: setState("dialing"); break;
    }""",
        """    const QString num = p.value("Number").toString();
    if (!num.isEmpty()) {
        m_number = num;
    }
    const QString cname = lookupContactName(m_number);
    m_name = cname.isEmpty() ? m_number : cname;
    m_label.clear();
    const int st = p.value("State").toInt();
    if (m_callDir.isEmpty()) {
        if (st == CallRingingIn || st == CallWaiting) m_callDir = QStringLiteral("incoming");
        else if (st == CallDialing || st == CallRingingOut) m_callDir = QStringLiteral("outgoing");
    }
    if (st == CallActive) {
        m_callWasActive = true;
    }
    switch (st) {
    case CallDialing: setState("dialing"); break;
    case CallRingingOut: setState("ringing"); break;
    case CallRingingIn: case CallWaiting: setState("incoming"); break;
    case CallActive: setState("active"); break;
    case CallHeld: setState("held"); break;
    case CallTerminated: setState("ended"); break;
    default: setState("dialing"); break;
    }""",
        "wild-phone calls.cpp contact lookup & direction tracking",
    )

    replace_exact(
        os.path.join(pkg, "src", "calls.cpp"),
        """    if (s == "active" && !m_clock.isValid()) {
        m_clock.start();
        m_tick.start();
        // After callaudiod has moved the audio to the call's route.
        QTimer::singleShot(600, this, &Calls::applyCallVolume);
    }
    if (s == "ended" || s.isEmpty()) {
        m_tick.stop();
        if (!was.isEmpty() && was != "ended") {
            startAudio(false);
        }
        if (s == "ended") {
            m_endLinger.start();
        }
    }""",
        """    if (s == "active") {
        m_callWasActive = true;
        if (!m_clock.isValid()) {
            m_clock.start();
            m_tick.start();
            // After callaudiod has moved the audio to the call's route.
            QTimer::singleShot(600, this, &Calls::applyCallVolume);
        }
    }
    if (s == "ended" || s.isEmpty()) {
        m_tick.stop();
        if (!was.isEmpty() && was != "ended") {
            recordCurrentCall();
            startAudio(false);
        }
        if (s == "ended") {
            m_endLinger.start();
        }
    }""",
        "wild-phone calls.cpp log call & missed call on end",
    )

    replace_exact(
        os.path.join(pkg, "src", "calls.cpp"),
        """    track(reply.value().path());
    QDBusConnection::systemBus().call(mmCall(m_callPath, kCallIface, "Start"), QDBus::NoBlock);""",
        """    track(reply.value().path());
    m_callDir = QStringLiteral("outgoing");
    if (m_number.isEmpty()) {
        m_number = n;
        const QString cname = lookupContactName(n);
        m_name = cname.isEmpty() ? n : cname;
    }
    QDBusConnection::systemBus().call(mmCall(m_callPath, kCallIface, "Start"), QDBus::NoBlock);""",
        "wild-phone calls.cpp mark outgoing call in dial()",
    )

    # Append history DB, missed call notifications, and Pim Contacts methods at end of calls.cpp
    calls_cpp_path = os.path.join(pkg, "src", "calls.cpp")
    with open(calls_cpp_path, "r", encoding="utf-8") as f:
        calls_cpp = f.read()
    calls_cpp += """

void Calls::initHistoryDb()
{
    m_histDb = QSqlDatabase::addDatabase(QStringLiteral("QSQLITE"), QStringLiteral("wild_phone_history"));
    if (m_demo) {
        m_histDb.setDatabaseName(QStringLiteral(":memory:"));
    } else {
        const QString dir = QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + QStringLiteral("/wildos/phone");
        QDir().mkpath(dir);
        QFile::setPermissions(dir, QFile::ReadOwner | QFile::WriteOwner | QFile::ExeOwner);
        m_histDb.setDatabaseName(dir + QStringLiteral("/calls.db"));
    }
    if (!m_histDb.open()) {
        qWarning("wild-phone: cannot open calls.db: %s", qPrintable(m_histDb.lastError().text()));
        return;
    }
    QSqlQuery q(m_histDb);
    q.exec(QStringLiteral("PRAGMA journal_mode=WAL"));
    q.exec(QStringLiteral(
        "CREATE TABLE IF NOT EXISTS calls ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "number TEXT NOT NULL, "
        "name TEXT, "
        "direction TEXT NOT NULL, "
        "time INTEGER NOT NULL, "
        "duration INTEGER NOT NULL DEFAULT 0, "
        "seen INTEGER NOT NULL DEFAULT 1)"));
}

QString Calls::lookupContactName(const QString &number) const
{
    const QString n = number.trimmed();
    if (n.isEmpty()) return {};
    auto msg = QDBusMessage::createMethodCall(
        QStringLiteral("org.wildos.Pim"), QStringLiteral("/org/wildos/Pim"),
        QStringLiteral("org.wildos.Pim.Contacts"), QStringLiteral("Lookup"));
    msg << n;
    const QDBusMessage r = QDBusConnection::sessionBus().call(msg, QDBus::Block, 1500);
    if (r.type() != QDBusMessage::ReplyMessage || r.arguments().isEmpty()) return {};
    const QVariantMap m = pimPlain(r.arguments().first()).toMap();
    return m.value(QStringLiteral("name")).toString().trimmed();
}

void Calls::notifyMissedCall(const QString &displayName, const QString &number)
{
    if (m_demo) return;
    auto msg = QDBusMessage::createMethodCall(
        QStringLiteral("org.freedesktop.Notifications"), QStringLiteral("/org/freedesktop/Notifications"),
        QStringLiteral("org.freedesktop.Notifications"), QStringLiteral("Notify"));
    const QString title = m_missedCount > 1
        ? QStringLiteral("Пропущенные вызовы (%1)").arg(m_missedCount)
        : QStringLiteral("Пропущенный вызов");
    const QString body = displayName.isEmpty() || displayName == number
        ? number
        : QStringLiteral("%1 (%2)").arg(displayName, number);
    msg << QStringLiteral("Телефон")
        << m_missedNotifId
        << QStringLiteral("org.wildos.Phone")
        << title
        << body
        << QStringList{QStringLiteral("default"), QStringLiteral("Открыть")}
        << QVariantMap{{QStringLiteral("desktop-entry"), QStringLiteral("org.wildos.Phone")},
                       {QStringLiteral("category"), QStringLiteral("call.missed")}}
        << -1;
    const QDBusReply<uint> r = QDBusConnection::sessionBus().call(msg, QDBus::Block, 1500);
    if (r.isValid()) {
        m_missedNotifId = r.value();
    }
}

void Calls::recordCurrentCall()
{
    if (m_demo || m_callLogged || m_number.isEmpty() || !m_histDb.isOpen()) return;
    m_callLogged = true;
    QString dir = m_callDir.isEmpty() ? QStringLiteral("outgoing") : m_callDir;
    if (dir == QLatin1String("incoming") && !m_callWasActive) {
        dir = QStringLiteral("missed");
    }
    const int dur = m_callWasActive ? seconds() : 0;
    const int seen = (dir == QLatin1String("missed")) ? 0 : 1;
    const qint64 ts = m_callStartSec > 0 ? m_callStartSec : QDateTime::currentSecsSinceEpoch();
    const QString cname = lookupContactName(m_number);

    // Deduplicate rapid repeated missed-call rings for the same incoming call within 25 seconds.
    bool updated = false;
    if (dir == QLatin1String("missed")) {
        QSqlQuery check(m_histDb);
        check.prepare(QStringLiteral(
            "SELECT id, time FROM calls WHERE number = ? AND direction = 'missed' ORDER BY id DESC LIMIT 1"));
        check.addBindValue(m_number);
        if (check.exec() && check.next()) {
            const int prevId = check.value(0).toInt();
            const qint64 prevTs = check.value(1).toLongLong();
            if (ts - prevTs <= 25 && ts >= prevTs) {
                QSqlQuery upd(m_histDb);
                upd.prepare(QStringLiteral("UPDATE calls SET time = ?, name = ?, seen = 0 WHERE id = ?"));
                upd.addBindValue(ts);
                upd.addBindValue(cname);
                upd.addBindValue(prevId);
                upd.exec();
                updated = true;
            }
        }
    }

    if (!updated) {
        QSqlQuery q(m_histDb);
        q.prepare(QStringLiteral("INSERT INTO calls (number, name, direction, time, duration, seen) VALUES (?, ?, ?, ?, ?, ?)"));
        q.addBindValue(m_number);
        q.addBindValue(cname);
        q.addBindValue(dir);
        q.addBindValue(ts);
        q.addBindValue(dur);
        q.addBindValue(seen);
        q.exec();
    }

    refreshHistory();
    if (dir == QLatin1String("missed")) {
        notifyMissedCall(cname.isEmpty() ? m_number : cname, m_number);
    }
}

void Calls::refreshHistory()
{
    QVariantList rows;
    int missed = 0;
    if (m_histDb.isOpen()) {
        QSqlQuery q(m_histDb);
        q.exec(QStringLiteral("SELECT id, number, name, direction, time, duration, seen FROM calls ORDER BY time DESC, id DESC LIMIT 200"));
        while (q.next()) {
            const QString num = q.value(1).toString();
            QString nm = q.value(2).toString().trimmed();
            if (nm.isEmpty()) nm = lookupContactName(num);
            const QString dir = q.value(3).toString();
            const qint64 ts = q.value(4).toLongLong();
            const int dur = q.value(5).toInt();
            const bool seen = q.value(6).toInt() != 0;
            if (dir == QLatin1String("missed") && !seen) ++missed;
            rows.append(QVariantMap{
                {QStringLiteral("id"), q.value(0).toInt()},
                {QStringLiteral("number"), num},
                {QStringLiteral("name"), nm.isEmpty() ? num : nm},
                {QStringLiteral("direction"), dir},
                {QStringLiteral("timeText"), formatHistoryTime(ts)},
                {QStringLiteral("duration"), dur},
                {QStringLiteral("seen"), seen},
            });
        }
    }
    m_history = rows;
    m_missedCount = missed;
    emit historyChanged();
}

void Calls::markHistorySeen()
{
    if (!m_histDb.isOpen()) return;
    QSqlQuery q(m_histDb);
    q.exec(QStringLiteral("UPDATE calls SET seen = 1 WHERE seen = 0"));
    if (m_missedNotifId != 0) {
        auto close = QDBusMessage::createMethodCall(
            QStringLiteral("org.freedesktop.Notifications"), QStringLiteral("/org/freedesktop/Notifications"),
            QStringLiteral("org.freedesktop.Notifications"), QStringLiteral("CloseNotification"));
        close << m_missedNotifId;
        QDBusConnection::sessionBus().call(close, QDBus::NoBlock);
        m_missedNotifId = 0;
    }
    if (m_missedCount > 0) refreshHistory();
}

void Calls::deleteHistoryEntry(int id)
{
    if (!m_histDb.isOpen()) return;
    QSqlQuery q(m_histDb);
    q.prepare(QStringLiteral("DELETE FROM calls WHERE id = ?"));
    q.addBindValue(id);
    q.exec();
    refreshHistory();
}

void Calls::clearHistory()
{
    if (!m_histDb.isOpen()) return;
    QSqlQuery q(m_histDb);
    q.exec(QStringLiteral("DELETE FROM calls"));
    refreshHistory();
}

void Calls::refreshContacts(const QString &filter)
{
    m_contactsFilter = filter.trimmed();
    QVariantList out;
    auto msg = QDBusMessage::createMethodCall(
        QStringLiteral("org.wildos.Pim"), QStringLiteral("/org/wildos/Pim"),
        QStringLiteral("org.wildos.Pim.Contacts"), QStringLiteral("List"));
    QVariantMap qmap;
    if (!m_contactsFilter.isEmpty()) qmap.insert(QStringLiteral("search"), m_contactsFilter);
    msg << qmap;
    const QDBusMessage r = QDBusConnection::sessionBus().call(msg, QDBus::Block, 3000);
    if (r.type() == QDBusMessage::ReplyMessage && !r.arguments().isEmpty()) {
        const QVariantList items = pimPlain(r.arguments().first()).toList();
        for (const QVariant &it : items) {
            const QVariantMap c = it.toMap();
            QString num = c.value(QStringLiteral("number")).toString().trimmed();
            if (num.isEmpty()) {
                const QVariantList nums = c.value(QStringLiteral("numbers")).toList();
                if (!nums.isEmpty()) {
                    num = nums.first().toMap().value(QStringLiteral("value")).toString().trimmed();
                }
            }
            const QString nm = c.value(QStringLiteral("name")).toString().trimmed();
            if (nm.isEmpty() && num.isEmpty()) continue;
            out.append(QVariantMap{
                {QStringLiteral("id"), c.value(QStringLiteral("id")).toString()},
                {QStringLiteral("name"), nm.isEmpty() ? num : nm},
                {QStringLiteral("number"), num},
            });
        }
    }
    m_contacts = out;
    emit contactsChanged();
}

void Calls::onContactsChanged()
{
    refreshContacts(m_contactsFilter);
    refreshHistory();
}

void Calls::openContactsApp()
{
    QProcess::startDetached(QStringLiteral("wild-contacts"), {});
}
"""
    with open(calls_cpp_path, "w", encoding="utf-8") as f:
        f.write(calls_cpp)
    print("  [ok] wild-phone calls.cpp history, missed call notifications & Pim contacts")

    # 5. DialerPage.qml: 3-tab Obsidian Glass Phone app (Клавиатура / Журнал / Контакты)
    dialer_qml = os.path.join(pkg, "qml", "DialerPage.qml")
    with open(dialer_qml, "w", encoding="utf-8") as f:
        f.write(
            """import QtQuick
import Wild.Ui
import WildPhone.Backend

// Wild OS Phone (begonia): 3-tab Midnight Obsidian Glass dialer, call log (missed + recent),
// and Pim contacts. In emergency mode only the bare emergency dialer is shown.
Item {
    id: page
    property Item pageStack
    property string number
    property bool emergency: false
    signal cancelled()
    readonly property var emergencyNumbers: ["112", "999", "911", "000", "08", "110", "118", "119", "100", "101", "102",
                                             "103", "108", "111", "117", "120", "122", "190", "192", "193", "197"]
    property var info: ({})
    readonly property var contactNumbers: (info.contacts || []).map(c => c.number.replace(/[^0-9+]/g, ""))
    readonly property bool isEmergencyNumber: emergencyNumbers.indexOf(number) >= 0
                                              || contactNumbers.indexOf(number.replace(/[^0-9+]/g, "")) >= 0

    readonly property real boardTop: Theme.topInset - Theme.u(Theme.statusBar)
    readonly property bool canCall: (Modem.ready || Platform.demo) && number.length > 0 && (!emergency || isEmergencyNumber)
    property int tab: 0 // 0 = Клавиатура, 1 = Журнал, 2 = Контакты
    property bool missedOnly: false

    focus: true
    Keys.onPressed: (e) => {
        if (page.tab !== 0 && !page.emergency) return
        if (/^[0-9*#+]$/.test(e.text)) { page.add(e.text); e.accepted = true }
        else if (e.key === Qt.Key_Backspace) { page.number = page.number.slice(0, -1); e.accepted = true }
        else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { page.call(); e.accepted = true }
    }

    function add(k) { number = (number + k).slice(0, 20) }
    function call() { if (canCall) Calls.dial(number) }
    function callNumber(num) {
        if (!num || num.length === 0) return
        number = num
        if (Modem.ready || Platform.demo) Calls.dial(num)
        else tab = 0
    }
    function fmtDur(sec) {
        if (!sec || sec <= 0) return ""
        const m = Math.floor(sec / 60), s = sec % 60
        return (m > 0 ? m + " мин " : "") + s + " с"
    }

    onTabChanged: {
        if (tab === 1) {
            Calls.refreshHistory()
            Calls.markHistorySeen()
        } else if (tab === 2) {
            Calls.refreshContacts(contactQuery.text)
        }
    }

    Rectangle {
        anchors.fill: parent
        color: Theme.bgApp
    }

    // Emergency header
    Item {
        visible: page.emergency
        x: Theme.u(16)
        y: page.boardTop + Theme.u(54)
        width: parent.width - 2 * x
        height: Theme.u(44)
        RoundButton {
            icon: "close"
            iconSize: 18
            onClicked: page.cancelled()
            Accessible.name: "Отмена"
        }
        Label {
            anchors.centerIn: parent
            text: "Экстренный вызов"
            size: 17
            weight: 600
            color: Theme.textDestructive
        }
        RoundButton {
            anchors.right: parent.right
            visible: !!page.info.contacts
            icon: "info"
            iconSize: 20
            onClicked: infoPage.open = true
            Accessible.name: "Экстренные данные"
        }
    }

    // ===== TAB 0: DIALPAD =====
    Column {
        visible: page.emergency || page.tab === 0
        anchors.horizontalCenter: parent.horizontalCenter
        y: page.boardTop + Theme.u(page.emergency ? 110 : 76)
        width: parent.width

        Label {
            width: parent.width
            height: Theme.u(52)
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            text: page.number.length > 0 ? page.number : " "
            size: page.number.length > 13 ? 26 : 34
            weight: 300
            tracking: 0.02
            font.features: { "tnum": 1 }
            elide: Text.ElideLeft
        }
        Label {
            width: parent.width
            height: Theme.u(22)
            horizontalAlignment: Text.AlignHCenter
            text: !Modem.ready && !Platform.demo ? Modem.status
                : page.emergency && page.number.length > 0 && !page.isEmergencyNumber ? "Только экстренные номера"
                : page.emergency ? "Нажмите зелёную кнопку для экстренного вызова"
                : page.number.length > 0 ? "Нажмите зелёную кнопку для звонка"
                : (Modem.operatorName.length > 0 ? Modem.operatorName + " · Введите номер" : "Введите номер")
            size: 13
            color: Theme.textSecondary
        }
        Item { width: 1; height: Theme.u(18) }

        Grid {
            anchors.horizontalCenter: parent.horizontalCenter
            columns: 3
            rowSpacing: Theme.u(14)
            columnSpacing: Theme.u(18)
            Repeater {
                model: [["1", ""], ["2", "АБВГ"], ["3", "ДЕЖЗ"], ["4", "ИЙКЛ"], ["5", "МНОП"], ["6", "РСТУ"],
                        ["7", "ФХЦЧ"], ["8", "ШЩЪЫ"], ["9", "ЬЭЮЯ"], ["*", ""], ["0", "+"], ["#", ""]]
                delegate: DialKey {
                    required property var modelData
                    digit: modelData[0]
                    letters: modelData[1]
                    onPressed: { Platform.playKeyTone(digit); page.add(digit) }
                    onHeld: if (digit === "0") page.add("+")
                }
            }
        }

        Item { width: 1; height: Theme.u(18) }

        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: Theme.u(44)
            Item { width: Theme.u(44); height: Theme.u(74) }
            Rectangle {
                width: Theme.u(74)
                height: width
                radius: Theme.cornerFor(width)
                color: "#2fbf71"
                opacity: page.canCall ? 1 : 0.4
                Accessible.role: Accessible.Button
                Accessible.name: "Позвонить"
                Icon {
                    anchors.centerIn: parent
                    path: "M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"
                    filled: true
                    size: 28
                }
                Pressable {
                    anchors.fill: parent
                    radius: Theme.cornerFor(width)
                    enabled: page.canCall
                    onClicked: page.call()
                }
            }
            Item {
                width: Theme.u(44)
                height: Theme.u(74)
                opacity: page.number.length > 0 ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.fadeMs } }
                Icon {
                    anchors.centerIn: parent
                    path: "M21 5H9l-6 7 6 7h12a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1zM17 9l-5 6M12 9l5 6"
                    size: 24
                }
                MouseArea {
                    anchors.fill: parent
                    enabled: page.number.length > 0
                    onClicked: page.number = page.number.slice(0, -1)
                    onPressAndHold: page.number = ""
                }
            }
        }
    }

    // ===== TAB 1: CALL HISTORY & MISSED CALLS =====
    Item {
        visible: !page.emergency && page.tab === 1
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: tabBar.top

        Item {
            id: histHeader
            width: parent.width
            y: Theme.topInset + Theme.u(16)
            height: Theme.u(44)
            Label {
                x: Theme.u(20)
                anchors.verticalCenter: parent.verticalCenter
                text: "Журнал"
                size: 28
                weight: 600
            }
            Rectangle {
                visible: Calls.history.length > 0
                anchors.right: parent.right
                anchors.rightMargin: Theme.u(18)
                anchors.verticalCenter: parent.verticalCenter
                height: Theme.u(34)
                width: clearLbl.implicitWidth + Theme.u(22)
                radius: Theme.u(17)
                color: Theme.card
                Label {
                    id: clearLbl
                    anchors.centerIn: parent
                    text: "Очистить"
                    size: 13
                    color: Theme.textSecondary
                }
                Pressable {
                    anchors.fill: parent
                    radius: parent.radius
                    onClicked: Calls.clearHistory()
                }
            }
        }

        Row {
            id: histFilters
            x: Theme.u(20)
            anchors.top: histHeader.bottom
            anchors.topMargin: Theme.u(10)
            spacing: Theme.u(8)
            Repeater {
                model: [{ label: "Все", missed: false }, { label: "Пропущенные", missed: true }]
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool sel: page.missedOnly === modelData.missed
                    height: Theme.u(34)
                    width: flbl.implicitWidth + Theme.u(24)
                    radius: Theme.u(17)
                    color: sel ? Theme.accent : Theme.card
                    Label {
                        id: flbl
                        anchors.centerIn: parent
                        text: modelData.label
                        size: 13
                        weight: 600
                        color: sel ? Theme.accentInk : Theme.textPrimary
                    }
                    Pressable {
                        anchors.fill: parent
                        radius: parent.radius
                        onClicked: page.missedOnly = modelData.missed
                    }
                }
            }
        }

        readonly property var filteredHistory: {
            const all = Calls.history || []
            return page.missedOnly ? all.filter(r => r.direction === "missed") : all
        }

        ListView {
            id: histList
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: histFilters.bottom
            anchors.topMargin: Theme.u(10)
            anchors.bottom: parent.bottom
            clip: true
            model: parent.filteredHistory
            delegate: Item {
                required property var modelData
                readonly property bool isMissed: modelData.direction === "missed"
                width: histList.width
                height: Theme.u(68)

                Rectangle {
                    id: dirBadge
                    x: Theme.u(18)
                    anchors.verticalCenter: parent.verticalCenter
                    width: Theme.u(40)
                    height: width
                    radius: Theme.u(14)
                    color: isMissed ? Qt.rgba(0.95, 0.28, 0.32, 0.18) : Theme.card
                    Label {
                        anchors.centerIn: parent
                        text: isMissed ? "✕" : (modelData.direction === "incoming" ? "↙" : "↗")
                        size: 17
                        weight: 700
                        color: isMissed ? "#ff5c63" : (modelData.direction === "incoming" ? "#34d399" : Theme.accent)
                    }
                }
                Column {
                    anchors.left: dirBadge.right
                    anchors.leftMargin: Theme.u(12)
                    anchors.right: timeCol.left
                    anchors.rightMargin: Theme.u(10)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.u(2)
                    Label {
                        width: parent.width
                        text: modelData.name || modelData.number
                        size: 16
                        weight: 600
                        color: isMissed ? "#ff5c63" : Theme.textPrimary
                        elide: Text.ElideRight
                    }
                    Label {
                        width: parent.width
                        readonly property string dtxt: page.fmtDur(modelData.duration)
                        text: (isMissed ? "Пропущенный" : (modelData.direction === "incoming" ? "Входящий" : "Исходящий"))
                              + (dtxt.length > 0 ? " · " + dtxt : "")
                              + (modelData.name !== modelData.number ? " · " + modelData.number : "")
                        size: 13
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                    }
                }
                Column {
                    id: timeCol
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(18)
                    anchors.verticalCenter: parent.verticalCenter
                    Label {
                        text: modelData.timeText || ""
                        size: 12
                        color: Theme.textSecondary
                    }
                }
                Rectangle {
                    anchors.left: parent.left
                    anchors.leftMargin: Theme.u(70)
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: Theme.surface2
                }
                Pressable {
                    anchors.fill: parent
                    onClicked: page.callNumber(modelData.number)
                }
            }
        }

        Column {
            visible: histList.count === 0
            anchors.centerIn: parent
            width: parent.width - Theme.u(72)
            spacing: Theme.u(6)
            Label {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: page.missedOnly ? "Нет пропущенных вызовов" : "Журнал вызовов пуст"
                size: 18
                weight: 600
            }
            Label {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: "Здесь будут отображаться все входящие, исходящие и пропущенные звонки."
                size: 14
                color: Theme.textSecondary
            }
        }
    }

    // ===== TAB 2: CONTACTS =====
    Item {
        visible: !page.emergency && page.tab === 2
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: tabBar.top

        Item {
            id: contHeader
            width: parent.width
            y: Theme.topInset + Theme.u(16)
            height: Theme.u(44)
            Label {
                x: Theme.u(20)
                anchors.verticalCenter: parent.verticalCenter
                text: "Контакты"
                size: 28
                weight: 600
            }
            Rectangle {
                anchors.right: parent.right
                anchors.rightMargin: Theme.u(18)
                anchors.verticalCenter: parent.verticalCenter
                height: Theme.u(36)
                width: addCLbl.implicitWidth + Theme.u(24)
                radius: Theme.u(18)
                color: Theme.accent
                Label {
                    id: addCLbl
                    anchors.centerIn: parent
                    text: "+ Новый"
                    size: 14
                    weight: 600
                    color: Theme.accentInk
                }
                Pressable {
                    anchors.fill: parent
                    radius: parent.radius
                    onClicked: Calls.openContactsApp()
                }
            }
        }

        Rectangle {
            id: contSearch
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: Theme.u(16)
            anchors.rightMargin: Theme.u(16)
            anchors.top: contHeader.bottom
            anchors.topMargin: Theme.u(10)
            height: Theme.u(46)
            radius: Theme.u(14)
            color: Theme.card
            Icon {
                id: cGlass
                x: Theme.u(14)
                anchors.verticalCenter: parent.verticalCenter
                name: "search"
                size: 18
                color: Theme.textSecondary
            }
            TextInput {
                id: contactQuery
                anchors.left: cGlass.right
                anchors.leftMargin: Theme.u(10)
                anchors.right: parent.right
                anchors.rightMargin: Theme.u(14)
                anchors.verticalCenter: parent.verticalCenter
                color: Theme.textPrimary
                font.family: Theme.fontUi
                font.pixelSize: Theme.fs(15)
                onTextChanged: Calls.refreshContacts(text)
                Label {
                    visible: contactQuery.text.length === 0
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Поиск контактов"
                    size: 15
                    color: Theme.textSecondary
                }
            }
        }

        ListView {
            id: contList
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: contSearch.bottom
            anchors.topMargin: Theme.u(8)
            anchors.bottom: parent.bottom
            clip: true
            model: Calls.contacts
            delegate: Item {
                required property var modelData
                width: contList.width
                height: Theme.u(64)
                Avatar {
                    id: cAv
                    x: Theme.u(18)
                    anchors.verticalCenter: parent.verticalCenter
                    name: modelData.name || "?"
                    size: 42
                }
                Column {
                    anchors.left: cAv.right
                    anchors.leftMargin: Theme.u(12)
                    anchors.right: parent.right
                    anchors.rightMargin: Theme.u(18)
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: Theme.u(2)
                    Label {
                        width: parent.width
                        text: modelData.name
                        size: 16
                        weight: 600
                        elide: Text.ElideRight
                    }
                    Label {
                        width: parent.width
                        text: modelData.number || "Нет номера"
                        size: 13
                        color: Theme.textSecondary
                        elide: Text.ElideRight
                    }
                }
                Rectangle {
                    anchors.left: parent.left
                    anchors.leftMargin: Theme.u(72)
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: Theme.surface2
                }
                Pressable {
                    anchors.fill: parent
                    onClicked: if (modelData.number) page.callNumber(modelData.number)
                }
            }
        }

        Column {
            visible: contList.count === 0
            anchors.centerIn: parent
            width: parent.width - Theme.u(72)
            spacing: Theme.u(10)
            Label {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: "Контактов пока нет"
                size: 18
                weight: 600
            }
            Label {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: "Нажмите «+ Новый», чтобы добавить контакт или импортировать vCard."
                size: 14
                color: Theme.textSecondary
            }
        }
    }

    // ===== BOTTOM TAB BAR =====
    Rectangle {
        id: tabBar
        visible: !page.emergency
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Theme.u(62) + Math.max(Theme.bottomInset, Theme.u(10))
        color: Theme.card
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: 1
            color: Theme.surface2
        }
        Row {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: Theme.u(62)
            Repeater {
                model: [
                    { idx: 0, title: "Клавиатура", icon: "apps" },
                    { idx: 1, title: "Журнал", icon: "timer" },
                    { idx: 2, title: "Контакты", icon: "person" }
                ]
                delegate: Item {
                    required property var modelData
                    readonly property bool active: page.tab === modelData.idx
                    width: tabBar.width / 3
                    height: parent.height
                    Column {
                        anchors.centerIn: parent
                        spacing: Theme.u(4)
                        Icon {
                            anchors.horizontalCenter: parent.horizontalCenter
                            name: modelData.icon
                            size: 20
                            color: modelData.idx === 1 && Calls.missedCount > 0 && !active
                                   ? "#ff5c63" : (active ? Theme.accent : Theme.textSecondary)
                        }
                        Label {
                            anchors.horizontalCenter: parent.horizontalCenter
                            text: modelData.idx === 1 && Calls.missedCount > 0
                                  ? modelData.title + " (" + Calls.missedCount + ")"
                                  : modelData.title
                            size: 12
                            weight: active ? 600 : 500
                            color: modelData.idx === 1 && Calls.missedCount > 0 && !active
                                   ? "#ff5c63" : (active ? Theme.accent : Theme.textSecondary)
                        }
                    }
                    Pressable {
                        anchors.fill: parent
                        onClicked: page.tab = modelData.idx
                    }
                }
            }
        }
    }

    EmergencyInfo {
        id: infoPage
        anchors.fill: parent
        info: page.info
        onCallRequested: (number) => {
            open = false
            page.number = number
            page.call()
        }
    }
}
"""
        )
    print("  [ok] wild-phone DialerPage.qml 3-tab UI (Клавиатура / Журнал / Контакты)")


def patch_wild_messages(root: str):
    pkg = os.path.join(root, "packages", "wild-messages")
    print("[patch-wild-telephony] Patching wild-messages...")
    patch_modem_cpp(os.path.join(pkg, "src", "modem.cpp"), "wild-messages")

    # Resolve contact names from org.wildos.Pim.Contacts in Store
    store_cpp = os.path.join(pkg, "src", "store.cpp")
    replace_exact(
        store_cpp,
        """#include <QStandardPaths>""",
        """#include <QDBusArgument>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusVariant>
#include <QStandardPaths>

namespace {
QVariant msgPimPlain(const QVariant &v);
QVariant msgPimRead(const QDBusArgument &arg)
{
    if (arg.currentType() == QDBusArgument::BasicType) return arg.asVariant();
    if (arg.currentType() == QDBusArgument::VariantType) { QDBusVariant dv; arg >> dv; return msgPimPlain(dv.variant()); }
    if (arg.currentType() == QDBusArgument::MapType) {
        QVariantMap m;
        arg.beginMap();
        while (!arg.atEnd()) { arg.beginMapEntry(); QString k; arg >> k; m.insert(k, msgPimRead(arg)); arg.endMapEntry(); }
        arg.endMap();
        return m;
    }
    return {};
}
QVariant msgPimPlain(const QVariant &v)
{
    if (v.metaType() == QMetaType::fromType<QDBusVariant>()) return msgPimPlain(v.value<QDBusVariant>().variant());
    if (v.metaType() == QMetaType::fromType<QDBusArgument>()) return msgPimRead(v.value<QDBusArgument>());
    return v;
}
QString lookupSmsContactName(const QString &number)
{
    const QString n = number.trimmed();
    if (n.isEmpty()) return {};
    auto msg = QDBusMessage::createMethodCall(
        QStringLiteral("org.wildos.Pim"), QStringLiteral("/org/wildos/Pim"),
        QStringLiteral("org.wildos.Pim.Contacts"), QStringLiteral("Lookup"));
    msg << n;
    const QDBusMessage r = QDBusConnection::sessionBus().call(msg, QDBus::Block, 1000);
    if (r.type() != QDBusMessage::ReplyMessage || r.arguments().isEmpty()) return {};
    return msgPimPlain(r.arguments().first()).toMap().value(QStringLiteral("name")).toString().trimmed();
}
} // namespace""",
        "wild-messages store.cpp Pim lookup helper",
    )
    replace_exact(
        store_cpp,
        """    q.prepare("INSERT INTO threads (number, updated) VALUES (?, ?)");
    q.addBindValue(number);
    q.addBindValue(QDateTime::currentSecsSinceEpoch());""",
        """    const QString cname = lookupSmsContactName(number);
    q.prepare("INSERT INTO threads (number, name, updated) VALUES (?, ?, ?)");
    q.addBindValue(number);
    q.addBindValue(cname);
    q.addBindValue(QDateTime::currentSecsSinceEpoch());""",
        "wild-messages store.cpp resolve contact name on new SMS thread",
    )
    replace_exact(
        store_cpp,
        """    if (t.secsTo(now) < 60) return tr("now");
    if (t.date() == now.date()) return locale.toString(t.time(), "HH:mm");
    if (t.date() == now.date().addDays(-1)) return tr("Yesterday");""",
        """    if (t.secsTo(now) < 60) return QStringLiteral("сейчас");
    if (t.date() == now.date()) return locale.toString(t.time(), "HH:mm");
    if (t.date() == now.date().addDays(-1)) return QStringLiteral("Вчера");""",
        "wild-messages store.cpp Russian shortTime",
    )
    replace_exact(
        store_cpp,
        """        r.name = q.value(1).toString();
        r.number = q.value(2).toString();
        r.unread = q.value(3).toInt();
        r.last = (q.value(5).toInt() ? tr("You: ") : QString()) + q.value(4).toString();""",
        """        r.name = q.value(1).toString();
        r.number = q.value(2).toString();
        if (r.name == r.number) {
            const QString cn = lookupSmsContactName(r.number);
            if (!cn.isEmpty()) r.name = cn;
        }
        r.unread = q.value(3).toInt();
        r.last = (q.value(5).toInt() ? QStringLiteral("Вы: ") : QString()) + q.value(4).toString();""",
        "wild-messages store.cpp live contact name & Russian 'Вы:'",
    )
    replace_exact(
        store_cpp,
        """            const QString day = r.time.date() == QDate::currentDate() ? tr("Today")
                : r.time.date() == QDate::currentDate().addDays(-1) ? tr("Yesterday")""",
        """            const QString day = r.time.date() == QDate::currentDate() ? QStringLiteral("Сегодня")
                : r.time.date() == QDate::currentDate().addDays(-1) ? QStringLiteral("Вчера")""",
        "wild-messages store.cpp Russian Today/Yesterday",
    )


def main():
    if len(sys.argv) < 2:
        print("Usage: patch-wild-telephony.py <wildos-mobile-repo-dir>", file=sys.stderr)
        sys.exit(1)
    root = sys.argv[1]
    patch_wild_phone(root)
    patch_wild_messages(root)
    print("[patch-wild-telephony] ALL PATCHES APPLIED OK")


if __name__ == "__main__":
    main()

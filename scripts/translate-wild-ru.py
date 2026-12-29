#!/usr/bin/env python3
"""Safely translate visible UI string literals in wild-shell & wild-settings QML files to Russian.

Only replaces exact quoted literals assigned to safe UI text properties
(text, title, subtitle, placeholderText, label, description, heading, summary,
buttonText, confirmText, cancelText, okText, emptyTitle, emptyText) or inside qsTr("...").
"""
import glob
import os
import re
import sys

RU_MAP = {
    # Common actions & labels
    "Settings": "Настройки",
    "Back": "Назад",
    "Cancel": "Отмена",
    "Done": "Готово",
    "Save": "Сохранить",
    "Close": "Закрыть",
    "Open": "Открыть",
    "Delete": "Удалить",
    "Remove": "Удалить",
    "Add": "Добавить",
    "Edit": "Изменить",
    "Search": "Поиск",
    "Search apps": "Поиск приложений",
    "Search settings": "Поиск в настройках",
    "Try again": "Повторить",
    "Retry": "Повторить",
    "Skip": "Пропустить",
    "Next": "Далее",
    "Continue": "Продолжить",
    "Finish": "Завершить",
    "Confirm": "Подтвердить",
    "Allow": "Разрешить",
    "Deny": "Запретить",
    "Yes": "Да",
    "No": "Нет",
    "On": "Вкл",
    "Off": "Выкл",
    "Enabled": "Включено",
    "Disabled": "Выключено",
    "Unknown": "Неизвестно",
    "None": "Нет",
    "Default": "По умолчанию",
    "Automatic": "Автоматически",
    "Manual": "Вручную",
    "Connected": "Подключено",
    "Disconnected": "Отключено",
    "Connecting...": "Подключение...",
    "Connecting": "Подключение",
    "Not connected": "Не подключено",
    "Loading...": "Загрузка...",
    "Loading": "Загрузка",
    "Turn on": "Включить",
    "Turn off": "Выключить",
    "Restart": "Перезагрузить",
    "Power off": "Выключить",
    "Shut down": "Выключить",
    "Lock": "Заблокировать",
    "Unlock": "Разблокировать",
    "Emergency": "Экстренный",
    "Clear": "Очистить",
    "Clear all": "Очистить всё",
    "Forget": "Забыть",
    "Pair": "Подключить",
    "Connect": "Подключить",
    "Disconnect": "Отключить",
    "Reset": "Сбросить",
    "Apply": "Применить",
    "Update": "Обновить",
    "Install": "Установить",
    "Uninstall": "Удалить",
    "Share": "Поделиться",
    "Copy": "Копировать",
    "Paste": "Вставить",
    "More": "Ещё",
    "About": "О системе",
    "Version": "Версия",
    "Status": "Статус",
    "Name": "Имя",
    "Password": "Пароль",
    "Show password": "Показать пароль",

    # Lock screen & PIN
    "Enter PIN": "Введите PIN",
    "Wrong PIN": "Неверный PIN",
    "Incorrect PIN": "Неверный PIN",
    "Swipe up to unlock": "Смахните вверх для разблокировки",
    "Try again in": "Повторите через",
    "Change PIN": "Сменить PIN",
    "Current PIN": "Текущий PIN",
    "New PIN": "Новый PIN",
    "Confirm PIN": "Повторите PIN",
    "PIN": "PIN-код",
    "Fingerprint": "Отпечаток",
    "Security": "Безопасность",

    # Shell: Home, Controls, Quick Settings, Recents, Notifications
    "All apps": "Все приложения",
    "Apps": "Приложения",
    "No apps": "Нет приложений",
    "No notifications": "Нет уведомлений",
    "Notifications": "Уведомления",
    "Notification history": "История уведомлений",
    "Quick settings": "Быстрые настройки",
    "Controls": "Управление",
    "Edit controls": "Изменить кнопки",
    "Brightness": "Яркость",
    "Auto-brightness": "Автояркость",
    "Volume": "Громкость",
    "Sound": "Звук",
    "Sound and vibration": "Звук и вибрация",
    "Vibration": "Вибрация",
    "Silent": "Без звука",
    "Vibrate": "Вибрация",
    "Ring": "Звонок",
    "Media": "Медиа",
    "Alarm": "Будильник",
    "Nothing playing": "Ничего не играет",
    "Tap to open Music": "Нажмите для музыки",
    "Favourites": "Избранное",
    "Add from Contacts": "Добавить из контактов",
    "Weather": "Погода",
    "Timer": "Таймер",
    "Do Not Disturb": "Не беспокоить",
    "Rotation lock": "Блок. поворота",
    "Auto-rotate": "Автоповорот",
    "Torch": "Фонарик",
    "Flashlight": "Фонарик",
    "Aeroplane mode": "Режим полёта",
    "Airplane mode": "Режим полёта",
    "Night light": "Ночной свет",
    "Dark mode": "Тёмная тема",
    "Light mode": "Светлая тема",
    "Battery saver": "Энергосбережение",
    "Power saver": "Энергосбережение",
    "Screenshot": "Снимок экрана",
    "Screen record": "Запись экрана",
    "Location": "Геолокация",
    "Microphone": "Микрофон",
    "Camera": "Камера",
    "Recent apps": "Недавние",
    "No open apps": "Нет открытых приложений",
    "Close all": "Закрыть все",
    "Add widget": "Добавить виджет",
    "Remove widget": "Убрать виджет",
    "Widgets": "Виджеты",

    # Settings categories & pages
    "Internet": "Интернет",
    "Wi-Fi": "Wi-Fi",
    "Saved networks": "Сохранённые сети",
    "Available networks": "Доступные сети",
    "Mobile network": "Мобильная сеть",
    "Mobile networks": "Мобильные сети",
    "Mobile data": "Мобильные данные",
    "Hotspot": "Точка доступа",
    "Bluetooth": "Bluetooth",
    "Connected devices": "Подключённые устройства",
    "Pair new device": "Подключить устройство",
    "Devices": "Устройства",
    "Display": "Экран",
    "Wallpaper": "Обои",
    "Screen timeout": "Время отключения экрана",
    "Text size": "Размер шрифта",
    "Font size": "Размер шрифта",
    "Theme": "Тема",
    "Appearance": "Оформление",
    "Battery": "Батарея",
    "Charging": "Зарядка",
    "Storage": "Хранилище",
    "Memory": "Память",
    "Privacy": "Конфиденциальность",
    "Permissions": "Разрешения",
    "App info": "О приложении",
    "Default apps": "Приложения по умолчанию",
    "Language": "Язык",
    "Languages": "Языки",
    "Language and region": "Язык и регион",
    "Keyboard": "Клавиатура",
    "On-screen keyboard": "Экранная клавиатура",
    "Date and time": "Дата и время",
    "Date & time": "Дата и время",
    "Time zone": "Часовой пояс",
    "24-hour format": "24-часовой формат",
    "Gestures": "Жесты",
    "Accessibility": "Спец. возможности",
    "System": "Система",
    "Network and internet": "Сеть и интернет",
    "Connected devices": "Подключённые устройства",
    "Apps and notifications": "Приложения и уведомления",
    "Notifications": "Уведомления",
    "Wallpaper and style": "Обои и стиль",
    "Wallpaper & style": "Обои и стиль",
    "Display and brightness": "Экран и яркость",
    "Sound and vibration": "Звук и вибрация",
    "Hotspot and tethering": "Точка доступа и модем",
    "Data Saver": "Экономия трафика",
    "Private DNS": "Частный DNS",
    "VPN": "VPN",
    "Connection preferences": "Параметры подключения",
    "Safety and emergency": "Безопасность и ЧС",
    "Security and privacy": "Безопасность и защита",
    "Accounts": "Аккаунты",
    "Passwords and accounts": "Пароли и аккаунты",
    "Desktop mode": "Режим рабочего стола",
    "Wild OS PC": "ПК с Wild OS",
    "Backup and restore": "Резервная копия",
    "Reset options": "Сброс настроек",
    "Software update": "Обновление системы",
    "System update": "Обновление системы",
    "Developer options": "Для разработчиков",
    "Updates": "Обновления",
    "Software updates": "Обновления системы",
    "Check for updates": "Проверить обновления",
    "Up to date": "Система обновлена",
    "Backup": "Резервная копия",
    "Restore": "Восстановить",
    "About phone": "О телефоне",
    "About this phone": "О телефоне",
    "Device name": "Имя устройства",
    "Legal": "Правовая информация",
    "Modes": "Режимы",
    "Schedule": "Расписание",
    "Protection": "Защита",
    "Store": "Магазин",
    "Get apps": "Приложения",
    "Photos": "Фото",
    "Contacts": "Контакты",
    "Messages": "Сообщения",
    "Phone": "Телефон",
    "Files": "Файлы",
    "Clock": "Часы",
    "Welcome": "Добро пожаловать",

    # UpdatesPage.qml
    "Updates are not set up": "Обновления не настроены",
    "Checking for updates": "Проверка обновлений...",
    "Installing the update": "Установка обновления...",
    "Downloading the update": "Загрузка обновления...",
    "Restart to update": "Перезагрузите для обновления",
    "Couldn't check for updates": "Не удалось проверить обновления",
    "Update available": "Доступно обновление",
    "Back on the previous version": "Возврат к предыдущей версии",
    "Not checked yet": "Ещё не проверялось",
    "Wild OS is up to date": "Система обновлена",
    "This build of Wild OS does not update itself.": "Эта сборка не обновляется автоматически.",
    "You can keep using the phone while it installs.": "Можно пользоваться телефоном во время установки.",
    "Check now": "Проверить сейчас",
    "Restart now": "Перезагрузить сейчас",
    "Later": "Позже",

    # wild-keyboard SettingsPanel.qml
    "Suggestions": "Подсказки",
    "Fix typos on space": "Исправлять опечатки пробелом",
    "Swipe to type": "Ввод свайпом",
    "Capital at the start of a sentence": "Заглавная буква в начале предложения",
    "Full stop on two spaces": "Точка по двойному пробелу",
    "Learn new words": "Запоминать новые слова",
    "Tick on each key": "Отклик при нажатии",
}

PROP_NAMES = (
    "text|title|subtitle|placeholder|placeholderText|label|description|heading|summary|"
    "buttonText|confirmText|cancelText|okText|emptyTitle|emptyText|caption|hint"
)
PROP_RE = re.compile(
    rf'(\b(?:{PROP_NAMES})\s*:\s*")([^"\\]+)(")'
)
QSTR_RE = re.compile(r'(\bqsTr\(\s*")([^"\\]+)("\s*\))')


def replace_match(m):
    prefix, val, suffix = m.group(1), m.group(2), m.group(3)
    if val in RU_MAP:
        return prefix + RU_MAP[val] + suffix
    return m.group(0)


def translate_dir(path):
    files_changed = 0
    repls = 0
    for qml in sorted(glob.glob(os.path.join(path, "**", "*.qml"), recursive=True)):
        with open(qml, "r", encoding="utf-8") as f:
            orig = f.read()

        def count_replace(m):
            nonlocal repls
            new = replace_match(m)
            if new != m.group(0):
                repls += 1
            return new

        updated = PROP_RE.sub(count_replace, orig)
        updated = QSTR_RE.sub(count_replace, updated)
        if updated != orig:
            with open(qml, "w", encoding="utf-8") as f:
                f.write(updated)
            files_changed += 1
    print(f"{path}: changed {files_changed} files, {repls} strings")


def patch_settings_tree(tree_js):
    if not os.path.isfile(tree_js):
        return
    with open(tree_js, "r", encoding="utf-8") as f:
        src = f.read()
    count = 0

    def tr_title(m):
        nonlocal count
        prefix, val, suffix = m.group(1), m.group(2), m.group(3)
        if val in RU_MAP:
            count += 1
            return prefix + RU_MAP[val] + suffix
        return m.group(0)

    # Translate "title": "..." fields
    src = re.sub(r'("title"\s*:\s*")([^"\\]+)(")', tr_title, src)
    # Translate nav/link/tog/val/rad/sld/hdr row labels (first quoted arg after row type)
    # Skip "btn" so TreeStore.buttons lookup keys remain intact.
    row_re = re.compile(r'(\[\s*"(?:nav|link|tog|val|sld|hdr)"\s*,\s*")([^"\\]+)(")')
    src = row_re.sub(tr_title, src)
    # Translate simple status defaults in nav/val rows ("Off", "On", "None", "Automatic", etc.)
    def tr_status(m):
        nonlocal count
        val = m.group(2)
        if val in ("Off", "On", "None", "Automatic", "Default", "Unknown", "Connected", "Disconnected", "Not connected"):
            count += 1
            return m.group(1) + RU_MAP[val] + m.group(3)
        return m.group(0)

    src = re.sub(r'(,\s*")([^"\\]+)("\s*,\s*")', tr_status, src)
    with open(tree_js, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"Patched {count} Russian strings into {tree_js}")


def patch_homepage_updates(homepage_qml):
    if not os.path.isfile(homepage_qml):
        return
    with open(homepage_qml, "r", encoding="utf-8") as f:
        src = f.read()
    old = '["modes", "desktop", "system", "about"]'
    new = '["modes", "desktop", "system", "updates", "about"]'
    if old in src:
        src = src.replace(old, new)
        with open(homepage_qml, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"Added top-level 'updates' entry to {homepage_qml}")


def patch_keyboard_layouts(layouts_js):
    if not os.path.isfile(layouts_js):
        return
    with open(layouts_js, "r", encoding="utf-8") as f:
        src = f.read()
    changed = False
    if "ru:" not in src and 'pt: ["qwertyuiop", "asdfghjklç", "zxcvbnm"]' in src:
        src = src.replace(
            'pt: ["qwertyuiop", "asdfghjklç", "zxcvbnm"]',
            'pt: ["qwertyuiop", "asdfghjklç", "zxcvbnm"],\n    ru: ["йцукенгшщзх", "фывапролджэ", "ячсмитьбю"]',
        )
        changed = True
    if 'е: "ё"' not in src and 'a: "àáâäæãåā"' in src:
        src = src.replace(
            'a: "àáâäæãåā"',
            'е: "ё", ь: "ъ", a: "àáâäæãåā"',
        )
        changed = True
    if changed:
        with open(layouts_js, "w", encoding="utf-8") as f:
            f.write(src)
        print(f"Patched Russian ЙЦУКЕН layout into {layouts_js}")


if __name__ == "__main__":
    for d in sys.argv[1:]:
        if os.path.isdir(d):
            translate_dir(d)
        elif os.path.isfile(d) and d.endswith("Layouts.js"):
            patch_keyboard_layouts(d)
        elif os.path.isfile(d) and d.endswith("settings-tree.js"):
            patch_settings_tree(d)
        elif os.path.isfile(d) and d.endswith("HomePage.qml"):
            patch_homepage_updates(d)

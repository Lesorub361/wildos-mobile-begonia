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
}

PROP_NAMES = (
    "text|title|subtitle|placeholderText|label|description|heading|summary|"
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


if __name__ == "__main__":
    for d in sys.argv[1:]:
        if os.path.isdir(d):
            translate_dir(d)

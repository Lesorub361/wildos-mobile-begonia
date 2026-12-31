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
    "Drag to move · drag to the edge for a new page": "Тяните для переноса",
    "Computer": "Компьютер",
    "Not paired": "Не подключён",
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
    "Add widget": "Виджет",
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
    "Appearance": "Стиль",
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

    # Complete settings-tree.js coverage
    "Access point names": "Точки доступа (APN)",
    "Accessibility menu": "Меню спец. возможностей",
    "Adaptive brightness": "Адаптивная яркость",
    "Add users from lock screen": "Добавление с экрана блокировки",
    "Administrator access (sudo)": "Права администратора (sudo)",
    "Advanced": "Дополнительно",
    "Alarm sound": "Звук будильника",
    "Alarm vibration": "Вибрация будильника",
    "Alarms": "Будильники",
    "Alarms and other sounds": "Будильники и другие звуки",
    "Alarms and reminders": "Будильники и напоминания",
    "All files access": "Доступ ко всем файлам",
    "Allergies": "Аллергии",
    "Allow 2G": "Разрешить 2G",
    "Allow alerts": "Разрешить оповещения",
    "Allow local network discovery": "Обнаружение в локальной сети",
    "Allow multiple users": "Несколько пользователей",
    "Allowed": "Разрешено",
    "Always show time and info": "Всегда показывать время",
    "Always-on VPN": "Постоянный VPN",
    "Animation scale": "Масштаб анимации",
    "App access": "Доступ приложений",
    "App battery usage": "Расход батареи приложениями",
    "App data usage": "Трафик приложений",
    "App location permissions": "Доступ к геолокации",
    "App notifications": "Уведомления приложений",
    "Audio": "Аудио",
    "Audio adjustments": "Настройки звука",
    "Authenticator": "Аутентификатор",
    "Auto reboot": "Автоперезагрузка",
    "Auto-confirm": "Автоподтверждение",
    "Auto-confirm unlock": "Автоподтверждение разблокировки",
    "Auto-reply to texts": "Автоответ на SMS",
    "Auto-rotate screen": "Автоповорот экрана",
    "Autocorrect": "Автоисправление",
    "Autofill": "Автозаполнение",
    "Back sensitivity": "Чувствительность «Назад»",
    "Back up to": "Резервная копия в",
    "Back up to your own drive": "Копия на свой диск",
    "Band": "Диапазон",
    "Battery Saver": "Экономия заряда",
    "Battery health": "Состояние батареи",
    "Battery percentage": "Процент заряда",
    "Battery usage": "Расход батареи",
    "Bedtime": "Режим сна",
    "Bedtime mode": "Режим сна",
    "Block USB when locked": "Блокировать USB при блокировке",
    "Block connections without VPN": "Блокировать без VPN",
    "Block incoming connections": "Блокировать входящие",
    "Blood type": "Группа крови",
    "Bluetooth address": "Адрес Bluetooth",
    "Bluetooth scanning": "Поиск через Bluetooth",
    "Bluetooth tethering": "Модем по Bluetooth",
    "Bold text": "Жирный шрифт",
    "Browser": "Браузер",
    "Bubbles": "Пузырьки уведомлений",
    "Build": "Сборка",
    "Calculator": "Калькулятор",
    "Calendar events": "События календаря",
    "Calls": "Вызовы",
    "Calls and texts": "Звонки и сообщения",
    "Camera access": "Доступ к камере",
    "Camera with volume key": "Камера кнопкой громкости",
    "Captions": "Субтитры",
    "Car": "Автомобиль",
    "Carrier": "Оператор",
    "Cast": "Трансляция",
    "Charging sound": "Звук зарядки",
    "Charging sounds": "Звуки зарядки",
    "Colour and motion": "Цвет и движение",
    "Colour correction": "Коррекция цвета",
    "Colour inversion": "Инверсия цвета",
    "Colours": "Цвета",
    "Connected display": "Подключённый экран",
    "Conversations": "Переписки",
    "Customise": "Стиль",
    "Dark theme": "Тёмная тема",
    "Data warning": "Предупреждение о трафике",
    "Data warning and limit": "Лимит трафика",
    "Debugging": "Отладка",
    "Default print service": "Служба печати по умолчанию",
    "Device": "Устройство",
    "Device admin apps": "Администраторы устройства",
    "Device unlock": "Разблокировка устройства",
    "Dial pad tones": "Звуки набора номера",
    "Dim wallpaper": "Затемнять обои",
    "Display and touch": "Экран и сенсор",
    "Display over other apps": "Поверх других окон",
    "Display size": "Масштаб экрана",
    "Display size and text": "Размер экрана и текста",
    "Do not disturb": "Не беспокоить",
    "Documents": "Документы",
    "Double press power for camera": "Двойное нажатие для камеры",
    "Double tap to wake": "Двойное касание для пробуждения",
    "Download on mobile data": "Скачивать по мобильной сети",
    "Drawing": "Отрисовка",
    "Driving": "За рулём",
    "Earbuds": "Наушники",
    "Emergency SOS": "Экстренный вызов SOS",
    "Emergency alerts": "Экстренные оповещения",
    "Emergency contacts": "Экстренные контакты",
    "Emergency location": "Геолокация при ЧС",
    "Enable wireless display": "Беспроводной экран",
    "Encryption": "Шифрование",
    "End": "Конец",
    "Ethernet tethering": "Модем по Ethernet",
    "Exact alarm": "Точный будильник",
    "Exploit protection": "Защита от эксплойтов",
    "Extend compatibility": "Расширенная совместимость",
    "Extra dim": "Уменьшить яркость",
    "Extreme saver": "Максимальная экономия",
    "Extreme threats": "Чрезвычайные угрозы",
    "Files and media": "Файлы и медиа",
    "Firewall": "Брандмауэр",
    "First day of week": "Первый день недели",
    "Flash notifications": "Вспышка при уведомлении",
    "Flip to silence": "Перевернуть для тишины",
    "Focus": "Фокус",
    "Focus mode": "Режим фокусировки",
    "Follow typing": "Следовать за вводом",
    "General": "Общие",
    "Greyscale": "Оттенки серого",
    "Hardened memory": "Защита памяти",
    "Head tracking": "Отслеживание головы",
    "Hearing aid compatibility": "Совместимость со слух. аппаратами",
    "Hearing devices": "Слуховые аппараты",
    "Hide network": "Скрыть сеть",
    "High contrast text": "Высококонтрастный текст",
    "Home": "Рабочий стол",
    "Hostname": "Имя хоста",
    "Hotspot name": "Имя точки доступа",
    "Hotspot password": "Пароль точки доступа",
    "IP address": "IP-адрес",
    "Install certificates": "Установить сертификаты",
    "Install overnight while charging": "Ставить ночью на зарядке",
    "Install unknown apps": "Неизвестные источники",
    "Instant links": "Мгновенные ссылки",
    "Intensity": "Интенсивность",
    "Interaction": "Взаимодействие",
    "Interaction controls": "Управление взаимодействием",
    "Keep apps awake while charging": "Не усыплять на зарядке",
    "Keep phone screen on": "Не выключать экран",
    "Kernel": "Ядро",
    "Key popup": "Всплывающие клавиши",
    "Key sound": "Звук клавиш",
    "Key vibration": "Вибрация клавиш",
    "Keyboard vibration": "Вибрация клавиатуры",
    "Large mouse pointer": "Крупный курсор",
    "Last backup": "Последняя копия",
    "Last checked": "Последняя проверка",
    "Left and right balance": "Баланс каналов",
    "Legal information": "Правовая информация",
    "Lift to check phone": "Поднять для проверки",
    "Lift to wake": "Поднять для пробуждения",
    "Location services": "Службы геолокации",
    "Lock SIM": "Блокировка SIM",
    "Lock display": "Экран блокировки",
    "Lock screen": "Экран блокировки",
    "Lockdown in power menu": "Блокировка в меню питания",
    "Look": "Внешний вид",
    "Magnification": "Увеличение",
    "Magnification shortcut": "Ярлык увеличения",
    "Mail": "Почта",
    "Maps": "Карты",
    "Medical information": "Медкарта",
    "Medications": "Лекарства",
    "Microphone access": "Доступ к микрофону",
    "Missing child alerts": "Поиск пропавших детей",
    "Mobile": "Мобильная сеть",
    "Model": "Модель",
    "Modify system settings": "Изменение системных настроек",
    "Mono audio": "Монозвук",
    "Most used": "Часто используемые",
    "Multiple users": "Несколько пользователей",
    "Music": "Музыка",
    "Navigation mode": "Режим навигации",
    "Nearby": "Рядом",
    "Nearby devices": "Устройства рядом",
    "Nearby sharing": "Обмен рядом",
    "Network": "Сеть",
    "Network access": "Доступ к сети",
    "Network access per app": "Сеть по приложениям",
    "Network preferences": "Настройки сети",
    "Night Light": "Ночная подсветка",
    "No device admin apps": "Нет администраторов устройства",
    "No unused apps": "Нет неиспользуемых",
    "Non-carrier data usage": "Трафик вне оператора",
    "Not allowed": "Запрещено",
    "Notes": "Заметки",
    "Nothing received yet": "Пока ничего не получено",
    "Notification access": "Доступ к уведомлениям",
    "Notification cooldown": "Пауза уведомлений",
    "Notification dot on app icon": "Точка на иконке приложения",
    "Notification sound": "Звук уведомлений",
    "Notification vibration": "Вибрация уведомлений",
    "Notifications on lock screen": "На экране блокировки",
    "Notify about public networks": "Уведомлять об открытых сетях",
    "Numbers": "Числа",
    "Office": "Офис",
    "Open Wallpaper and style": "Открыть обои и стиль",
    "Opening links": "Открытие ссылок",
    "Options": "Параметры",
    "Other": "Другое",
    "Passkeys": "Ключи доступа",
    "Passwords": "Пароли",
    "Pause activity if unused": "Останавливать при простое",
    "People": "Люди",
    "Permission manager": "Диспетчер разрешений",
    "Personal mail": "Личная почта",
    "Phone number": "Номер телефона",
    "Phone ringtone": "Рингтон телефона",
    "Picture-in-picture": "Картинка в картинке",
    "Pictures": "Фото",
    "Pin player in pulldown": "Закрепить плеер в шторке",
    "Play alarm sound": "Воспроизводить будильник",
    "Pointer location": "Координаты касаний",
    "Power button ends call": "Питание завершает вызов",
    "Preferred network type": "Предпочитаемый тип сети",
    "Prevent accidental touches": "Защита от случайных касаний",
    "Printing": "Печать",
    "Priority": "Приоритет",
    "Private address for each network": "Случайный MAC для сети",
    "Received files": "Полученные файлы",
    "Recent": "Недавние",
    "Recent access": "Недавний доступ",
    "Recently dismissed": "Недавно скрытые",
    "Recently opened": "Недавно открытые",
    "Reduce motion": "Уменьшить анимации",
    "Regional preferences": "Региональные настройки",
    "Release channel": "Канал обновлений",
    "Reminders": "Напоминания",
    "Remove animations": "Отключить анимации",
    "Repeat callers": "Повторные звонки",
    "Resolution": "Разрешение",
    "Resume after restart": "Продолжить после перезагрузки",
    "Ring and notifications": "Звонок и уведомления",
    "Ring vibration": "Вибрация звонка",
    "Roaming": "Роуминг",
    "SIM PIN": "PIN-код SIM",
    "SIMs": "SIM-карты",
    "SSH server": "Сервер SSH",
    "Saved": "Сохранённые",
    "Saved devices": "Сохранённые устройства",
    "Scan for networks when Wi-Fi is off": "Поиск сетей при выкл. Wi-Fi",
    "Schedules": "Расписание",
    "Scramble PIN layout": "Перемешивать кнопки PIN",
    "Screen": "Экран",
    "Screen lock": "Блокировка экрана",
    "Screen lock sound": "Звук блокировки",
    "Screen protector mode": "Режим защитного стекла",
    "Screen reader": "Чтение экрана",
    "Screen time": "Экранное время",
    "Security update": "Обновление безопасности",
    "See all 42 apps": "Показать все приложения",
    "Select network automatically": "Выбирать сеть автоматически",
    "Select to speak": "Озвучивание выбранного",
    "Sensitive notifications": "Скрывать личные уведомления",
    "Sensors": "Датчики",
    "Sensors access": "Доступ к датчикам",
    "Set a schedule": "Задать расписание",
    "Set data limit": "Лимит трафика",
    "Set data warning": "Предупреждение о трафике",
    "Set time automatically": "Автоопределение времени",
    "Set time zone automatically": "Авточасовой пояс",
    "Severe threats": "Серьёзные угрозы",
    "Share location": "Делиться геолокацией",
    "Show captions": "Показывать субтитры",
    "Show clipboard access": "Уведомлять о буфере обмена",
    "Show controls": "Показывать управление",
    "Show frame rate": "Показывать FPS",
    "Show layout bounds": "Показывать границы макета",
    "Show media player": "Показывать плеер",
    "Show notifications on PC": "Уведомления на ПК",
    "Show on lock screen": "На экране блокировки",
    "Show passwords": "Показывать пароли",
    "Show player on lock screen": "Плеер на экране блокировки",
    "Show taps": "Показывать касания",
    "Show texts on PC": "SMS на ПК",
    "Silence notifications": "Беззвучные уведомления",
    "Since full charge": "С полной зарядки",
    "Snooze notifications": "Откладывать уведомления",
    "Sounds": "Звуки",
    "Spatial audio": "Пространственный звук",
    "Speaker": "Динамик",
    "Special app access": "Особый доступ",
    "Start": "Начало",
    "Start when a display is connected": "Запускать при подключении экрана",
    "Storage manager": "Менеджер памяти",
    "Strength": "Сила",
    "Swipe for notifications on fingerprint": "Свайп по сканеру для шторки",
    "Swipe typing": "Ввод свайпами",
    "Sync app data automatically": "Автосинхронизация данных",
    "System certificates": "Системные сертификаты",
    "Tap to wake": "Касание для пробуждения",
    "Team chat": "Командный чат",
    "Temperature": "Температура",
    "Test alerts": "Тестовые оповещения",
    "Text and size": "Текст и размер",
    "Texts": "Сообщения",
    "This cycle": "Этот цикл",
    "This device": "Это устройство",
    "This month": "Этот месяц",
    "Time to take action": "Время на действие",
    "Today": "Сегодня",
    "Touch and hold delay": "Задержка удержания",
    "Touch feedback": "Отклик на касание",
    "Touch sounds": "Звуки касаний",
    "Trash": "Корзина",
    "Trigger": "Триггер",
    "Trusted credentials": "Доверенные сертификаты",
    "Turn off Bluetooth when idle": "Выключать Bluetooth в простое",
    "Turn off automatically": "Выключать автоматически",
    "Turn off when charged": "Выключать при зарядке",
    "Turn on Wi-Fi automatically": "Включать Wi-Fi автоматически",
    "Turn on when connected to car": "Включать в автомобиле",
    "USB controlled by": "Управление USB",
    "USB debugging": "Отладка по USB",
    "USB tethering": "Модем по USB",
    "Unrestricted data": "Безлимитный трафик",
    "Unused apps": "Неиспользуемые приложения",
    "Up time": "Время работы",
    "Usage": "Использование",
    "Usage access": "Доступ к статистике",
    "Usage cycle reset": "Сброс цикла трафика",
    "Use 24-hour format": "24-часовой формат",
    "Use Battery Saver": "Включить экономию заряда",
    "Use Bedtime": "Включить режим сна",
    "Use Bluetooth": "Включить Bluetooth",
    "Use Data Saver": "Включить экономию трафика",
    "Use Driving": "Режим за рулём",
    "Use Emergency SOS": "Экстренный вызов SOS",
    "Use Focus": "Включить фокус",
    "Use Night Light": "Ночная подсветка",
    "Use SIM": "Использовать SIM",
    "Use Wi-Fi hotspot": "Точка доступа Wi-Fi",
    "Use developer options": "Параметры разработчика",
    "Use location": "Использовать геолокацию",
    "Use nearby sharing": "Обмен с устройствами рядом",
    "Use network location": "Геолокация по сети",
    "Use notification history": "История уведомлений",
    "Use phone as touchpad": "Телефон как тачпад",
    "Use phone internet": "Интернет с телефона",
    "Use spatial audio": "Пространственный звук",
    "Use vibration and haptics": "Вибрация и отклик",
    "User": "Пользователь",
    "User certificates": "Сертификаты пользователя",
    "Vibration and haptics": "Вибрация и отклик",
    "Vibration feedback": "Виброотклик",
    "Videos": "Видео",
    "Wake for notifications": "Пробуждать для уведомлений",
    "When the phone rings": "При звонке",
    "Wi-Fi Direct": "Wi-Fi Direct",
    "Wi-Fi calling": "Звонки по Wi-Fi",
    "Wi-Fi hotspot": "Точка доступа Wi-Fi",
    "Wi-Fi networks": "Сети Wi-Fi",
    "Wi-Fi scanning": "Поиск через Wi-Fi",
    "Work mail": "Рабочая почта",
    "Write": "Ввод",
    "You": "Вы",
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
        # Catch ternary UI literals missed by PROP_RE (e.g. Home.qml media widget)
        for en_lit, ru_lit in (
            ('"Nothing playing"', '"Ничего не играет"'),
            ('"Tap to open Music"', '"Нажмите для музыки"'),
            ('"Drag to move · drag to the edge for a new page"', '"Тяните для переноса"'),
        ):
            if en_lit in updated:
                repls += updated.count(en_lit)
                updated = updated.replace(en_lit, ru_lit)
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

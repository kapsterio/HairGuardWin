"""Lightweight multi-language support that follows the OS display language.

Supported languages: English (en, default fallback), Simplified Chinese (zh-Hans),
Russian (ru), French (fr), and German (de).
"""

from __future__ import annotations

from datetime import date
import locale
import os
import sys
from typing import Any

SUPPORTED_LANGUAGES = ("en", "zh-Hans", "ru", "fr", "de")
DEFAULT_LANGUAGE = "en"

_TRANSLATIONS: dict[str, dict[str, str]] = {
    "en": {
        "tab.camera": "Live",
        "tab.stats": "Statistics",
        "tab.screenshots": "Screenshots",
        "monitoring.start": "Start Monitoring",
        "monitoring.pause": "Pause Monitoring",
        "settings.title": "Settings",
        "settings.sensitivity.header": "Detection Sensitivity",
        "settings.sensitivity.label": "Sensitivity",
        "settings.alertMode.header": "Alert Mode",
        "settings.alertMode.label": "Alert Mode",
        "alertMode.gentle": "Gentle",
        "alertMode.geiger": "Geiger",
        "sensitivity.low.short": "Low",
        "sensitivity.medium.short": "Medium",
        "sensitivity.high.short": "High",
        "sensitivity.low.full": "Low (slower, fewer false alarms)",
        "sensitivity.medium.full": "Medium (recommended)",
        "sensitivity.high.full": "High (faster, more false alarms)",
        "settings.autoSave.title": "Auto-Save Screenshots",
        "settings.autoSave.subtitle": "Capture automatically when hair-pulling is detected (kept 14 days)",
        "settings.privacyNotice": "Video is processed locally on this PC and never uploaded to the cloud.",
        "tray.cameraDenied": "Camera access denied. Enable it in Settings > Privacy & security > Camera",
        "tray.openWindow": "Open Window",
        "tray.quit": "Quit",
        "tray.tooltip.paused": "HairGuard — Paused",
        "tray.tooltip.pulling": "HairGuard — Hair-pulling detected",
        "tray.tooltip.monitoring": "HairGuard — Monitoring",
        "camera.error.cannotOpen": "Unable to open camera. Please check the camera connection or Windows privacy settings.",
        "camera.error.blackOrInterrupted": "Camera feed is black or interrupted. Attempting to reconnect…",
        "camera.error.permissionFallback": "Unable to open camera. Please enable camera access in Windows Settings > Privacy & security > Camera.",
        "camera.error.missingModels": "Missing detection model file(s) ({names}).\nPlease run `python scripts/download_models.py` and restart.",
        "alert.pull.title": "Hair-Pulling Detected",
        "alert.pull.body": "Lower your hand and take a deep breath.",
        "stats.todayPulls": "Today's Pulls",
        "stats.todayDuration": "Today's Duration",
        "stats.fourteenDayTotal": "Last 14 Days",
        "stats.countUnit": "",
        "stats.durationSeconds": "{value} s",
        "stats.durationMinutes": "{value:.1f} min",
        "stats.trendTitle": "14-Day Trend",
        "stats.trendSubtitle": "Daily Pull Count",
        "stats.emptyTrend": "No pull events in the last 14 days — keep it up!",
        "screenshots.today": "Today",
        "screenshots.yesterday": "Yesterday",
        "screenshots.loadFailed": "Failed to load",
        "screenshots.deleteTooltip": "Delete screenshot",
        "screenshots.openViewer": "Open",
        "screenshots.delete": "Delete",
        "screenshots.selectAll": "Select All",
        "screenshots.deselectAll": "Deselect All",
        "screenshots.deleteSelected": "Delete Selected",
        "screenshots.select": "Select",
        "screenshots.done": "Done",
        "screenshots.empty.title": "No Screenshots",
        "screenshots.empty.autoSaveOn": "Screenshots are saved automatically when hair-pulling is detected.",
        "screenshots.empty.autoSaveOff": "Auto-save screenshots is off. You can enable it in Settings.",
        "screenshots.dayHeader": "{day} ({count})",
        "screenshots.selectedCount": "{selected} / {total} selected",
        "screenshots.totalCount": "{total} screenshots (kept 14 days)",
        "screenshots.confirmDeleteTitle": "Delete Screenshot",
        "screenshots.confirmDeleteSingle": "Delete this screenshot?",
        "screenshots.confirmDeleteMultiple": "Delete {count} selected screenshots?",
        "list.separator": ", ",
    },
    "zh-Hans": {
        "tab.camera": "实时画面",
        "tab.stats": "统计",
        "tab.screenshots": "截图",
        "monitoring.start": "开始监测",
        "monitoring.pause": "暂停监测",
        "settings.title": "设置",
        "settings.sensitivity.header": "检测灵敏度",
        "settings.sensitivity.label": "灵敏度",
        "settings.alertMode.header": "提醒模式",
        "settings.alertMode.label": "提醒模式",
        "alertMode.gentle": "温和模式",
        "alertMode.geiger": "盖革模式",
        "sensitivity.low.short": "低",
        "sensitivity.medium.short": "中",
        "sensitivity.high.short": "高",
        "sensitivity.low.full": "低（反应慢，误报少）",
        "sensitivity.medium.full": "中（推荐）",
        "sensitivity.high.full": "高（反应快，误报可能增多）",
        "settings.autoSave.title": "自动保存截图",
        "settings.autoSave.subtitle": "检测到抓头发时自动抓拍（保留 14 天）",
        "settings.privacyNotice": "画面仅在本地实时处理，不会上传云端",
        "tray.cameraDenied": "摄像头权限被拒绝，请在系统设置 > 隐私和安全性 > 摄像头 中开启",
        "tray.openWindow": "打开窗口",
        "tray.quit": "退出",
        "tray.tooltip.paused": "HairGuard — 已暂停",
        "tray.tooltip.pulling": "HairGuard — 检测到正在抓头发",
        "tray.tooltip.monitoring": "HairGuard — 正在监测",
        "camera.error.cannotOpen": "无法打开摄像头，请检查摄像头连接或 Windows 隐私设置中的摄像头权限。",
        "camera.error.blackOrInterrupted": "摄像头画面全黑或读取中断，正在尝试重新连接…",
        "camera.error.permissionFallback": "无法打开摄像头，请在 Windows 设置 > 隐私和安全性 > 摄像头 中开启权限。",
        "camera.error.missingModels": "缺少检测模型文件（{names}）。\n请先运行 python scripts/download_models.py 下载模型后重启。",
        "alert.pull.title": "正在抓头发",
        "alert.pull.body": "放下手，深呼吸一下～",
        "stats.todayPulls": "今日拔毛次数",
        "stats.todayDuration": "今日累计时长",
        "stats.fourteenDayTotal": "近 14 天总计",
        "stats.countUnit": "次",
        "stats.durationSeconds": "{value} 秒",
        "stats.durationMinutes": "{value:.1f} 分钟",
        "stats.trendTitle": "最近 14 天趋势",
        "stats.trendSubtitle": "每日拔毛次数",
        "stats.emptyTrend": "最近 14 天暂无记录，继续保持",
        "screenshots.today": "今天",
        "screenshots.yesterday": "昨天",
        "screenshots.loadFailed": "无法加载",
        "screenshots.deleteTooltip": "删除截图",
        "screenshots.openViewer": "打开查看",
        "screenshots.delete": "删除",
        "screenshots.selectAll": "全选",
        "screenshots.deselectAll": "取消全选",
        "screenshots.deleteSelected": "删除所选",
        "screenshots.select": "选择",
        "screenshots.done": "完成",
        "screenshots.empty.title": "暂无截图",
        "screenshots.empty.autoSaveOn": "检测到抓头发时会自动保存",
        "screenshots.empty.autoSaveOff": "已关闭自动保存截图，可在设置中开启",
        "screenshots.dayHeader": "{day}（{count}）",
        "screenshots.selectedCount": "已选 {selected} / {total} 张",
        "screenshots.totalCount": "共 {total} 张截图（自动保留 14 天）",
        "screenshots.confirmDeleteTitle": "删除截图",
        "screenshots.confirmDeleteSingle": "确定删除这张截图吗？",
        "screenshots.confirmDeleteMultiple": "确定删除选中的 {count} 张截图吗？",
        "list.separator": "、",
    },
    "ru": {
        "tab.camera": "Камера",
        "tab.stats": "Статистика",
        "tab.screenshots": "Снимки",
        "monitoring.start": "Начать мониторинг",
        "monitoring.pause": "Пауза мониторинга",
        "settings.title": "Настройки",
        "settings.sensitivity.header": "Чувствительность",
        "settings.sensitivity.label": "Чувствительность",
        "settings.alertMode.header": "Режим оповещения",
        "settings.alertMode.label": "Режим оповещения",
        "alertMode.gentle": "Мягкий",
        "alertMode.geiger": "Гейгер",
        "sensitivity.low.short": "Низкая",
        "sensitivity.medium.short": "Средняя",
        "sensitivity.high.short": "Высокая",
        "sensitivity.low.full": "Низкая (медленнее, меньше ложных)",
        "sensitivity.medium.full": "Средняя (рекомендуется)",
        "sensitivity.high.full": "Высокая (быстрее, возможны ложные)",
        "settings.autoSave.title": "Автосохранение снимков",
        "settings.autoSave.subtitle": "Автоматический снимок при выдергивании волос (хранятся 14 дней)",
        "settings.privacyNotice": "Видео обрабатывается локально на этом ПК и не загружается в облако.",
        "tray.cameraDenied": "Доступ к камере запрещен. Включите в Параметрах > Конфиденциальность и защита > Камера",
        "tray.openWindow": "Открыть окно",
        "tray.quit": "Выход",
        "tray.tooltip.paused": "HairGuard — На паузе",
        "tray.tooltip.pulling": "HairGuard — Обнаружено выдергивание волос",
        "tray.tooltip.monitoring": "HairGuard — Мониторинг",
        "camera.error.cannotOpen": "Не удалось открыть камеру. Проверьте подключение или настройки конфиденциальности Windows.",
        "camera.error.blackOrInterrupted": "Изображение с камеры отсутствует или прервано. Попытка переподключения…",
        "camera.error.permissionFallback": "Не удалось открыть камеру. Включите доступ в Параметрах Windows > Конфиденциальность и защита > Камера.",
        "camera.error.missingModels": "Отсутствуют файлы моделей ({names}).\nЗапустите `python scripts/download_models.py` и перезапустите приложение.",
        "alert.pull.title": "Обнаружено выдергивание волос",
        "alert.pull.body": "Опустите руку и сделайте глубокий вдох.",
        "stats.todayPulls": "Сегодня",
        "stats.todayDuration": "Длительность сегодня",
        "stats.fourteenDayTotal": "За 14 дней",
        "stats.countUnit": "",
        "stats.durationSeconds": "{value} с",
        "stats.durationMinutes": "{value:.1f} мин",
        "stats.trendTitle": "Тренд за 14 дней",
        "stats.trendSubtitle": "Событий в день",
        "stats.emptyTrend": "За последние 14 дней событий нет — так держать!",
        "screenshots.today": "Сегодня",
        "screenshots.yesterday": "Вчера",
        "screenshots.loadFailed": "Ошибка загрузки",
        "screenshots.deleteTooltip": "Удалить снимок",
        "screenshots.openViewer": "Открыть",
        "screenshots.delete": "Удалить",
        "screenshots.selectAll": "Выбрать все",
        "screenshots.deselectAll": "Снять выбор",
        "screenshots.deleteSelected": "Удалить выбранные",
        "screenshots.select": "Выбрать",
        "screenshots.done": "Готово",
        "screenshots.empty.title": "Нет снимков",
        "screenshots.empty.autoSaveOn": "Снимки сохраняются автоматически при обнаружении выдергивания волос.",
        "screenshots.empty.autoSaveOff": "Автосохранение отключено. Его можно включить в настройках.",
        "screenshots.dayHeader": "{day} ({count})",
        "screenshots.selectedCount": "Выбрано {selected} из {total}",
        "screenshots.totalCount": "Всего снимков: {total} (хранятся 14 дней)",
        "screenshots.confirmDeleteTitle": "Удаление снимков",
        "screenshots.confirmDeleteSingle": "Удалить этот снимок?",
        "screenshots.confirmDeleteMultiple": "Удалить выбранные снимки ({count})?",
        "list.separator": ", ",
    },
    "fr": {
        "tab.camera": "Direct",
        "tab.stats": "Statistiques",
        "tab.screenshots": "Captures",
        "monitoring.start": "Démarrer la surveillance",
        "monitoring.pause": "Mettre en pause",
        "settings.title": "Réglages",
        "settings.sensitivity.header": "Sensibilité de détection",
        "settings.sensitivity.label": "Sensibilité",
        "settings.alertMode.header": "Mode d'alerte",
        "settings.alertMode.label": "Mode d'alerte",
        "alertMode.gentle": "Doux",
        "alertMode.geiger": "Geiger",
        "sensitivity.low.short": "Faible",
        "sensitivity.medium.short": "Moyenne",
        "sensitivity.high.short": "Élevée",
        "sensitivity.low.full": "Faible (plus lente, moins de faux positifs)",
        "sensitivity.medium.full": "Moyenne (recommandée)",
        "sensitivity.high.full": "Élevée (plus rapide, plus de faux positifs)",
        "settings.autoSave.title": "Enregistrement auto des captures",
        "settings.autoSave.subtitle": "Capture automatique en cas d’arrachage (conservées 14 jours)",
        "settings.privacyNotice": "La vidéo est traitée localement sur ce PC et n’est jamais envoyée dans le cloud.",
        "tray.cameraDenied": "Accès caméra refusé. Activez-le dans Paramètres > Confidentialité et sécurité > Caméra",
        "tray.openWindow": "Ouvrir la fenêtre",
        "tray.quit": "Quitter",
        "tray.tooltip.paused": "HairGuard — En pause",
        "tray.tooltip.pulling": "HairGuard — Arrachage de cheveux détecté",
        "tray.tooltip.monitoring": "HairGuard — Surveillance active",
        "camera.error.cannotOpen": "Impossible d’ouvrir la caméra. Vérifiez la connexion ou les paramètres de confidentialité Windows.",
        "camera.error.blackOrInterrupted": "Flux caméra noir ou interrompu. Tentative de reconnexion…",
        "camera.error.permissionFallback": "Impossible d’ouvrir la caméra. Activez l’accès dans Paramètres Windows > Confidentialité et sécurité > Caméra.",
        "camera.error.missingModels": "Fichier(s) de modèle manquant(s) ({names}).\nExécutez `python scripts/download_models.py` puis redémarrez.",
        "alert.pull.title": "Arrachage de cheveux détecté",
        "alert.pull.body": "Baissez la main et prenez une grande respiration.",
        "stats.todayPulls": "Aujourd’hui",
        "stats.todayDuration": "Durée du jour",
        "stats.fourteenDayTotal": "14 derniers jours",
        "stats.countUnit": "",
        "stats.durationSeconds": "{value} s",
        "stats.durationMinutes": "{value:.1f} min",
        "stats.trendTitle": "Tendance sur 14 jours",
        "stats.trendSubtitle": "Nombre par jour",
        "stats.emptyTrend": "Aucun événement ces 14 derniers jours, continuez ainsi !",
        "screenshots.today": "Aujourd’hui",
        "screenshots.yesterday": "Hier",
        "screenshots.loadFailed": "Échec du chargement",
        "screenshots.deleteTooltip": "Supprimer la capture",
        "screenshots.openViewer": "Ouvrir",
        "screenshots.delete": "Supprimer",
        "screenshots.selectAll": "Tout sélectionner",
        "screenshots.deselectAll": "Tout désélectionner",
        "screenshots.deleteSelected": "Supprimer la sélection",
        "screenshots.select": "Sélectionner",
        "screenshots.done": "Terminé",
        "screenshots.empty.title": "Aucune capture",
        "screenshots.empty.autoSaveOn": "Les captures sont enregistrées automatiquement lorsqu’un arrachage est détecté.",
        "screenshots.empty.autoSaveOff": "L’enregistrement automatique est désactivé. Activez-le dans les Réglages.",
        "screenshots.dayHeader": "{day} ({count})",
        "screenshots.selectedCount": "{selected} / {total} sélectionné(s)",
        "screenshots.totalCount": "{total} captures (conservées 14 jours)",
        "screenshots.confirmDeleteTitle": "Supprimer la capture",
        "screenshots.confirmDeleteSingle": "Supprimer cette capture ?",
        "screenshots.confirmDeleteMultiple": "Supprimer les {count} captures sélectionnées ?",
        "list.separator": ", ",
    },
    "de": {
        "tab.camera": "Live",
        "tab.stats": "Statistik",
        "tab.screenshots": "Aufnahmen",
        "monitoring.start": "Überwachung starten",
        "monitoring.pause": "Überwachung pausieren",
        "settings.title": "Einstellungen",
        "settings.sensitivity.header": "Empfindlichkeit",
        "settings.sensitivity.label": "Empfindlichkeit",
        "settings.alertMode.header": "Warnmodus",
        "settings.alertMode.label": "Warnmodus",
        "alertMode.gentle": "Sanft",
        "alertMode.geiger": "Geiger",
        "sensitivity.low.short": "Niedrig",
        "sensitivity.medium.short": "Mittel",
        "sensitivity.high.short": "Hoch",
        "sensitivity.low.full": "Niedrig (langsamer, weniger Fehlalarme)",
        "sensitivity.medium.full": "Mittel (empfohlen)",
        "sensitivity.high.full": "Hoch (schneller, mehr Fehlalarme)",
        "settings.autoSave.title": "Aufnahmen automatisch speichern",
        "settings.autoSave.subtitle": "Automatisch aufnehmen bei Haareziehen (14 Tage gespeichert)",
        "settings.privacyNotice": "Das Video wird lokal auf diesem PC verarbeitet und niemals in die Cloud hochgeladen.",
        "tray.cameraDenied": "Kamerazugriff verweigert. Aktivieren unter Einstellungen > Datenschutz und Sicherheit > Kamera",
        "tray.openWindow": "Fenster öffnen",
        "tray.quit": "Beenden",
        "tray.tooltip.paused": "HairGuard — Pausiert",
        "tray.tooltip.pulling": "HairGuard — Haareziehen erkannt",
        "tray.tooltip.monitoring": "HairGuard — Überwachung aktiv",
        "camera.error.cannotOpen": "Kamera konnte nicht geöffnet werden. Prüfen Sie die Verbindung oder die Windows-Datenschutzeinstellungen.",
        "camera.error.blackOrInterrupted": "Kamerabild ist schwarz oder unterbrochen. Verbindung wird wiederhergestellt…",
        "camera.error.permissionFallback": "Kamera konnte nicht geöffnet werden. Aktivieren Sie den Zugriff unter Windows-Einstellungen > Datenschutz und Sicherheit > Kamera.",
        "camera.error.missingModels": "Fehlende Modelldatei(en) ({names}).\nBitte `python scripts/download_models.py` ausführen und neu starten.",
        "alert.pull.title": "Haareziehen erkannt",
        "alert.pull.body": "Nimm die Hand herunter und atme tief durch.",
        "stats.todayPulls": "Heute",
        "stats.todayDuration": "Heutige Dauer",
        "stats.fourteenDayTotal": "Letzte 14 Tage",
        "stats.countUnit": "",
        "stats.durationSeconds": "{value} Sek.",
        "stats.durationMinutes": "{value:.1f} Min.",
        "stats.trendTitle": "14-Tage-Trend",
        "stats.trendSubtitle": "Tägliche Anzahl",
        "stats.emptyTrend": "Keine Ereignisse in den letzten 14 Tagen – weiter so!",
        "screenshots.today": "Heute",
        "screenshots.yesterday": "Gestern",
        "screenshots.loadFailed": "Laden fehlgeschlagen",
        "screenshots.deleteTooltip": "Aufnahme löschen",
        "screenshots.openViewer": "Öffnen",
        "screenshots.delete": "Löschen",
        "screenshots.selectAll": "Alle auswählen",
        "screenshots.deselectAll": "Auswahl aufheben",
        "screenshots.deleteSelected": "Auswahl löschen",
        "screenshots.select": "Auswählen",
        "screenshots.done": "Fertig",
        "screenshots.empty.title": "Keine Aufnahmen",
        "screenshots.empty.autoSaveOn": "Aufnahmen werden automatisch gespeichert, wenn Haareziehen erkannt wird.",
        "screenshots.empty.autoSaveOff": "Automatisches Speichern ist deaktiviert. In den Einstellungen aktivierbar.",
        "screenshots.dayHeader": "{day} ({count})",
        "screenshots.selectedCount": "{selected} / {total} ausgewählt",
        "screenshots.totalCount": "{total} Aufnahmen (14 Tage gespeichert)",
        "screenshots.confirmDeleteTitle": "Aufnahme löschen",
        "screenshots.confirmDeleteSingle": "Diese Aufnahme löschen?",
        "screenshots.confirmDeleteMultiple": "{count} ausgewählte Aufnahmen löschen?",
        "list.separator": ", ",
    },
}

_current_language: str | None = None


def match_language(tag: str | None) -> str | None:
    """Map a BCP-47 / POSIX locale tag to one of SUPPORTED_LANGUAGES, or None."""
    if not tag:
        return None
    normalized = tag.strip().replace("_", "-").lower()
    if not normalized:
        return None
    primary = normalized.split("-")[0].split(".")[0]
    if primary == "zh":
        return "zh-Hans"
    if primary == "ru":
        return "ru"
    if primary == "fr":
        return "fr"
    if primary == "de":
        return "de"
    if primary == "en":
        return "en"
    return None


def detect_system_language() -> str:
    """Detect the OS UI language, falling back to English."""
    # 1. Prefer Qt's system UI language list (reflects Windows Display Language).
    try:
        from PySide6.QtCore import QLocale

        for tag in QLocale.system().uiLanguages():
            matched = match_language(tag)
            if matched is not None:
                return matched
        matched = match_language(QLocale.system().name())
        if matched is not None:
            return matched
    except Exception:
        pass

    # 2. Windows native UI language ID fallback (when Qt isn't available).
    if sys.platform == "win32":
        try:
            import ctypes

            lang_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
            primary_id = lang_id & 0x3FF
            win_map = {
                0x04: "zh-Hans",  # LANG_CHINESE
                0x09: "en",       # LANG_ENGLISH
                0x19: "ru",       # LANG_RUSSIAN
                0x0C: "fr",       # LANG_FRENCH
                0x07: "de",       # LANG_GERMAN
            }
            if primary_id in win_map:
                return win_map[primary_id]
        except Exception:
            pass

    # 3. Standard POSIX/Python locale fallback.
    for env_key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        matched = match_language(os.environ.get(env_key))
        if matched is not None:
            return matched

    try:
        loc_name, _ = locale.getlocale()
        matched = match_language(loc_name)
        if matched is not None:
            return matched
    except Exception:
        pass

    return DEFAULT_LANGUAGE


def current_language() -> str:
    global _current_language
    if _current_language is None:
        _current_language = detect_system_language()
    return _current_language


def set_language(lang: str | None) -> None:
    """Override the active language (primarily for testing). Pass None to reset."""
    global _current_language
    if lang is None:
        _current_language = None
        return
    matched = match_language(lang)
    _current_language = matched or DEFAULT_LANGUAGE


def tr(key: str, **kwargs: Any) -> str:
    lang = current_language()
    table = _TRANSLATIONS.get(lang, _TRANSLATIONS[DEFAULT_LANGUAGE])
    template = table.get(key)
    if template is None:
        template = _TRANSLATIONS[DEFAULT_LANGUAGE].get(key, key)
    if kwargs:
        return template.format(**kwargs)
    return template


def format_date(day: date, include_year: bool = False) -> str:
    lang = current_language()
    if lang == "zh-Hans":
        if include_year:
            return f"{day.year}年{day.month}月{day.day}日"
        return f"{day.month}月{day.day}日"
    if lang == "de":
        return f"{day.day:02d}.{day.month:02d}.{day.year}" if include_year else f"{day.day:02d}.{day.month:02d}."
    if lang in ("ru", "fr"):
        return f"{day.day:02d}.{day.month:02d}.{day.year}" if include_year else f"{day.day:02d}.{day.month:02d}"
    return day.strftime("%b %d, %Y") if include_year else day.strftime("%b %d")

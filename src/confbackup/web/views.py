"""HTML-страницы: только разметка, без обращения к данным и настройкам.

Все значения из конфигурации, журнала и форм экранируются здесь.
"""

from __future__ import annotations

from html import escape

from ..formatting import (
    ACTION,
    LEVEL,
    RUN_STATUS,
    STATE,
    VERIFY_STATUS,
    format_size,
    format_time,
)
from ..models import STATUS_FAILED, AppConfig, BackupRecord, Event, FileRecord, SourceConfig
from ..status import SourceStatus


class Forms:
    """Формы с кнопкой-действием; каждая несёт CSRF-токен."""

    def __init__(self, csrf_token: str):
        self.csrf_token = csrf_token

    def hidden_token(self) -> str:
        return f'<input type="hidden" name="csrf" value="{self.csrf_token}">'

    def button(
        self,
        action: str,
        label: str,
        hidden: dict[str, str] | None = None,
        small: bool = False,
        danger: bool = False,
    ) -> str:
        inputs = "".join(
            f'<input type="hidden" name="{key}" value="{escape(value)}">'
            for key, value in (hidden or {}).items()
        )
        classes = " ".join(c for c, on in (("small", small), ("danger", danger)) if on)
        return (
            f'<form method="post" action="{action}">{self.hidden_token()}{inputs}'
            f'<button class="{classes}">{label}</button></form>'
        )


def page(title: str, content: str, flash: str = "", kind: str = "ok") -> str:
    if flash:
        kind = "error" if kind == "error" else "ok"
        content = f'<p class="flash {kind}">{escape(flash)}</p>{content}'
    return PAGE.replace("{title}", escape(title)).replace("{content}", content)


def error_body(status: int, message: str) -> str:
    return (
        f"<h1>Ошибка {status}</h1><p class=\"flash error\">{escape(message)}</p>"
        '<p><a href="/">На главную</a></p>'
    )


def index_body(
    config: AppConfig,
    statuses: list[SourceStatus],
    last_copies: list[BackupRecord | None],
    forms: Forms,
) -> str:
    rows = []
    for source, state, last in zip(config.sources, statuses, last_copies, strict=True):
        copy_cell = check = "—"
        if last and last.status == STATUS_FAILED:
            copy_cell = (
                f'<a href="/backups/{last.id}">попытка №{last.id}</a> '
                f"от {format_time(last.created_at)}<br><small>копия не создана</small>"
            )
        elif last:
            copy_cell = (
                f'<a href="/backups/{last.id}">№{last.id}</a> от {format_time(last.created_at)}'
                f"<br><small>файлов: {last.files_count}, {format_size(last.size_bytes)}</small>"
            )
            check = VERIFY_STATUS[last.verify_status]
        rows.append(
            f"<tr><td><a href=\"/sources/{source.name}\"><b>{source.name}</b></a>"
            f"<br><small>{escape(source.description)}</small></td>"
            f"<td><code>{escape(str(source.path))}</code></td>"
            f"<td>{badge(state.state, STATE[state.state])}</td>"
            f"<td>{copy_cell}</td><td>{check}</td>"
            f"<td>{forms.button('/run', 'Копировать', {'source': source.name}, small=True)}</td>"
            "</tr>"
        )
    table = _table(
        ("Источник", "Путь", "Состояние", "Последняя копия", "Проверка", ""),
        rows,
        "Источники не настроены. Добавьте первый источник, чтобы начать копирование.",
    )
    problems = sum(state.is_problem for state in statuses)
    headline = ""
    if problems:
        headline = badge("failed", f"Требуют внимания: {problems}")
    elif statuses:
        headline = badge("ok", "Все копии в порядке")
    actions = forms.button("/run", "Копировать всё") if rows else ""
    return (
        f"<h1>Источники {headline}</h1>"
        f'<div class="actions">{actions}<a class="button secondary" href="/sources/new">'
        f"Добавить источник</a></div>{table}"
    )


def source_body(
    source: SourceConfig, keep_last: int, backups: list[BackupRecord], forms: Forms
) -> str:
    rows = []
    for backup in backups:
        deleted = backup.deleted_at is not None
        check = "удалена ротацией" if deleted else VERIFY_STATUS[backup.verify_status]
        rows.append(
            f'<tr class="{"deleted" if deleted else ""}">'
            f'<td><a href="/backups/{backup.id}">№{backup.id}</a></td>'
            f"<td>{format_time(backup.created_at)}</td>"
            f"<td>{badge(backup.status, RUN_STATUS[backup.status])}</td>"
            f"<td>{backup.files_count}</td><td>{format_size(backup.size_bytes)}</td>"
            f"<td>{check}</td></tr>"
        )
    history = _table(
        ("Копия", "Создана", "Статус", "Файлов", "Размер", "Проверка"),
        rows,
        "Копий пока нет. Нажмите «Копировать сейчас».",
    )
    name = source.name
    info = details(
        ("Путь", f"<code>{escape(str(source.path))}</code>"),
        ("Описание", escape(source.description) or "—"),
        ("Включаемые файлы", escape(", ".join(source.include))),
        ("Исключаемые", escape(", ".join(source.exclude)) or "—"),
        ("Хранить копий", str(keep_last)),
        ("Участвует в общем запуске", "да" if source.enabled else "нет"),
    )
    run_button = forms.button(
        "/run", "Копировать сейчас", {"source": name, "back": f"/sources/{name}"}
    )
    return (
        f"<h1>Источник {name}</h1>"
        f'<div class="actions">{run_button}'
        f'<a class="button secondary" href="/sources/{name}/edit">Изменить</a>'
        f'<a class="button danger" href="/sources/{name}/delete">Удалить</a></div>'
        f"{info}<h2>Копии</h2>{history}"
    )


def backup_body(
    backup: BackupRecord, files: list[FileRecord], events: list[Event], forms: Forms
) -> str:
    check = VERIFY_STATUS[backup.verify_status]
    if backup.verified_at:
        check = f"{check} {format_time(backup.verified_at)}"
    items = [
        ("Источник", f'<a href="/sources/{backup.source}">{backup.source}</a>'),
        ("Создана", format_time(backup.created_at)),
        ("Статус", badge(backup.status, RUN_STATUS[backup.status])),
        ("Проверка", check),
        ("Размер архива", format_size(backup.size_bytes)),
        ("Ошибок / предупреждений", f"{backup.errors_count} / {backup.warnings_count}"),
        ("Длительность", f"{backup.duration_ms} мс"),
    ]
    if backup.archive_path:
        items += [
            ("Архив", f"<code>{escape(str(backup.archive_path))}</code>"),
            ("SHA-256", f"<code>{backup.sha256}</code>"),
        ]
    if backup.deleted_at:
        items.append(("Удалена ротацией", format_time(backup.deleted_at)))
    actions = ""
    if backup.archive_path and not backup.deleted_at:
        actions = (
            '<div class="actions">'
            + forms.button(f"/backups/{backup.id}/verify", "Проверить целостность")
            + forms.button(f"/backups/{backup.id}/restore", "Восстановить в отдельный каталог")
            + "</div>"
        )
    rows = [
        f"<tr><td><code>{escape(f.path)}</code></td><td>{format_size(f.size)}</td>"
        f"<td><code>{f.sha256[:16]}…</code></td></tr>"
        for f in files
    ]
    file_table = _table(("Файл", "Размер", "SHA-256"), rows, "В этой копии нет файлов.")
    return (
        f"<h1>{backup_title(backup)}</h1>{actions}{details(*items)}"
        f"<h2>События</h2>{events_table(events)}<h2>Файлы</h2>{file_table}"
    )


def log_body(events: list[Event], level: str | None) -> str:
    links = []
    for value, title in ((None, "все"), ("ERROR", "ошибки"), ("WARNING", "предупреждения")):
        href = f"/log?level={value}" if value else "/log"
        current = ' class="current"' if value == level else ""
        links.append(f'<a href="{href}"{current}>{title}</a>')
    return (
        f'<h1>Журнал операций</h1><p class="filter">Показать: {" · ".join(links)}</p>'
        f"{events_table(events)}"
    )


def source_form_body(
    title: str,
    action: str,
    values: dict[str, str],
    forms: Forms,
    name: str | None = None,
    error: str | None = None,
) -> str:
    def field_row(key: str, label: str, hint: str = "", attrs: str = "") -> str:
        value = escape(values.get(key, ""))
        return (
            f'<label>{label}<input name="{key}" value="{value}" {attrs}>'
            f"<small>{hint}</small></label>"
        )

    if name:
        name_row = f'<label>Имя<input name="name" value="{name}" readonly></label>'
    else:
        attrs = 'required maxlength="64" pattern="[A-Za-z0-9][A-Za-z0-9_\\-]*" autofocus'
        name_row = field_row("name", "Имя", "латиница, цифры, «-», «_»", attrs)
    checked = "checked" if values.get("enabled") else ""
    message = f'<p class="flash error">{escape(error)}</p>' if error else ""
    cancel = f"/sources/{name}" if name else "/"
    return (
        f"<h1>{title}</h1>{message}"
        f'<form method="post" action="{action}" class="edit">{forms.hidden_token()}'
        + name_row
        + field_row("path", "Путь", "каталог или файл; относительный — от файла конфигурации",
                    "required")
        + field_row("description", "Описание")
        + field_row("include", "Включать файлы", "маски через запятую, например *.conf, *.ini",
                    'placeholder="*"')
        + field_row("exclude", "Исключать", "например *.bak, cache")
        + field_row("keep_last", "Хранить копий", "пусто — общее значение из настроек",
                    'type="number" min="1"')
        + f'<label class="check"><input type="checkbox" name="enabled" {checked}> '
        "участвует в общем запуске</label>"
        '<div class="actions"><button>Сохранить</button>'
        f'<a class="button secondary" href="{cancel}">Отмена</a></div></form>'
    )


def delete_body(name: str, forms: Forms) -> str:
    return (
        f"<h1>Удалить источник {name}?</h1><p>Источник будет убран из конфигурации. "
        "Уже созданные копии останутся в каталоге копий.</p>"
        f'<div class="actions">{forms.button(f"/sources/{name}/delete", "Удалить", danger=True)}'
        f'<a class="button secondary" href="/sources/{name}">Отмена</a></div>'
    )


def backup_title(backup: BackupRecord) -> str:
    """Неудачный запуск тоже записан в журнале, но копии после него нет."""
    record = "Неудачная попытка" if backup.status == STATUS_FAILED else "Копия"
    return f"{record} №{backup.id}"


def badge(kind: str, text: str) -> str:
    return f'<span class="badge {kind}">{text}</span>'


def details(*items: tuple[str, str]) -> str:
    return "<dl>" + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in items) + "</dl>"


def events_table(events: list[Event]) -> str:
    rows = [
        f'<tr><td class="nowrap">{format_time(e.ts)}</td>'
        f"<td>{badge(e.level.lower(), LEVEL[e.level])}</td><td>{ACTION[e.action]}</td>"
        f"<td>{escape(e.source or '—')}</td><td>{escape(e.message)}</td></tr>"
        for e in events
    ]
    return _table(("Время", "Уровень", "Действие", "Источник", "Сообщение"), rows,
                  "Событий нет.")


def _table(headers: tuple[str, ...], rows: list[str], empty: str) -> str:
    if not rows:
        return f'<p class="empty">{empty}</p>'
    head = "".join(f"<th>{title}</th>" for title in headers)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — confbackup</title>
<style>
:root { --ink:#1f2937; --muted:#6b7280; --line:#e5e7eb; --accent:#1d4ed8; }
* { box-sizing: border-box; }
body { margin:0; font:15px/1.45 system-ui, sans-serif; color:var(--ink); background:#f9fafb; }
header { background:#111827; color:#fff; padding:10px 24px; display:flex; gap:24px;
  align-items:baseline; flex-wrap:wrap; }
header b { font-size:17px; } header a { color:#d1d5db; text-decoration:none; }
main { max-width:1120px; margin:0 auto; padding:16px 24px 48px; }
h1 { font-size:22px; } h2 { font-size:17px; margin-top:28px; }
table { width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); }
th, td { text-align:left; padding:8px 10px; border-bottom:1px solid var(--line);
  vertical-align:top; }
th { font-size:13px; color:var(--muted); font-weight:600; }
.nowrap { white-space:nowrap; } .deleted td { color:var(--muted); }
code { font:13px ui-monospace, monospace; overflow-wrap:anywhere; } small { color:var(--muted); }
a { color:var(--accent); }
.actions { display:flex; gap:8px; margin:12px 0; flex-wrap:wrap; }
.actions form, td form { margin:0; }
button, .button { font:inherit; border:1px solid var(--accent); background:var(--accent);
  color:#fff; border-radius:6px; padding:6px 14px; cursor:pointer; text-decoration:none; }
button.small { padding:3px 10px; font-size:13px; }
.button.secondary { background:#fff; color:var(--accent); }
button.danger, .button.danger { background:#fff; color:#b91c1c; border-color:#b91c1c; }
button:disabled { opacity:.6; cursor:wait; }
.badge { display:inline-block; font-size:12px; font-weight:600; padding:1px 8px;
  border-radius:10px; background:#f3f4f6; color:#374151; vertical-align:middle;
  white-space:nowrap; }
.badge.ok, .badge.info { background:#dcfce7; color:#166534; }
.badge.partial, .badge.warning, .badge.stale { background:#fef3c7; color:#92400e; }
.badge.failed, .badge.error, .badge.corrupted, .badge.missing, .badge.no_backup {
  background:#fee2e2; color:#991b1b; }
.flash { padding:10px 14px; border-radius:6px; background:#dcfce7; overflow-wrap:anywhere; }
.flash.error { background:#fee2e2; }
.empty { padding:24px; background:#fff; border:1px dashed var(--line); color:var(--muted); }
.filter a.current { font-weight:700; text-decoration:none; color:var(--ink); }
dl { display:grid; grid-template-columns:max-content 1fr; gap:4px 16px; }
dt { color:var(--muted); } dd { margin:0; }
form.edit { max-width:560px; display:grid; gap:12px; }
form.edit label { display:grid; gap:4px; font-weight:600; }
form.edit input:not([type=checkbox]) { font:inherit; padding:7px 9px; border:1px solid #d1d5db;
  border-radius:6px; }
form.edit input[readonly] { background:#f3f4f6; }
form.edit small { font-weight:400; }
form.edit label.check { display:flex; gap:8px; align-items:center; font-weight:400; }
@media (max-width:720px) { table { display:block; overflow-x:auto; } }
</style>
</head>
<body>
<header><b>confbackup</b><a href="/">Источники</a><a href="/log">Журнал</a>
<a href="/api/status">Статус (JSON)</a></header>
<main>{content}</main>
<script>
document.addEventListener('submit', function (event) {
  var button = event.target.querySelector('button');
  if (button) { button.disabled = true; button.textContent = 'Выполняется…'; }
});
window.addEventListener('pageshow', function (event) {
  if (event.persisted) { location.reload(); }
});
</script>
</body>
</html>
"""

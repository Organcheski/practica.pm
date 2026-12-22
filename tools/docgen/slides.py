"""Презентация для защиты (10 слайдов) с заметками докладчика."""

from __future__ import annotations

from pathlib import Path

import facts
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[2]
DIAGRAMS = ROOT / "docs" / "diagrams"
SCREENSHOTS = ROOT / "docs" / "screenshots"

NAVY = RGBColor(0x11, 0x18, 0x27)
BLUE = RGBColor(0x1D, 0x4E, 0xD8)
GRAY = RGBColor(0x4B, 0x55, 0x63)
LIGHT = RGBColor(0xF3, 0xF4, 0xF6)
PALE = RGBColor(0xE8, 0xEE, 0xFD)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
GREEN = RGBColor(0x16, 0x65, 0x34)
RED = RGBColor(0x99, 0x1B, 0x1B)
FONT = "Arial"


def _fill(shape, color: RGBColor) -> None:
    shape.fill.solid()
    shape.fill.fore_color.rgb = color
    shape.line.fill.background()
    shape.shadow.inherit = False


def box(slide, left, top, width, height, color=None, shape=MSO_SHAPE.RECTANGLE):
    item = slide.shapes.add_shape(shape, Inches(left), Inches(top), Inches(width), Inches(height))
    _fill(item, color or LIGHT)
    return item


def text(slide, left, top, width, height, lines, *, size=18, color=NAVY, bold=False,
         align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, shape=None, spacing=6):
    """Абзацы в надписи (или внутри фигуры ``shape``); строка «• …» — пункт списка."""
    target = shape or slide.shapes.add_textbox(
        Inches(left), Inches(top), Inches(width), Inches(height)
    )
    frame = target.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    for margin in ("margin_left", "margin_right"):
        setattr(frame, margin, Inches(0.12))
    for index, line in enumerate([lines] if isinstance(lines, str) else lines):
        paragraph = frame.paragraphs[0] if index == 0 else frame.add_paragraph()
        paragraph.alignment = align
        paragraph.space_after = Pt(spacing)
        run = paragraph.add_run()
        run.text = line
        run.font.size = Pt(size)
        run.font.bold = bold
        run.font.color.rgb = color
        run.font.name = FONT
    return target


class Deck:
    def __init__(self) -> None:
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = Inches(13.333), Inches(7.5)

    def slide(self, title: str | None, notes: str):
        slide = self.prs.slides.add_slide(self.prs.slide_layouts[6])
        slide.notes_slide.notes_text_frame.text = notes
        if title:
            box(slide, 0, 0, 13.333, 1.15, NAVY)
            text(slide, 0.45, 0.2, 12.0, 0.8, title, size=30, color=WHITE, bold=True,
                 anchor=MSO_ANCHOR.MIDDLE)
            number = len(self.prs.slides)
            text(slide, 12.4, 6.98, 0.8, 0.4, str(number), size=12, color=GRAY,
                 align=PP_ALIGN.RIGHT)
        return slide


def card(slide, left, top, width, height, heading, body, color=PALE, heading_color=BLUE,
         body_size=16):
    area = box(slide, left, top, width, height, color, MSO_SHAPE.ROUNDED_RECTANGLE)
    area.adjustments[0] = 0.08
    text(slide, left + 0.1, top + 0.12, width - 0.2, 0.55, heading, size=20,
         color=heading_color, bold=True)
    text(slide, left + 0.1, top + 0.7, width - 0.2, height - 0.8, body, size=body_size)


def stat(slide, left, top, value, label, color=BLUE):
    area = box(slide, left, top, 2.9, 1.55, LIGHT, MSO_SHAPE.ROUNDED_RECTANGLE)
    area.adjustments[0] = 0.1
    text(slide, left, top + 0.08, 2.9, 0.8, value, size=40, bold=True, color=color,
         align=PP_ALIGN.CENTER)
    text(slide, left + 0.1, top + 0.9, 2.7, 0.6, label, size=14, color=GRAY,
         align=PP_ALIGN.CENTER)


def title_slide(deck: Deck) -> None:
    slide = deck.slide(None, (
        f"Здравствуйте. Меня зовут {facts.STUDENT}, группа {facts.GROUP}. Производственную "
        f"практику я проходил в {facts.COMPANY}, в отделе разработки и сопровождения "
        "информационных систем. Моё индивидуальное задание — модуль резервного копирования "
        "конфигураций. Расскажу, какую проблему он решает, как устроен, как проверялся и что "
        "получил отдел, а затем покажу его в работе."
    ))
    box(slide, 0, 0, 13.333, 7.5, NAVY)
    box(slide, 0.8, 2.0, 0.12, 2.2, BLUE)
    text(slide, 1.1, 1.85, 11.5, 1.7, ["Модуль резервного копирования", "конфигураций confbackup"],
         size=40, color=WHITE, bold=True, spacing=0)
    text(slide, 1.1, 3.55, 11.5, 0.6,
         f"Производственная практика по ПМ.01 · индивидуальное задание № {facts.TASK_NUMBER}",
         size=20, color=RGBColor(0xBF, 0xDB, 0xFE))
    text(slide, 1.1, 5.0, 11.5, 1.6, [
        f"{facts.STUDENT}, группа {facts.GROUP}",
        f"Наставник от предприятия: {facts.MENTOR}",
        f"Руководитель от филиала: {facts.SUPERVISOR}",
        f"{facts.COMPANY} · {facts.CITY}, {facts.YEAR}",
    ], size=18, color=WHITE, spacing=2)


def problem_slide(deck: Deck) -> None:
    slide = deck.slide("Задача предприятия", (
        "На серверах отдела работают nginx, PostgreSQL, Redis и корпоративный портал. Базы "
        "данных копируются, а конфигурации — нет: их правят вручную. Одна неудачная правка "
        "или отказ диска — и настройки приходится восстанавливать по памяти. Задание "
        "предприятия — модуль, который создаёт копии настроек и проверяет их целостность. "
        "Основной пользователь — системный администратор."
    ))
    card(slide, 0.6, 1.6, 3.9, 3.4, "Как было", [
        "• базы данных копируются регулярно",
        "• конфигурации правят вручную",
        "• отдельно они не сохраняются",
    ], color=LIGHT, heading_color=NAVY, body_size=18)
    card(slide, 4.72, 1.6, 3.9, 3.4, "Чем это грозит", [
        "• ошибка в настройке — сервис не запускается",
        "• отказ диска — настройки потеряны",
        "• восстановление по памяти — часы простоя",
    ], color=RGBColor(0xFE, 0xE2, 0xE2), heading_color=RED, body_size=18)
    card(slide, 8.84, 1.6, 3.9, 3.4, "Что нужно", [
        "• копии по расписанию и перед изменениями",
        "• проверка, что копию можно восстановить",
        "• видимость сбоев в мониторинге",
    ], color=RGBColor(0xDC, 0xFC, 0xE7), heading_color=GREEN, body_size=18)
    text(slide, 0.6, 5.4, 12.1, 1.2, [
        "Пользователи: системный администратор (основной), разработчики (восстановление на "
        "стенд), руководитель отдела (статус в Zabbix).",
        "Ограничения: только тестовый контур; Debian 12 и Python 3.11 без сторонних пакетов.",
    ], size=17, color=GRAY)


def goals_slide(deck: Deck) -> None:
    slide = deck.slide("Техническое задание и критерии приёмки", (
        "Вместе с наставником согласованы техническое задание и шесть критериев приёмки. "
        "Главное: копия создаётся; контрольная сумма совпадает, а изменение даже одного байта "
        "обнаруживается; ошибка доступа фиксируется; ротация работает; настройки меняются без "
        "изменения кода; восстановленные файлы побайтно совпадают с исходными. Все критерии "
        "выполнены и подтверждены тестами."
    ))
    rows = [
        ("Критерий приёмки", "Тест"),
        ("AC-1. Копия создаётся: архив и запись в журнале", "TC-01"),
        ("AC-2. Сумма совпадает; изменение байта обнаруживается", "TC-02, 03"),
        ("AC-3. Ошибка доступа: «частично», журнал, код 1", "TC-04, 05"),
        ("AC-4. Ротация: keep_last = 3 после 5 запусков → 3 копии", "TC-06"),
        ("AC-5. Источники меняются без изменения кода", "TC-07, 09"),
        ("AC-6. Восстановленные файлы совпадают побайтно", "TC-08"),
    ]
    grid = slide.shapes.add_table(len(rows), 3, Inches(0.8), Inches(1.6), Inches(11.7),
                                  Inches(4.6)).table
    for column, width in enumerate((8.6, 1.7, 1.4)):
        grid.columns[column].width = Inches(width)
    for index, (criterion, test) in enumerate(rows):
        values = (criterion, test, "Итог" if index == 0 else "✔")
        for column, value in enumerate(values):
            cell = grid.cell(index, column)
            cell.fill.solid()
            cell.fill.fore_color.rgb = NAVY if index == 0 else (LIGHT if index % 2 else WHITE)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.text = value
            paragraph = cell.text_frame.paragraphs[0]
            paragraph.alignment = PP_ALIGN.LEFT if column == 0 else PP_ALIGN.CENTER
            font = paragraph.runs[0].font
            font.size, font.name = Pt(18), FONT
            font.color.rgb = WHITE if index == 0 else (GREEN if column == 2 else NAVY)
            font.bold = index == 0 or column == 2


def architecture_slide(deck: Deck) -> None:
    slide = deck.slide("Архитектура", (
        "Модуль разделён на три слоя. Сверху — командная строка и веб-интерфейс. Они "
        "обращаются к одному классу BackupService, поэтому ведут себя одинаково. Ниже — "
        "отдельные модули: сбор и упаковка файлов, контрольные суммы, правила ротации, "
        "восстановление. Данные — конфигурация в JSON, журнал в SQLite и каталог с архивами. "
        "Такое разделение позволило тестировать каждую часть отдельно."
    ))
    slide.shapes.add_picture(str(DIAGRAMS / "architecture.png"), Inches(0.6), Inches(1.35),
                             height=Inches(5.95))
    card(slide, 8.2, 1.6, 4.5, 2.5, "Технологии", [
        "Python 3.11, только стандартная библиотека",
        "tarfile, hashlib, sqlite3, http.server",
        "pytest, ruff, GitHub Actions",
    ], body_size=17)
    card(slide, 8.2, 4.35, 4.5, 2.4, "Почему без зависимостей", [
        "на серверах не нужно ставить пакеты: установка — один файл zipapp и юниты systemd",
    ], color=LIGHT, heading_color=NAVY, body_size=17)


def flow_slide(deck: Deck) -> None:
    slide = deck.slide("Как создаётся копия", (
        "Копирование устроено так, чтобы его нельзя было обмануть. Сначала собираются файлы: "
        "ошибки прав не прерывают обход, а записываются. Архив пишется во временный файл и "
        "переименовывается только после успешной записи — прерванный запуск не оставит битую "
        "копию. Затем считается SHA-256 и выполняется контрольное чтение. Результат попадает в "
        "журнал, и лишь потом удаляются старые копии, причём последняя полная не удаляется "
        "никогда."
    ))
    steps = [
        ("1", "Сбор файлов", "маски, ссылки, права; ошибки в журнал"),
        ("2", "Архив .part", "tar.gz и манифест, fsync, переименование"),
        ("3", "SHA-256", "файл .sha256 и запись в журнале"),
        ("4", "Контрольное чтение", "каждый файл сверяется с манифестом"),
        ("5", "Журнал", "статус: успешно, частично или ошибка"),
        ("6", "Ротация", "лишние копии; последняя полная остаётся"),
    ]
    for index, (number, name, detail) in enumerate(steps):
        column, row = index % 3, index // 3
        left, top = 0.6 + column * 4.15, 1.75 + row * 2.45
        area = box(slide, left, top, 3.65, 2.0, PALE, MSO_SHAPE.ROUNDED_RECTANGLE)
        area.adjustments[0] = 0.08
        circle = box(slide, left + 0.2, top + 0.2, 0.55, 0.55, BLUE, MSO_SHAPE.OVAL)
        text(slide, 0, 0, 0, 0, number, size=18, color=WHITE, bold=True, shape=circle,
             align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
        text(slide, left + 0.85, top + 0.22, 2.75, 0.55, name, size=20, bold=True)
        text(slide, left + 0.15, top + 0.95, 3.35, 1.0, detail, size=16, color=GRAY)
        if column < 2:
            box(slide, left + 3.72, top + 0.82, 0.36, 0.34, BLUE, MSO_SHAPE.RIGHT_ARROW)
    text(slide, 0.6, 6.55, 12.1, 0.5,
         "Запуск по расписанию и из веб-интерфейса одновременно не идут: блокировка flock.",
         size=16, color=GRAY, align=PP_ALIGN.CENTER)


def interface_slide(deck: Deck) -> None:
    slide = deck.slide("Интерфейс: веб и командная строка", (
        "Для повседневной работы есть веб-страница: состояние всех источников с первого "
        "взгляда. Здесь у nginx повреждён архив, у PostgreSQL копия неполная — это видно "
        "сразу. Отсюда можно скопировать, проверить и восстановить. Для расписания и "
        "мониторинга — те же операции в командной строке с кодами возврата. Веб доступен только "
        "с самого сервера, с паролем и защитой форм."
    ))
    slide.shapes.add_picture(str(SCREENSHOTS / "web-index.png"), Inches(0.5), Inches(1.45),
                             width=Inches(8.4))
    terminal = box(slide, 9.15, 1.45, 3.75, 3.55, NAVY, MSO_SHAPE.ROUNDED_RECTANGLE)
    terminal.adjustments[0] = 0.05
    text(slide, 9.2, 1.6, 3.65, 3.4, [
        "$ confbackup run", "$ confbackup verify", "$ confbackup status --json",
        "$ confbackup restore 16 \\", "      --dest /tmp/r", "$ confbackup rotate --dry-run",
        "$ confbackup log --level ERROR",
    ], size=14, color=RGBColor(0xD1, 0xFA, 0xE5), spacing=8)
    for run in [r for shape in slide.shapes if shape.has_text_frame
                for p in shape.text_frame.paragraphs for r in p.runs if r.text.startswith(
                    ("$", "      "))]:
        run.font.name = "Courier New"
    text(slide, 9.15, 5.2, 3.75, 1.5, [
        "• Basic-пароль и CSRF-токен", "• слушает только 127.0.0.1",
        "• источники — из разрешённых каталогов",
    ], size=15, color=GRAY)


def reliability_slide(deck: Deck) -> None:
    slide = deck.slide("Надёжность: что проверено на сбоях", (
        "Самое важное в резервном копировании — поведение при сбоях. Файл без прав — копия "
        "помечается неполной и это видно в мониторинге. Изменили байт в архиве — проверка "
        "обнаруживает. Процесс убили на середине — битого архива нет, временный файл "
        "удаляется следующим запуском. Два запуска сразу — второй отклоняется. Пустой или "
        "отмонтированный каталог не вытесняет хорошие копии."
    ))
    cases = [
        ("Нет прав на файл", "копия «частично», ERROR в журнале, код 1"),
        ("Изменён байт архива", "«повреждена», восстановление запрещено"),
        ("Процесс прерван (kill -9)", "битого архива нет, .part удаляется"),
        ("Два запуска одновременно", "второй: «уже выполняется»"),
        ("Пустой источник", "архив не создаётся, старые копии целы"),
        ("Путь «../» в архиве", "восстановление отклоняется"),
    ]
    for index, (case, result) in enumerate(cases):
        top = 1.55 + index * 0.87
        left_box = box(slide, 0.8, top, 4.6, 0.72, RGBColor(0xFE, 0xF3, 0xC7),
                       MSO_SHAPE.ROUNDED_RECTANGLE)
        text(slide, 0, 0, 0, 0, case, size=18, bold=True, shape=left_box,
             anchor=MSO_ANCHOR.MIDDLE)
        box(slide, 5.55, top + 0.2, 0.55, 0.32, BLUE, MSO_SHAPE.RIGHT_ARROW)
        right_box = box(slide, 6.25, top, 6.3, 0.72, LIGHT, MSO_SHAPE.ROUNDED_RECTANGLE)
        text(slide, 0, 0, 0, 0, result, size=18, shape=right_box, anchor=MSO_ANCHOR.MIDDLE)


def quality_slide(deck: Deck) -> None:
    slide = deck.slide("Тестирование и оптимизация", (
        "Составлен тест-план и двенадцать тест-кейсов «чёрным ящиком», написаны 109 модульных "
        "тестов с покрытием 92 процента, всё запускается в GitHub Actions на трёх версиях "
        "Python. Найдено и исправлено двенадцать дефектов, например аварийное завершение на "
        "повреждённом архиве. На этапе рефакторинга веб-модуль разделён на части, а "
        "копирование ускорено: сто мегабайт вместо семнадцати секунд — за четыре с половиной."
    ))
    for index, (value, label) in enumerate((
        ("109", "модульных тестов"), ("92 %", "покрытие кода"),
        ("12/12", "приёмочных тестов пройдено"), ("12", "дефектов найдено и исправлено"),
    )):
        stat(slide, 0.6 + index * 3.07, 1.5, value, label)
    text(slide, 0.6, 3.4, 12.1, 0.5, "Время одного копирования до и после оптимизации",
         size=20, bold=True)
    rows = [("1000 файлов по 10 КиБ", 1.73, 0.59, "×2,9"),
            ("100 МиБ (50 файлов)", 16.87, 4.52, "×3,7"),
            ("2000 файлов без доступа", 2.46, 0.09, "×27")]
    for index, (name, before, after, factor) in enumerate(rows):
        top = 4.05 + index * 0.92
        text(slide, 0.6, top + 0.16, 3.3, 0.45, name, size=16)
        for offset, value, color in ((0.0, before, RGBColor(0x9C, 0xA3, 0xAF)),
                                     (0.4, after, BLUE)):
            length = max(6.7 * value / 16.87, 0.06)
            box(slide, 3.95, top + offset + 0.02, length, 0.34, color)
            text(slide, 3.95 + length + 0.05, top + offset - 0.02, 1.3, 0.4,
                 f"{value:.2f} с".replace(".", ","), size=13, color=GRAY)
        text(slide, 11.8, top + 0.14, 1.0, 0.5, factor, size=20, bold=True, color=GREEN)
    text(slide, 0.6, 6.85, 8.0, 0.4, "Серый — до, синий — после. Замеры: tools/bench.py",
         size=12, color=GRAY)


def value_slide(deck: Deck) -> None:
    slide = deck.slide("Производственная ценность", (
        "Что получает отдел. Перед любым изменением — точка возврата одной командой. Ночные "
        "копии без участия человека. О повреждении или неполной копии становится известно "
        "сразу, а не в момент аварии. Восстановление — из проверенной копии за минуты. "
        "Внедрение простое: один скрипт установки. Пока это прототип в тестовом контуре: "
        "сервер Zabbix и отдельный сервер копий заменены и должны быть настроены при "
        "внедрении."
    ))
    card(slide, 0.6, 1.6, 6.0, 3.9, "Эффект для отдела", [
        "• точка возврата перед любым изменением",
        "• копии по расписанию без участия человека",
        "• проблемы видны до аварии: статус и Zabbix",
        "• восстановление из проверенной копии за минуты",
    ], body_size=19)
    card(slide, 6.75, 1.6, 6.0, 3.9, "Что передано заказчику", [
        "• прототип confbackup 1.0.0 и скрипт установки",
        "• юниты systemd, cron, настройки Zabbix",
        "• руководства пользователя и программиста",
        "• тесты и CI, репозиторий на GitHub",
    ], color=LIGHT, heading_color=NAVY, body_size=19)
    text(slide, 0.6, 5.85, 12.1, 0.9,
         "Перед внедрением: смонтировать каталог backup-01, подключить сервер Zabbix, "
         "проверить на копии настроек боевого сервера.", size=17, color=GRAY)


def summary_slide(deck: Deck) -> None:
    slide = deck.slide("Итоги", (
        "За восемнадцать дней пройден полный цикл: анализ, проектирование, разработка, "
        "тестирование, рефакторинг и документация. Освоены компетенции от ПК 1.1 до ПК 1.5. "
        "Самое полезное, что я вынес: надёжность определяется не алгоритмом копирования, а "
        "обработкой того, что идёт не по плану. Дальше можно добавить просмотр различий, "
        "уведомления и шифрование. Спасибо за внимание, готов показать модуль и ответить на "
        "вопросы."
    ))
    card(slide, 0.6, 1.6, 4.0, 4.0, "Сделано", [
        "• все критерии приёмки выполнены",
        "• CLI и веб-интерфейс",
        "• расписание и мониторинг",
        "• тесты, CI, документация",
    ], body_size=18)
    card(slide, 4.75, 1.6, 4.0, 4.0, "Компетенции", [
        "ПК 1.1 — ТЗ и проектирование",
        "ПК 1.2 — разработка модуля",
        "ПК 1.3 — отладка",
        "ПК 1.4 — тестирование",
        "ПК 1.5 — рефакторинг",
    ], color=LIGHT, heading_color=NAVY, body_size=18)
    card(slide, 8.9, 1.6, 3.85, 4.0, "Дальше", [
        "• различия между копией и текущими файлами",
        "• уведомления по e-mail",
        "• шифрование архивов",
        "• копии на удалённый узел",
    ], body_size=18)
    text(slide, 0.6, 5.95, 12.1, 0.5, f"Репозиторий: {facts.REPOSITORY}", size=18, color=BLUE,
         align=PP_ALIGN.CENTER)
    text(slide, 0.6, 6.45, 12.1, 0.5, "Спасибо за внимание!", size=22, bold=True,
         align=PP_ALIGN.CENTER)


def build(path: Path) -> None:
    deck = Deck()
    for part in (title_slide, problem_slide, goals_slide, architecture_slide, flow_slide,
                 interface_slide, reliability_slide, quality_slide, value_slide, summary_slide):
        part(deck)
    deck.prs.core_properties.author = facts.STUDENT
    deck.prs.core_properties.title = f"Защита практики: {facts.TASK}"
    deck.prs.save(path)

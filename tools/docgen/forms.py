"""Дневник практики (поверх бланка колледжа), аттестационный лист и акт.

Бланк дневника в репозиторий не входит: путь к нему задаёт переменная
``DIARY_TEMPLATE`` (по умолчанию ``practice/templates/diary_blank.pdf``).
Шрифт для дневника — ``DIARY_FONT`` или Liberation Serif / Times New Roman из
системы. Подписи, оценки и отметки руководителей не заполняются.
"""

from __future__ import annotations

import os
from pathlib import Path

import facts
from docx_common import CENTER, LEFT, new_document, para, signature, table

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "practice" / "templates" / "diary_blank.pdf"
FONTS = (
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSerif-Regular.ttf",
    "/tmp/lo/fonts/LiberationSerif-Regular.ttf",
    "C:/Windows/Fonts/times.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
)

DAYS = (
    ("30.11", "Вводный инструктаж и инструктаж на рабочем месте. Знакомство с отделом, "
              "ИТ-инфраструктурой, стеком технологий и регламентами."),
    ("01.12", "Анализ задания № 23. Интервью с заказчиком, требования, user stories, "
              "черновик ТЗ."),
    ("02.12", "Согласование ТЗ 1.0 с критериями приёмки. WBS и календарный план. "
              "Git-репозиторий."),
    ("03.12", "Архитектура модуля: слои, диаграмма классов, ER-модель журнала, диаграммы "
              "последовательности."),
    ("04.12", "Окружение Python и линтер. Скелет проекта, конфигурация, тестовые каталоги."),
    ("07.12", "Защита архитектуры перед наставником, доработка по замечаниям, уточнение WBS."),
    ("08.12", "Модели данных и проверка конфигурации, SHA-256, правила ротации."),
    ("09.12", "Журнал SQLite, атомарное архивирование, ошибки доступа, восстановление, "
              "сервисный слой, логирование."),
    ("10.12", "Командная строка и веб-интерфейс: список источников, карточка копии, форма."),
    ("11.12", "Состояния веб-интерфейса, отладка, исправление дефектов DEF-02…DEF-09."),
    ("14.12", "Интеграция в тестовом контуре: установка без pip, systemd и cron, статус для "
              "Zabbix."),
    ("15.12", "Заморозка функций, еженедельная проверка копий, промежуточная демонстрация, "
              "список доработок."),
    ("16.12", "Тест-план, 12 тест-кейсов, функциональное тестирование, исправление DEF-10."),
    ("17.12", "Модульные тесты pytest (покрытие 92 %), GitHub Actions, исправление DEF-11."),
    ("18.12", "Рефакторинг и оптимизация копирования, замеры, повторный прогон тестов."),
    ("21.12", "Руководства пользователя и программиста, README, демонстрационный контур."),
    ("22.12", "Отчёт по практике и презентация, проверка дневника."),
    ("23.12", "Акт приёма-передачи, защита практики, передача прототипа."),
)

TASKS = (
    "Инструктаж, изучение предприятия и ИТ-инфраструктуры",
    "Сбор требований и техническое задание",
    "WBS, календарный план, Git-репозиторий",
    "Архитектура и модель данных",
    "Окружение и скелет проекта",
    "Копирование, архивирование, контрольные суммы, журнал, ротация",
    "Восстановление, командная строка и веб-интерфейс",
    "Интеграция с systemd, cron и Zabbix, демонстрация",
    "Тест-план, тест-кейсы, модульные тесты, CI",
    "Рефакторинг и оптимизация",
    "Руководства пользователя и программиста",
    "Отчёт, презентация, акт передачи прототипа",
)


def _year(date: str) -> str:
    return f"{date}.{facts.YEAR}"


# --- дневник -----------------------------------------------------------------

class Pen:
    """Текст поверх бланка: выравнивание и перенос по ширине."""

    def __init__(self, font_path: str):
        import pymupdf

        self.pymupdf = pymupdf
        self.font_path = font_path
        self.font = pymupdf.Font(fontfile=font_path)

    def write(self, page, x0: float, x1: float, baseline: float, text: str, size: float = 11,
              center: bool = True) -> None:
        width = self.font.text_length(text, fontsize=size)
        while width > x1 - x0 and size > 7:
            size -= 0.5
            width = self.font.text_length(text, fontsize=size)
        x = (x0 + x1 - width) / 2 if center else x0
        page.insert_text((x, baseline), text, fontsize=size, fontname="pen",
                         fontfile=self.font_path, color=(0.05, 0.05, 0.35))

    def wrap(self, text: str, width: float, size: float) -> list[str]:
        lines, line = [], ""
        for word in text.split():
            candidate = f"{line} {word}".strip()
            if line and self.font.text_length(candidate, fontsize=size) > width:
                lines.append(line)
                line = word
            else:
                line = candidate
        return [*lines, line]


def _rows(page, top: float) -> list[tuple[float, float]]:
    """Строки таблицы бланка ниже ``top`` по горизонтальным линиям."""
    levels = sorted({
        round(item[1].y0 if item[0] == "re" else item[1].y, 1)
        for drawing in page.get_drawings() for item in drawing["items"]
        if (item[0] == "re" and item[1].height < 2)
        or (item[0] == "l" and abs(item[1].y - item[2].y) < 1)
    })
    levels = [y for y in levels if y >= top - 1]
    return list(zip(levels, levels[1:], strict=False))


def _cover(pen: Pen, page) -> None:
    def find(word: str, near: float):
        return [r for r in page.search_for(word) if abs(r.y0 - near) < 8]

    practice = find("практике", 299)[0]
    pen.write(page, 112, practice.x0 - 4, practice.y1 - 4.5, "производственной", 13)
    pen.write(page, 92, 546, 326.5, facts.STUDENT, 13)
    course, group = find("курса", 347)[0], find("группы", 347)[0]
    student = find("студента", 347)[0]
    if facts.COURSE:
        pen.write(page, student.x1, course.x0, course.y1 - 4.5, facts.COURSE, 13)
    pen.write(page, course.x1 + 2, group.x0 - 2, group.y1 - 4.5, facts.GROUP, 13)
    speciality = find("специальности", 379)[0]
    pen.write(page, speciality.x1 + 4, 544, speciality.y1 - 4.5, facts.SPECIALTY, 12)
    first, second = find("20", 508)[:2]
    for rect, value in zip((first, second), facts.ACADEMIC_YEAR, strict=True):
        pen.write(page, rect.x1 + 1, rect.x1 + 20, rect.y1 - 4.5, value, 13)


def _briefings_and_tasks(pen: Pen, page) -> None:
    for center_y in (136.5, 174.5):
        pen.write(page, 219, 296, center_y + 4, _year(DAYS[0][0]), 12)
        pen.write(page, 297, 446, center_y + 4, facts.MENTOR_SHORT, 12)
    rows = iter(_rows(page, 342.9))
    for number, task in enumerate(TASKS, 1):
        for index, line in enumerate(pen.wrap(task, 183, 11)):
            top, bottom = next(rows)
            baseline = bottom - 4.5
            if index == 0:
                pen.write(page, 98.4, 237.4, baseline, str(number), 11)
                pen.write(page, 427, 558, baseline, "выполнено", 11)
            pen.write(page, 240, 425, baseline, line, 11, center=False)


def _timesheet(pen: Pen, page) -> None:
    rows = _rows(page, 154.1)
    for (_, bottom), (date, _) in zip(rows, DAYS, strict=False):
        pen.write(page, 80, 149, bottom - 4.5, _year(date), 11)
        pen.write(page, 150, 213, bottom - 4.5, "6", 11)
    _, bottom = rows[len(DAYS)]
    pen.write(page, 80, 149, bottom - 4.5, "Итого", 11)
    pen.write(page, 150, 213, bottom - 4.5, str(facts.HOURS), 11)


def _daily_log(pen: Pen, document, template) -> int:
    """Записи по дням; не помещающиеся переносятся на копию листа бланка."""
    page_index, rows = 3, _rows(document[3], 138)
    used = 0
    for date, text in DAYS:
        lines = pen.wrap(text, 262, 11)
        if used + len(lines) > len(rows):
            page_index += 1
            document.insert_pdf(template, from_page=3, to_page=3, start_at=page_index)
            rows, used = _rows(document[page_index], 138), 0
        for index, line in enumerate(lines):
            _, bottom = rows[used]
            if index == 0:
                pen.write(document[page_index], 80, 131, bottom - 5, _year(date), 10)
            pen.write(document[page_index], 135, 398, bottom - 5, line, 11, center=False)
            used += 1
    return page_index - 2


def diary(path: Path) -> bool:
    import pymupdf

    template_path = Path(os.environ.get("DIARY_TEMPLATE", TEMPLATE))
    font = os.environ.get("DIARY_FONT") or next((f for f in FONTS if Path(f).is_file()), None)
    if not template_path.is_file() or not font:
        print(f"Дневник пропущен: нужен бланк {template_path} и шрифт (DIARY_FONT)")
        return False
    template = pymupdf.open(template_path)
    document = pymupdf.open(template_path)
    pen = Pen(font)
    _cover(pen, document[0])
    _briefings_and_tasks(pen, document[1])
    _timesheet(pen, document[2])
    pages = _daily_log(pen, document, template)
    document.subset_fonts()
    document.save(path, garbage=3, deflate=True)
    print(f"diary: {len(document)} стр., записи по дням на {pages}")
    return True


def diary_entries(path: Path) -> None:
    """Те же записи текстом: если дневник нужно переписать от руки или поправить."""
    lines = ["# Записи дневника", "", "| Дата | Описание выполненных работ |", "|---|---|"]
    lines += [f"| {_year(date)} | {text} |" for date, text in DAYS]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --- аттестационный лист и акт -----------------------------------------------

def _blank_lines(document, count: int) -> None:
    for _ in range(count):
        para(document, "_" * 68, indent=False, align=LEFT, spacing=1.15)


def attestation(path: Path) -> None:
    document = new_document(size=12)
    for line, bold in (("АТТЕСТАЦИОННЫЙ ЛИСТ (ХАРАКТЕРИСТИКА)", True),
                       ("по производственной практике " + facts.MODULE, False)):
        para(document, line, align=CENTER, indent=False, bold=bold, spacing=1.15)
    para(document, f"Студент: **{facts.STUDENT}**, группа {facts.GROUP}, специальность "
                   f"{facts.SPECIALTY}.", before=8, spacing=1.15)
    para(document, f"Место практики: {facts.COMPANY}, {facts.DEPARTMENT}. Срок: {facts.START} "
                   f"— {facts.END}, {facts.HOURS} часов.", spacing=1.15)
    para(document, f"**Выполненные работы** (индивидуальное задание № {facts.TASK_NUMBER} "
                   f"«{facts.TASK}»): анализ требований и техническое задание; проектирование "
                   "архитектуры и модели данных; разработка модуля confbackup с командным и "
                   "веб-интерфейсами; тест-план, тестирование и модульные тесты; рефакторинг и "
                   "оптимизация; документация и передача прототипа.", spacing=1.15, after=8)
    table(document, [
        ["Критерий", "Оценка наставника"],
        ["Соблюдение трудовой дисциплины и техники безопасности", ""],
        ["Качество выполнения индивидуального задания", ""],
        ["Самостоятельность и инициативность", ""],
        ["ПК 1.1. Формирование алгоритмов разработки модулей по ТЗ", ""],
        ["ПК 1.2. Разработка программных модулей по ТЗ", ""],
        ["ПК 1.3. Отладка программных модулей", ""],
        ["ПК 1.4. Тестирование программных модулей", ""],
        ["ПК 1.5. Рефакторинг и оптимизация кода", ""],
    ], [11.5, 5.0], size=11)
    para(document, "Характеристика:", indent=False, before=10)
    _blank_lines(document, 7)
    para(document, "Итоговая оценка: ____________", indent=False, before=8)
    signature(document, "Наставник от предприятия", facts.MENTOR_SHORT)
    para(document, f"М.П.                                   «___» декабря {facts.YEAR} г.",
         indent=False, align=LEFT)
    document.save(path)


def act(path: Path) -> None:
    document = new_document(size=12)
    para(document, "АКТ", align=CENTER, indent=False, bold=True, size=14, spacing=1.15)
    para(document, "приёма-передачи прототипа программного модуля", align=CENTER, indent=False,
         bold=True, spacing=1.15, after=8)
    para(document, f"«___» декабря {facts.YEAR} г.", align=LEFT, indent=False, after=6)
    para(document, f"Студент {facts.STUDENT} (группа {facts.GROUP}) передаёт, а "
                   f"{facts.COMPANY} в лице наставника от предприятия — {facts.MENTOR} — "
                   "принимает прототип программного модуля резервного копирования конфигураций "
                   "«confbackup», версия 1.0.0, разработанный по техническому заданию версии 1.0.",
         spacing=1.15, after=6)
    para(document, "**Передаются:**", indent=False)
    table(document, [
        ["№", "Материал", "Где находится"],
        ["1", "Исходный код и история изменений", f"{facts.REPOSITORY}, тег pp01-stage5"],
        ["2", "Установочный скрипт, юниты systemd, cron, настройки Zabbix", "deploy/"],
        ["3", "Техническое задание и проектная документация", "docs/01–07"],
        ["4", "Тесты и протокол тестирования", "tests/, docs/08–10"],
        ["5", "Руководства пользователя и программиста", "docs/11–12"],
    ], [1.0, 8.5, 7.0], size=11)
    para(document, "**Проверка по критериям приёмки:**", indent=False, before=8)
    table(document, [
        ["Критерий", "По протоколу", "Отметка заказчика"],
        ["AC-1. Копия создаётся", "пройден", ""],
        ["AC-2. Контрольная сумма совпадает, искажение обнаруживается", "пройден", ""],
        ["AC-3. Ошибка доступа фиксируется", "пройден", ""],
        ["AC-4. Ротация работает", "пройден", ""],
        ["AC-5. Настройки меняются без изменения кода", "пройден", ""],
        ["AC-6. Восстановленные файлы совпадают с исходными", "пройден", ""],
    ], [9.5, 3.0, 4.0], size=11)
    para(document, "Прототип проверен в тестовом контуре. Сервер Zabbix и отдельный сервер "
                   "копий backup-01 в контуре заменены; перед внедрением их нужно подключить.",
         spacing=1.15, before=8)
    para(document, "Замечания заказчика:", indent=False, before=6)
    _blank_lines(document, 3)
    para(document, "", spacing=1.0)
    signature(document, "Передал: студент", facts.STUDENT_SHORT)
    signature(document, "Принял: наставник от предприятия", facts.MENTOR_SHORT)
    para(document, "М.П.", indent=False, align=LEFT)
    document.save(path)


def build(directory: Path) -> list[Path]:
    """Создаёт документы; возвращает DOCX для преобразования в PDF."""
    diary(directory / "diary.pdf")
    diary_entries(directory / "diary-entries.md")
    paths = [directory / "attestation.docx", directory / "handover-act.docx"]
    attestation(paths[0])
    act(paths[1])
    return paths

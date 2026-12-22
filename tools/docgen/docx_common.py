"""Общее оформление документов DOCX (python-docx): шрифты, поля, таблицы, рисунки."""

from __future__ import annotations

import re
import struct
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

FONT = "Times New Roman"
MONO = "Courier New"
INDENT = Cm(1.25)
CENTER = WD_ALIGN_PARAGRAPH.CENTER
LEFT = WD_ALIGN_PARAGRAPH.LEFT
RIGHT = WD_ALIGN_PARAGRAPH.RIGHT
JUSTIFY = WD_ALIGN_PARAGRAPH.JUSTIFY
INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")


def _set_font(rpr, name: str) -> None:
    fonts = rpr.get_or_add_rFonts()
    for attr in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
        fonts.attrib.pop(qn(attr), None)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        fonts.set(qn(attr), name)


def _style(document, name: str, size: float, *, bold: bool = False, font: str = FONT):
    styles = document.styles
    try:
        style = styles[name]
    except KeyError:
        style = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
        style.base_style = styles["Normal"]
    style.font.size = Pt(size)
    style.font.bold = bold
    rpr = style.element.get_or_add_rPr()
    _set_font(rpr, font)
    color = rpr.find(qn("w:color"))
    if color is not None:
        rpr.remove(color)
    style.font.color.rgb = RGBColor(0, 0, 0)
    return style


def new_document(size: float = 14, left: float = 3.0, right: float = 1.5):
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin, section.right_margin = Cm(left), Cm(right)
    section.top_margin = section.bottom_margin = Cm(2)
    section.footer_distance = Cm(1)

    normal = _style(document, "Normal", size)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "ru-RU")
    normal.element.get_or_add_rPr().append(lang)
    fmt = normal.paragraph_format
    fmt.line_spacing = 1.5
    fmt.space_before = fmt.space_after = Pt(0)
    fmt.first_line_indent = INDENT
    fmt.alignment = JUSTIFY

    for name, heading_size, before, after in (("Heading 1", 16, 0, 18), ("Heading 2", 14, 12, 6),
                                              ("Heading 3", 14, 6, 6)):
        fmt = _style(document, name, heading_size, bold=True).paragraph_format
        fmt.space_before, fmt.space_after = Pt(before), Pt(after)
        fmt.first_line_indent = INDENT
        fmt.alignment = LEFT
        fmt.line_spacing = 1.5
        fmt.keep_with_next = True

    for level, indent in ((1, 0), (2, 0.6)):
        fmt = _style(document, f"toc {level}", size).paragraph_format
        fmt.first_line_indent = Cm(0)
        fmt.left_indent = Cm(indent)
        fmt.line_spacing = 1.0
        fmt.space_after = Pt(0)
        fmt.alignment = LEFT

    code = _style(document, "Code", 9, font=MONO).paragraph_format
    code.first_line_indent = Cm(0)
    code.line_spacing = 1.0
    code.alignment = LEFT

    bullet = _style(document, "List Bullet", size).paragraph_format
    bullet.first_line_indent = Cm(-0.75)
    bullet.left_indent = Cm(2.0)
    return document


def text_width_cm(document) -> float:
    section = document.sections[-1]
    return (section.page_width - section.left_margin - section.right_margin) / Cm(1)


def rich(paragraph, text: str, size: float | None = None, bold: bool = False,
         italic: bool = False):
    """Добавляет текст; `код` — моноширинный, **жирный** — жирный."""
    for part in INLINE.split(text):
        if not part:
            continue
        code = part.startswith("`")
        strong = part.startswith("**")
        run = paragraph.add_run(part.strip("`") if code else part.strip("*") if strong else part)
        if code:
            _set_font(run._element.get_or_add_rPr(), MONO)
            run.font.size = Pt((size or 14) - 2)
        elif size:
            run.font.size = Pt(size)
        if bold or strong:
            run.bold = True
        if italic:
            run.italic = True
    return paragraph


def para(document, text: str = "", *, align=None, indent: bool = True, size: float | None = None,
         bold: bool = False, italic: bool = False, before: float = 0, after: float = 0,
         spacing: float | None = None, keep_next: bool = False, style: str | None = None):
    paragraph = document.add_paragraph(style=style)
    fmt = paragraph.paragraph_format
    if align is not None:
        fmt.alignment = align
    if not indent:
        fmt.first_line_indent = Cm(0)
    if before:
        fmt.space_before = Pt(before)
    if after:
        fmt.space_after = Pt(after)
    if spacing:
        fmt.line_spacing = spacing
    if keep_next:
        fmt.keep_with_next = True
    return rich(paragraph, text, size=size, bold=bold, italic=italic)


def bullets(document, items: list[str], size: float | None = None) -> None:
    for item in items:
        rich(document.add_paragraph(style="List Bullet"), item, size=size)


def shade(element, fill: str) -> None:
    properties = element.get_or_add_tcPr() if hasattr(element, "get_or_add_tcPr") else element
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:color"), "auto")
    shading.set(qn("w:fill"), fill)
    properties.append(shading)


def _row_flag(row, tag: str) -> None:
    properties = row._tr.get_or_add_trPr()
    flag = OxmlElement(tag)
    flag.set(qn("w:val"), "true")
    properties.append(flag)


def table(document, rows: list[list[str]], widths: list[float], *, header: bool = True,
          size: float = 12, align: list | None = None, bold_last: bool = False):
    result = document.add_table(rows=len(rows), cols=len(widths))
    result.style = document.styles["Table Grid"]
    result.alignment = WD_TABLE_ALIGNMENT.CENTER
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    # Порядок элементов tblPr задан схемой: tblLayout идёт перед tblLook.
    look = result._tbl.tblPr.find(qn("w:tblLook"))
    look.addprevious(layout)
    for column, width in zip(result.columns, widths, strict=True):
        column.width = Cm(width)
    for row_index, (row, values) in enumerate(zip(result.rows, rows, strict=True)):
        _row_flag(row, "w:cantSplit")
        heading = header and row_index == 0
        if heading:
            _row_flag(row, "w:tblHeader")
        for column_index, (cell, value) in enumerate(zip(row.cells, values, strict=True)):
            cell.width = Cm(widths[column_index])
            lines = str(value).split("\n")
            paragraph = cell.paragraphs[0]
            for line_index, line in enumerate(lines):
                if line_index:
                    paragraph = cell.add_paragraph()
                fmt = paragraph.paragraph_format
                fmt.first_line_indent = Cm(0)
                fmt.line_spacing = 1.0
                fmt.alignment = CENTER if heading else (align[column_index] if align else LEFT)
                if heading:
                    fmt.keep_with_next = True
                rich(paragraph, line, size=size,
                     bold=heading or (bold_last and row_index == len(rows) - 1))
            if heading:
                shade(cell._tc, "E7E7E7")
    return result


def png_size(path: Path) -> tuple[int, int]:
    with open(path, "rb") as file:
        header = file.read(24)
    return struct.unpack(">II", header[16:24])


def picture(document, path: Path, width: float, max_height: float = 20.0, keep_next=True):
    pixel_width, pixel_height = png_size(path)
    width = min(width, max_height * pixel_width / pixel_height)
    paragraph = document.add_paragraph()
    fmt = paragraph.paragraph_format
    fmt.first_line_indent = Cm(0)
    fmt.alignment = CENTER
    fmt.line_spacing = 1.0
    fmt.keep_with_next = keep_next
    paragraph.add_run().add_picture(str(path), width=Cm(width))
    return paragraph


def add_field(paragraph, instruction: str, placeholder: str = "1") -> None:
    def element(tag, **attrs):
        node = OxmlElement(tag)
        for key, value in attrs.items():
            node.set(qn(f"w:{key}"), value)
        return node

    def run_with(child):
        run = paragraph.add_run()
        run._element.append(child)

    run_with(element("w:fldChar", fldCharType="begin"))
    text = element("w:instrText")
    text.set(qn("xml:space"), "preserve")
    text.text = f" {instruction} "
    run_with(text)
    run_with(element("w:fldChar", fldCharType="separate"))
    paragraph.add_run(placeholder)
    run_with(element("w:fldChar", fldCharType="end"))


def signature(document, label: str, name: str) -> None:
    """Строка для подписи."""
    para(document, f"{label} ______________ /{name}/", align=LEFT, indent=False, after=6)


def page_numbers(document) -> None:
    """Номера страниц внизу по центру; на титульном листе номера нет."""
    section = document.sections[0]
    section.different_first_page_header_footer = True
    paragraph = section.footer.paragraphs[0]
    paragraph.paragraph_format.first_line_indent = Cm(0)
    paragraph.alignment = CENTER
    add_field(paragraph, "PAGE")


def new_section(document, landscape: bool):
    previous = document.sections[-1]
    short, long = sorted((previous.page_width, previous.page_height))
    section = document.add_section(WD_SECTION.NEW_PAGE)
    section.different_first_page_header_footer = False
    if landscape:
        section.orientation = WD_ORIENT.LANDSCAPE
        section.page_width, section.page_height = long, short
        section.top_margin, section.bottom_margin = Cm(3), Cm(1.5)
        section.left_margin = section.right_margin = Cm(2)
    else:
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width, section.page_height = short, long
        section.top_margin = section.bottom_margin = Cm(2)
        section.left_margin, section.right_margin = Cm(3), Cm(1.5)
    return section


def toc(marker, entries: list[tuple[int, str, str]], width_cm: float) -> None:
    """Оглавление (поле TOC с готовыми строками) перед абзацем ``marker``."""
    paragraphs = []
    for level, text, page in entries:
        paragraph = marker.insert_paragraph_before("", style=f"toc {level}")
        paragraph.paragraph_format.tab_stops.add_tab_stop(
            Cm(width_cm), WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS
        )
        paragraphs.append((paragraph, text, page))
    for index, (paragraph, text, page) in enumerate(paragraphs):
        if index == 0:
            _field_part(paragraph, "begin")
            instruction = OxmlElement("w:instrText")
            instruction.set(qn("xml:space"), "preserve")
            instruction.text = ' TOC \\o "1-2" \\h \\z \\u '
            paragraph.add_run()._element.append(instruction)
            _field_part(paragraph, "separate")
        paragraph.add_run(f"{text}\t{page}")
        if index == len(paragraphs) - 1:
            _field_part(paragraph, "end")
    marker._element.getparent().remove(marker._element)


def _field_part(paragraph, kind: str) -> None:
    node = OxmlElement("w:fldChar")
    node.set(qn("w:fldCharType"), kind)
    paragraph.add_run()._element.append(node)

"""Read uploaded documents into text sections with human-readable locations."""

from __future__ import annotations

import codecs
import csv
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from io import BytesIO, StringIO
from pathlib import PurePath
from zipfile import ZipFile

from docx import Document as WordDocument
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from pypdf import PdfReader


SUPPORTED_TYPES = ("txt", "pdf", "md", "docx", "xlsx", "csv")


class DocumentError(ValueError):
    pass


@dataclass(frozen=True)
class Section:
    location: str
    text: str
    context: str = ""


@dataclass(frozen=True)
class Document:
    id: str
    name: str
    sections: tuple[Section, ...]
    notes: tuple[str, ...] = ()


def read_document(document_id: str, name: str, data: bytes) -> Document:
    kind = PurePath(name).suffix.lower().lstrip(".")
    if kind not in SUPPORTED_TYPES:
        raise DocumentError("Unsupported file type.")

    notes: list[str] = []
    if kind == "pdf":
        sections = read_pdf(data, notes)
    elif kind == "docx":
        check_office_archive(data)
        sections = read_docx(data)
    elif kind == "xlsx":
        check_office_archive(data)
        sections = read_xlsx(data)
    elif kind == "csv":
        sections = read_csv(decode_text(data))
    else:
        sections = [Section("Text", decode_text(data))]

    readable = tuple(section for section in sections if section.text.strip())
    if not readable:
        message = "No readable content found."
        if kind == "pdf":
            message += " If this is a scanned PDF, run OCR first."
        raise DocumentError(message)
    return Document(document_id, name, readable, tuple(notes))


def decode_text(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return data.decode("utf-32")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if b"\0" in data:
        raise DocumentError("Save this text file as UTF-8 or UTF-16 with a byte-order mark.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def check_office_archive(data: bytes) -> None:
    with ZipFile(BytesIO(data)) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 250 * 1024 * 1024:
            raise DocumentError("This Office file expands beyond the 250 MB processing limit.")


def read_pdf(data: bytes, notes: list[str]) -> list[Section]:
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise DocumentError("Export an unlocked copy of this PDF and upload it again.")
    sections = []
    unreadable = 0
    for number, page in enumerate(reader.pages, start=1):
        try:
            value = page.extract_text() or ""
        except Exception:
            value = ""
        if value.strip():
            sections.append(Section(f"Page {number}", value))
        else:
            unreadable += 1
    if unreadable and sections:
        notes.append(f"{unreadable} page(s) had no extractable text and were omitted.")
    return sections


def read_docx(data: bytes) -> list[Section]:
    doc = WordDocument(BytesIO(data))
    sections = []
    paragraphs: list[tuple[int, str]] = []
    paragraph_number = 0
    table_number = 0

    def flush_paragraphs() -> None:
        if paragraphs:
            location = row_location("Paragraph", paragraphs[0][0], paragraphs[-1][0])
            sections.append(Section(location, "\n\n".join(text for _, text in paragraphs)))
            paragraphs.clear()

    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            paragraph_number += 1
            if block.text.strip():
                paragraphs.append((paragraph_number, block.text))
        else:
            flush_paragraphs()
            table_number += 1
            rows = ([cell.text for cell in row.cells] for row in block.rows)
            sections.extend(tabular_sections(rows, f"Table {table_number}"))
    flush_paragraphs()
    return sections


def read_csv(text: str) -> list[Section]:
    try:
        dialect = csv.Sniffer().sniff(text[:16384], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(tabular_sections(csv.reader(StringIO(text, newline=""), dialect=dialect)))


def read_xlsx(data: bytes) -> list[Section]:
    workbook = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
    try:
        sections = []
        for sheet in workbook.worksheets:
            sheet.reset_dimensions()
            rows = (
                [f"{get_column_letter(col)}={value}" if value is not None else ""
                 for col, value in enumerate(row, start=1)]
                for row in sheet.iter_rows(values_only=True)
            )
            sections.extend(tabular_sections(rows, f"Sheet {sheet.title}"))
        return sections
    finally:
        workbook.close()


def row_location(unit: str, first: int, last: int) -> str:
    return f"{unit} {first}" if first == last else f"{unit}s {first}–{last}"


def tabular_sections(rows: Iterable[list[str]], label: str = "") -> Iterator[Section]:
    batch: list[tuple[int, str]] = []
    length = 0
    first_row = ""
    for number, row in enumerate(rows, start=1):
        if not any(value.strip() for value in row):
            continue
        line = f"{number}: " + " | ".join(value.replace("\n", " ↵ ").replace("\r", "") for value in row)
        if not first_row:
            first_row = line
        if batch and (length + len(line) > 5000 or len(batch) >= 32):
            yield table_section(batch, label, first_row)
            batch = []
            length = 0
        batch.append((number, line))
        length += len(line)
    if batch:
        yield table_section(batch, label, first_row)


def table_section(batch: list[tuple[int, str]], label: str, first_row: str) -> Section:
    location = row_location("Row", batch[0][0], batch[-1][0])
    if label:
        location = f"{label} · {location}"
    context = f"First populated row: {first_row[:600]}"
    return Section(location, "\n".join(line for _, line in batch), context)

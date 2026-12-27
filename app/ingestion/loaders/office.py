"""Office document parsing with python-docx and python-pptx.

The previous version used `unstructured.partition.auto`, which crashed the whole
Python process (no error, no traceback) on at least one .pptx file. These two
libraries are already dependencies and they fail with normal exceptions.
"""

import logfire


def _parse_docx(file_path: str) -> str:
    from docx import Document

    document = Document(file_path)
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _parse_pptx(file_path: str) -> str:
    from pptx import Presentation

    presentation = Presentation(file_path)
    parts: list[str] = []
    for slide in presentation.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    line = "".join(run.text for run in paragraph.runs).strip()
                    if line:
                        parts.append(line)
            if getattr(shape, "has_table", False):
                for row in shape.table.rows:
                    cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
    return "\n".join(parts)


def parse_office(file_path: str) -> str:
    """Extract text from a .docx or .pptx file."""
    with logfire.span("Office Document Parsing", filename=file_path):
        try:
            if file_path.lower().endswith(".pptx"):
                full_text = _parse_pptx(file_path)
            else:
                full_text = _parse_docx(file_path)

            if not full_text.strip():
                logfire.warning(f"Office parser returned empty text for {file_path}")
            else:
                logfire.info(f"Successfully parsed {len(full_text)} characters")
            return full_text
        except Exception as e:
            logfire.error(f"Office Parse Failed: {e}")
            raise

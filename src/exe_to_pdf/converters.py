from __future__ import annotations

import csv
import os
import shutil
import subprocess
import tempfile
from collections import deque
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from exe_to_pdf.core import ExtractionError, extract_pdf

class ConversionError(ValueError):
    """Raised when a conversion cannot be completed."""

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
PDF_MIME = "application/pdf"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# Metadata stays out of public tuple return for API compatibility.
_LAST_CONVERSION_INFO: dict[str, object] = {}

def conversion_info() -> dict[str, object]:
    return dict(_LAST_CONVERSION_INFO)

def _extension(name: str) -> str:
    return Path(name).suffix.lower()

def _image_to_image(source: bytes, output_format: str) -> tuple[bytes, str, str]:
    try:
        from PIL import Image, ImageOps
    except ImportError as error:
        raise ConversionError("Pillow belum terpasang.") from error
    try:
        image = ImageOps.exif_transpose(Image.open(BytesIO(source)))
        icc = image.info.get("icc_profile")
        if output_format in {"JPEG", "PDF"} and (image.mode in {"RGBA", "LA", "P"} or "transparency" in image.info):
            rgba = image.convert("RGBA")
            canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            image = Image.alpha_composite(canvas, rgba).convert("RGB")
        elif output_format in {"JPEG", "PDF"} and image.mode not in {"RGB", "L"}:
            image = image.convert("RGB")
        output = BytesIO()
        options = {"icc_profile": icc} if icc else {}
        if output_format == "JPEG":
            options.update(quality=92, optimize=True)
        elif output_format == "WEBP":
            options.update(quality=90)
        image.save(output, format=output_format, **options)
    except Exception as error:
        raise ConversionError("File gambar tidak valid atau rusak.") from error
    extension = output_format.lower().replace("jpeg", "jpg")
    return output.getvalue(), extension, f"image/{extension}"

def _load_image(source: bytes):
    try:
        from PIL import Image, ImageOps
    except ImportError as error:
        raise ConversionError("Pillow belum terpasang.") from error
    try:
        return ImageOps.exif_transpose(Image.open(BytesIO(source))).convert("RGBA")
    except Exception as error:
        raise ConversionError("File gambar tidak valid atau rusak.") from error

def _remove_background(image, tolerance: int = 48):
    width, height = image.size
    pixels = image.load()
    samples = [pixels[0, 0], pixels[width - 1, 0], pixels[0, height - 1], pixels[width - 1, height - 1]]
    threshold = tolerance * tolerance
    queue = deque()
    visited = bytearray(width * height)
    for x in range(width): queue.extend(((x, 0), (x, height - 1)))
    for y in range(1, height - 1): queue.extend(((0, y), (width - 1, y)))
    while queue:
        x, y = queue.popleft(); index = y * width + x
        if visited[index]: continue
        visited[index] = 1; pixel = pixels[x, y]
        if min(sum((pixel[c] - sample[c]) ** 2 for c in range(3)) for sample in samples) > threshold: continue
        pixels[x, y] = (*pixel[:3], 0)
        if x: queue.append((x - 1, y))
        if x + 1 < width: queue.append((x + 1, y))
        if y: queue.append((x, y - 1))
        if y + 1 < height: queue.append((x, y + 1))
    return image

def _fit_background(background, size: tuple[int, int]):
    from PIL import Image
    scale = max(size[0] / background.width, size[1] / background.height)
    resized = background.resize((round(background.width * scale), round(background.height * scale)), Image.Resampling.LANCZOS)
    left = (resized.width - size[0]) // 2; top = (resized.height - size[1]) // 2
    return resized.crop((left, top, left + size[0], top + size[1]))

def edit_image(source: bytes, operation: str, background: bytes | None = None, background_color: str = "#E8F1FF") -> tuple[bytes, str, str]:
    try:
        from PIL import Image, ImageColor
    except ImportError as error: raise ConversionError("Pillow belum terpasang.") from error
    image = _remove_background(_load_image(source), tolerance=64)
    if operation == "REMOVE_BG": result = image
    elif operation == "REPLACE_BG_COLOR":
        try: color = ImageColor.getrgb(background_color)
        except ValueError as error: raise ConversionError("Warna background tidak valid.") from error
        result = Image.alpha_composite(Image.new("RGBA", image.size, (*color, 255)), image)
    elif operation == "REPLACE_BG_IMAGE":
        if background is None: raise ConversionError("Tambahkan gambar background kedua.")
        result = Image.alpha_composite(_fit_background(_load_image(background), image.size), image)
    else: raise ConversionError("Operasi background tidak dikenal.")
    output = BytesIO(); result.save(output, format="PNG")
    return output.getvalue(), "png", "image/png"

def _open_pdf(source: bytes):
    try:
        import fitz
        document = fitz.open(stream=source, filetype="pdf")
        if document.needs_pass:
            document.close(); raise ConversionError("PDF dilindungi password dan tidak dapat dibuka.")
        if not document.page_count:
            document.close(); raise ConversionError("PDF tidak memiliki halaman.")
        return document
    except ConversionError: raise
    except Exception as error:
        raise ConversionError("File PDF tidak valid atau rusak.") from error

def _pixmap_to_jpeg(pixmap) -> bytes:
    from PIL import Image
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    output = BytesIO()
    image.save(output, format="JPEG", quality=92, optimize=True)
    return output.getvalue()

def _pdf_to_images(source: bytes, output_format: str, dpi: int = 144, source_name: str = "dokumen.pdf") -> tuple[bytes, str, str]:
    import fitz
    document = _open_pdf(source)
    try:
        matrix = fitz.Matrix(max(1, dpi / 72), max(1, dpi / 72))
        extension = "jpg" if output_format == "JPEG" else "png"
        if document.page_count == 1:
            pixmap = document[0].get_pixmap(matrix=matrix, alpha=False)
            if extension == "jpg":
                return _pixmap_to_jpeg(pixmap), extension, "image/jpeg"
            return pixmap.tobytes(extension), extension, "image/png"
        output = BytesIO()
        with ZipFile(output, "w", ZIP_DEFLATED) as archive:
            for index, page in enumerate(document, 1):
                rect = page.rect; width = int(rect.width * dpi / 72); height = int(rect.height * dpi / 72)
                if width <= 0 or height <= 0 or width * height > 120_000_000:
                    raise ConversionError("Ukuran halaman PDF terlalu besar untuk dirender.")
                pixmap = page.get_pixmap(matrix=matrix, alpha=False)
                data = _pixmap_to_jpeg(pixmap) if extension == "jpg" else pixmap.tobytes(extension)
                archive.writestr(f"{Path(source_name).stem}_halaman-{index:03d}.{extension}", data)
        return output.getvalue(), "zip", "application/zip"
    finally: document.close()

def _pdf_to_docx(source: bytes) -> tuple[bytes, str, str]:
    try:
        with tempfile.TemporaryDirectory() as folder:
            input_path = Path(folder) / "input.pdf"; output_path = Path(folder) / "output.docx"; input_path.write_bytes(source)
            try:
                from pdf2docx import Converter
                converter = Converter(str(input_path)); converter.convert(str(output_path)); converter.close()
                return output_path.read_bytes(), "docx", DOCX_MIME
            except (ImportError, Exception):
                pass
    except OSError as error: raise ConversionError("Gagal menyiapkan konversi PDF ke DOCX.") from error
    try:
        from docx import Document
    except ImportError as error: raise ConversionError("python-docx belum terpasang.") from error
    pdf = _open_pdf(source); document = Document(); has_text = False
    try:
        for index, page in enumerate(pdf):
            if index: document.add_page_break()
            text = page.get_text("text").strip(); has_text |= bool(text)
            document.add_paragraph(text or "[Halaman scan: tidak ada teks yang dapat diekstrak]")
    finally: pdf.close()
    if not has_text: raise ConversionError("PDF berupa gambar scan; OCR diperlukan untuk mengambil teks.")
    output = BytesIO(); document.save(output)
    return output.getvalue(), "docx", DOCX_MIME

def _pdf_to_xlsx(source: bytes) -> tuple[bytes, str, str]:
    try:
        from openpyxl import Workbook
    except ImportError as error: raise ConversionError("openpyxl belum terpasang.") from error
    pdf = _open_pdf(source); workbook = Workbook(); workbook.remove(workbook.active); has_text = False
    try:
        text_sheet = workbook.create_sheet("Teks"); text_sheet.append(["Halaman", "Baris"])
        for page_number, page in enumerate(pdf, 1):
            tables = []
            try: tables = page.find_tables().tables
            except Exception: pass
            for table_index, table in enumerate(tables, 1):
                sheet = workbook.create_sheet(f"Hal{page_number}_Tabel{table_index}"[:31])
                for row in table.extract(): sheet.append([cell or "" for cell in row])
                has_text = True
            for line in page.get_text("text").splitlines():
                if line.strip() and not any(line.strip() in str(cell) for table in tables for row in table.extract() for cell in row):
                    text_sheet.append([page_number, line]); has_text = True
    finally: pdf.close()
    if not has_text: raise ConversionError("PDF berupa gambar scan; OCR diperlukan untuk membuat Excel.")
    output = BytesIO(); workbook.save(output)
    return output.getvalue(), "xlsx", XLSX_MIME

def _find_soffice() -> str | None:
    return shutil.which("soffice") or next((str(Path(p) / "soffice.exe") for p in (r"C:\Program Files\LibreOffice\program", r"C:\Program Files (x86)\LibreOffice\program") if (Path(p) / "soffice.exe").exists()), None)

def _docx_to_pdf(source: bytes) -> tuple[bytes, str, str]:
    _LAST_CONVERSION_INFO.clear()
    with tempfile.TemporaryDirectory() as folder:
        input_path = Path(folder) / "input.docx"; input_path.write_bytes(source)
        soffice = _find_soffice()
        if soffice:
            try:
                result = subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", folder, str(input_path)], capture_output=True, timeout=120, check=False)
                output_path = input_path.with_suffix(".pdf")
                if result.returncode == 0 and output_path.exists():
                    _LAST_CONVERSION_INFO.update(engine="LibreOffice")
                    return output_path.read_bytes(), "pdf", PDF_MIME
            except (OSError, subprocess.TimeoutExpired):
                pass
        try:
            from docx import Document
            from docx.document import Document as _Document
            from docx.table import Table as DocxTable
            from docx.text.paragraph import Paragraph as DocxParagraph
            from reportlab.lib import colors
            from reportlab.lib.pagesizes import A4
            from reportlab.lib.styles import getSampleStyleSheet
            from reportlab.lib.units import mm
            from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
            from xml.sax.saxutils import escape
            document = Document(BytesIO(source))
        except Exception as error:
            raise ConversionError("File DOCX tidak valid atau rusak.") from error

        def blocks(parent):
            body = parent.element.body if isinstance(parent, _Document) else parent._tc
            for child in body.iterchildren():
                if child.tag.endswith('}p'): yield DocxParagraph(child, parent)
                elif child.tag.endswith('}tbl'): yield DocxTable(child, parent)

        def run_markup(run):
            text = escape(run.text or '').replace('\\n', '<br/>')
            if run.bold: text = f'<b>{text}</b>'
            if run.italic: text = f'<i>{text}</i>'
            if run.underline: text = f'<u>{text}</u>'
            if run.font.color and run.font.color.rgb: text = f'<font color="#{run.font.color.rgb}">{text}</font>'
            if run.font.size: text = f'<font size="{max(1, run.font.size.pt):.1f}">{text}</font>'
            return text

        def paragraph_markup(paragraph):
            return ''.join(run_markup(run) for run in paragraph.runs) or escape(paragraph.text)

        def inline_images(paragraph):
            images = []
            for run in paragraph.runs:
                for blip in run._r.xpath('.//a:blip'):
                    try:
                        blob = run.part.related_parts[blip.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed')].blob
                        image = Image(BytesIO(blob)); image._restrictSize(A4[0] - 36*mm, 100*mm); images.append(image)
                    except (KeyError, ValueError, OSError):
                        continue
            return images

        styles = getSampleStyleSheet(); output = BytesIO(); width = A4[0] - 36*mm
        pdf = SimpleDocTemplate(output, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm, topMargin=18*mm, bottomMargin=18*mm)
        story = []
        for block in blocks(document):
            if isinstance(block, DocxParagraph):
                if block._p.xpath('./w:br[@w:type="page"]'): story.append(PageBreak())
                if not block.text and not inline_images(block): story.append(Spacer(1, 3*mm)); continue
                style_name = block.style.name if block.style else "Body Text"
                style = styles["Title"] if style_name == "Title" else styles.get(style_name, styles["BodyText"])
                if style_name.startswith("Heading"): style = styles.get(style_name, styles["Heading1"])
                bullet = None
                if style_name.lower().startswith("list bullet"): bullet = u'?'
                elif style_name.lower().startswith("list number"): bullet = "1."
                story.append(Paragraph(paragraph_markup(block), style, bulletText=bullet))
                story.append(Spacer(1, 2*mm))
                story.extend(inline_images(block))
            else:
                rows = [[Paragraph(escape(cell.text), styles["BodyText"]) for cell in row.cells] for row in block.rows]
                if rows:
                    count = max(map(len, rows)); table = Table(rows, colWidths=[width/count]*count, repeatRows=1)
                    seen = {}
                    for r, row in enumerate(block.rows):
                        for c, cell in enumerate(row.cells):
                            key = id(cell._tc)
                            if key in seen:
                                table.setStyle(TableStyle([("SPAN", (seen[key][1], seen[key][0]), (c, r))]))
                            else: seen[key] = (r, c)
                    table.setStyle(TableStyle([("GRID", (0,0), (-1,-1), .5, colors.grey), ("VALIGN", (0,0), (-1,-1), "TOP")]))
                    story.append(table); story.append(Spacer(1, 3*mm))
        if not story: raise ConversionError("DOCX tidak memiliki isi.")
        _LAST_CONVERSION_INFO.update(engine="ReportLab", warning="Tampilan bisa sedikit berbeda; pasang LibreOffice untuk hasil paling mirip Word.")
        pdf.build(story)
        return output.getvalue(), "pdf", PDF_MIME

def _xlsx_to_pdf(source: bytes) -> tuple[bytes, str, str]:
    _LAST_CONVERSION_INFO.clear()
    try:
        from openpyxl import load_workbook
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle, PageBreak
        from xml.sax.saxutils import escape
        formulas = load_workbook(BytesIO(source), data_only=False)
        workbook = load_workbook(BytesIO(source), data_only=True)
    except (ImportError, BadZipFile, ValueError, KeyError) as error:
        raise ConversionError("File XLSX tidak valid atau rusak.") from error
    styles = getSampleStyleSheet(); styles["BodyText"].fontSize = 7; styles["BodyText"].leading = 8
    output = BytesIO(); page_size = landscape(A4); margin = 10*mm; available = page_size[0] - 2*margin
    pdf = SimpleDocTemplate(output, pagesize=page_size, rightMargin=margin, leftMargin=margin, topMargin=margin, bottomMargin=margin)
    story = []; font = _font_name()
    for sheet in workbook.worksheets:
        formula_sheet = formulas[sheet.title]; values = list(sheet.iter_rows())
        if not values: continue
        max_col = max((cell.column for row in values for cell in row if cell.value is not None), default=0)
        max_row = max((cell.row for row in values for cell in row if cell.value is not None), default=0)
        if not max_col or not max_row: continue
        widths = [max(75, min(180, (sheet.column_dimensions.get(chr(64+i)).width if sheet.column_dimensions.get(chr(64+i)) else 10) * 5.2)) if i <= 26 else 75 for i in range(1, max_col + 1)]
        chunks=[]; current=[]; total=0
        for index, width in enumerate(widths):
            if current and total + width > available: chunks.append(current); current=[]; total=0
            current.append(index); total += width
        if current: chunks.append(current)
        for chunk_index, chunk in enumerate(chunks):
            if chunk_index: story.append(PageBreak())
            story.extend((Paragraph(escape(sheet.title), styles["Heading2"]), Spacer(1, 2*mm)))
            rows=[]
            for row_number in range(1, max_row + 1):
                rendered=[]
                for col_index in chunk:
                    cell = sheet.cell(row_number, col_index + 1); value = cell.value
                    if value is None:
                        formula = formula_sheet.cell(row_number, col_index + 1).value
                        value = formula if isinstance(formula, str) and formula.startswith("=") else ""
                    text = escape(str(value))
                    rendered.append(Paragraph(text, styles["BodyText"]))
                rows.append(rendered)
            table = Table(rows, colWidths=[widths[i] for i in chunk], repeatRows=1)
            commands = [("GRID", (0,0), (-1,-1), .5, colors.grey), ("VALIGN", (0,0), (-1,-1), "TOP"), ("BACKGROUND", (0,0), (-1,0), colors.HexColor("#EAF2FF"))]
            for i, col_index in enumerate(chunk):
                cell = sheet.cell(1, col_index + 1)
                if cell.font.bold: commands.append(("FONTNAME", (i,0), (i,0), "Helvetica-Bold"))
            table.setStyle(TableStyle(commands)); story.extend((table, Spacer(1, 5*mm)))
    if not story: raise ConversionError("Workbook tidak memiliki sel berisi data.")
    uncached = [f"{s.title}!{c.coordinate}" for s in formulas.worksheets for row in s.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("=") and workbook[s.title][c.coordinate].value is None]
    if uncached: _LAST_CONVERSION_INFO["warning"] = "Beberapa rumus tidak memiliki nilai cache: " + ", ".join(uncached[:8])
    workbook.close(); formulas.close()
    _LAST_CONVERSION_INFO.setdefault("engine", "ReportLab")
    pdf.build(story)
    return output.getvalue(), "pdf", PDF_MIME

def _font_name():
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        candidates = [Path(__file__).parent / "fonts" / "DejaVuSans.ttf", Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "arial.ttf", Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / "segoeui.ttf"]
        for path in candidates:
            if path.exists():
                pdfmetrics.registerFont(TTFont("ConvertlyUnicode", str(path))); return "ConvertlyUnicode"
    except Exception: pass
    return "Helvetica"

def _decode_text(source: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "cp1252"):
        try: return source.decode(encoding)
        except UnicodeDecodeError: continue
    raise ConversionError("Encoding file teks tidak didukung.")

def _text_to_pdf(source: bytes, csv_mode: bool = False) -> tuple[bytes, str, str]:
    try:
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfgen.canvas import Canvas
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle
        from reportlab.lib import colors
    except ImportError as error: raise ConversionError("ReportLab belum terpasang.") from error
    text = _decode_text(source); output=BytesIO(); font=_font_name()
    if csv_mode:
        try: dialect=csv.Sniffer().sniff(text[:8192], delimiters=",;\t")
        except csv.Error: dialect=csv.excel
        rows=list(csv.reader(StringIO(text), dialect));
        if not rows: raise ConversionError("CSV tidak memiliki data.")
        styles=ParagraphStyle("csv", fontName=font, fontSize=7, leading=9); data=[[Paragraph(str(cell).replace("&", "&amp;").replace("<", "&lt;"), styles) for cell in row] for row in rows]; count=max(map(len,data)); widths=[max(35, min(150, max((len(row[i].getPlainText()) if i<len(row) else 0 for row in data), default=1)*3+8)) for i in range(count)]; width=landscape(A4)[0]-20*mm; scale=min(1,width/sum(widths)); widths=[x*scale for x in widths]; pdf=SimpleDocTemplate(output,pagesize=landscape(A4),rightMargin=10*mm,leftMargin=10*mm,topMargin=10*mm,bottomMargin=10*mm); table=Table(data,colWidths=widths,repeatRows=1); table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),.4,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.HexColor("#EAF2FF")),("VALIGN",(0,0),(-1,-1),"TOP")])); pdf.build([table])
    else:
        from reportlab.lib.pagesizes import A4
        from reportlab.platypus import Paragraph, Spacer
        style=ParagraphStyle("text", fontName=font, fontSize=9, leading=12, wordWrap="CJK"); story=[]
        for line in text.expandtabs(4).splitlines() or [""]: story.append(Paragraph(line.replace("&","&amp;").replace("<","&lt;"), style)); story.append(Spacer(1,2))
        SimpleDocTemplate(output,pagesize=A4,rightMargin=14*mm,leftMargin=14*mm,topMargin=14*mm,bottomMargin=14*mm).build(story)
    return output.getvalue(), "pdf", PDF_MIME

def _exe_to_pdf(source: bytes, source_name: str) -> tuple[bytes, str, str]:
    try: extracted=extract_pdf(source, source_name)
    except ExtractionError as error: raise ConversionError(str(error)) from error
    return extracted.pdf, "pdf", PDF_MIME

def convert(source: bytes, source_name: str, target: str, dpi: int = 144) -> tuple[bytes, str, str]:
    extension=_extension(source_name)
    image_targets={"JPG_TO_PNG":("PNG", {".jpg",".jpeg"}),"JPG_TO_WEBP":("WEBP", {".jpg",".jpeg"}),"JPG_TO_PDF":("PDF", {".jpg",".jpeg"}),"PNG_TO_JPG":("JPEG", {".png"}),"PNG_TO_WEBP":("WEBP", {".png"}),"PNG_TO_PDF":("PDF", {".png"}),"WEBP_TO_JPG":("JPEG", {".webp"}),"WEBP_TO_PNG":("PNG", {".webp"}),"WEBP_TO_PDF":("PDF", {".webp"})}
    if target in image_targets:
        fmt, allowed=image_targets[target]
        if extension not in allowed: raise ConversionError(f"Format ini membutuhkan file {next(iter(allowed)).replace('.', '').upper()}, bukan {extension or 'file tanpa ekstensi'}.")
        return _image_to_image(source,fmt)
    if extension==".pdf" and target in {"PDF_TO_JPG","PDF_TO_PNG"}: return _pdf_to_images(source,"JPEG" if target.endswith("JPG") else "PNG",dpi,source_name)
    if extension==".pdf" and target=="PDF_TO_DOCX": return _pdf_to_docx(source)
    if extension==".pdf" and target=="PDF_TO_XLSX": return _pdf_to_xlsx(source)
    if target=="DOCX_TO_PDF":
        if extension!=".docx": raise ConversionError("Konversi ini membutuhkan file DOCX.")
        return _docx_to_pdf(source)
    if target=="XLSX_TO_PDF":
        if extension!=".xlsx": raise ConversionError("Konversi ini membutuhkan file XLSX.")
        return _xlsx_to_pdf(source)
    if target in {"TXT_TO_PDF","CSV_TO_PDF"}:
        expected=".txt" if target.startswith("TXT") else ".csv"
        if extension!=expected: raise ConversionError(f"Konversi ini membutuhkan file {expected[1:].upper()}.")
        return _text_to_pdf(source,target.startswith("CSV"))
    if target=="EXE_TO_PDF":
        if extension!=".exe": raise ConversionError("Konversi ini membutuhkan file EXE Vaysoft.")
        return _exe_to_pdf(source,source_name)
    if target in {"JPG","PNG","WEBP","PDF"} and extension in IMAGE_EXTENSIONS: return _image_to_image(source,{"JPG":"JPEG","PNG":"PNG","WEBP":"WEBP","PDF":"PDF"}[target])
    if target in {"PNG","JPG"} and extension==".pdf": return _pdf_to_images(source,"PNG" if target=="PNG" else "JPEG",dpi,source_name)
    if target=="DOCX" and extension==".pdf": return _pdf_to_docx(source)
    if target=="XLSX" and extension==".pdf": return _pdf_to_xlsx(source)
    if target=="PDF" and extension in {".txt",".csv"}: return _text_to_pdf(source,extension==".csv")
    if extension==".exe" and target=="PDF": return _exe_to_pdf(source,source_name)
    raise ConversionError(f"Konversi {extension or 'file'} ke {target} belum tersedia.")

def output_name(source_name: str, extension: str, target: str | None = None) -> str:
    stem = Path(source_name).stem
    if extension == "zip":
        suffix = "jpg" if target and "JPG" in target.upper() else "png"
        return f"{stem}_{suffix}.zip"
    return f"{stem}.{extension}"

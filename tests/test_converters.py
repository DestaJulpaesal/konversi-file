from io import BytesIO
import unittest
from zipfile import ZipFile

import fitz
from docx import Document
from PIL import Image

from exe_to_pdf.converters import output_name
from openpyxl import Workbook

from exe_to_pdf.converters import ConversionError, convert
from exe_to_pdf.web_app import CONVERSION_CATEGORIES, CONVERSION_DETAILS, CONVERSIONS, SOURCE_FORMATS


class AcceptanceConversionTests(unittest.TestCase):
    def test_pdf_pages_return_zip_with_target_suffix(self):
        pdf = fitz.open()
        pdf.new_page().insert_text((72, 72), "one")
        pdf.new_page().insert_text((72, 72), "two")
        source = pdf.tobytes(); pdf.close()
        result, extension, mime = convert(source, "laporan.pdf", "PDF_TO_JPG")
        self.assertEqual((extension, mime), ("zip", "application/zip"))
        with ZipFile(BytesIO(result)) as archive:
            self.assertEqual(archive.namelist(), ["laporan_halaman-001.jpg", "laporan_halaman-002.jpg"])
        self.assertEqual(output_name("laporan.pdf", "zip", "PDF_TO_JPG"), "laporan_jpg.zip")

    def test_exif_orientation_and_alpha_background(self):
        image = Image.new("RGB", (2, 4), "red")
        exif = image.getexif(); exif[274] = 6
        source = BytesIO(); image.save(source, "JPEG", exif=exif)
        result, _, _ = convert(source.getvalue(), "foto.jpg", "JPG_TO_PNG")
        with Image.open(BytesIO(result)) as rotated:
            self.assertEqual(rotated.size, (4, 2))
        transparent = Image.new("RGBA", (2, 2), (255, 0, 0, 0))
        source = BytesIO(); transparent.save(source, "PNG")
        result, _, _ = convert(source.getvalue(), "logo.png", "PNG_TO_JPG")
        with Image.open(BytesIO(result)) as flattened:
            self.assertEqual(flattened.getpixel((0, 0)), (255, 255, 255))

    def test_malformed_pdf_uses_conversion_error(self):
        with self.assertRaisesRegex(ConversionError, "PDF tidak valid atau rusak"):
            convert(b"not pdf", "broken.pdf", "PDF_TO_PNG")


class DocumentConversionTests(unittest.TestCase):
    def test_every_catalog_item_has_a_description_and_input_format(self):
        conversion_keys = set(CONVERSIONS)
        categorized_keys = set().union(*CONVERSION_CATEGORIES.values())

        self.assertEqual(conversion_keys, set(CONVERSION_DETAILS))
        self.assertEqual(conversion_keys, set(SOURCE_FORMATS))
        self.assertEqual(conversion_keys, categorized_keys)

    def test_docx_to_pdf_includes_paragraphs_and_tables(self):
        document = Document()
        document.add_heading("Laporan", level=1)
        document.add_paragraph("Ringkasan konversi")
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Nama"
        table.cell(0, 1).text = "Desta"
        source = BytesIO()
        document.save(source)

        result, extension, mime = convert(source.getvalue(), "laporan.docx", "DOCX_TO_PDF")

        self.assertEqual((extension, mime), ("pdf", "application/pdf"))
        with fitz.open(stream=result, filetype="pdf") as pdf:
            text = "\n".join(page.get_text() for page in pdf)
        self.assertIn("Ringkasan konversi", text)
        self.assertIn("Desta", text)

    def test_xlsx_to_pdf_includes_data_from_each_sheet(self):
        workbook = Workbook()
        first = workbook.active
        first.title = "Ringkasan"
        first.append(["Produk", "Jumlah"])
        first.append(["Pensil", 12])
        second = workbook.create_sheet("Catatan")
        second.append(["Perlu diperiksa"])
        source = BytesIO()
        workbook.save(source)

        result, extension, mime = convert(source.getvalue(), "data.xlsx", "XLSX_TO_PDF")

        self.assertEqual((extension, mime), ("pdf", "application/pdf"))
        with fitz.open(stream=result, filetype="pdf") as pdf:
            text = "\n".join(page.get_text() for page in pdf)
        self.assertIn("Pensil", text)
        self.assertIn("Perlu diperiksa", text)

    def test_document_conversions_require_the_matching_input_format(self):
        with self.assertRaisesRegex(ConversionError, "membutuhkan file DOCX"):
            convert(b"not a document", "laporan.txt", "DOCX_TO_PDF")
        with self.assertRaisesRegex(ConversionError, "membutuhkan file XLSX"):
            convert(b"not a spreadsheet", "data.csv", "XLSX_TO_PDF")

    def test_document_conversions_report_corrupt_files(self):
        with self.assertRaisesRegex(ConversionError, "DOCX tidak valid"):
            convert(b"not a document", "laporan.docx", "DOCX_TO_PDF")
        with self.assertRaisesRegex(ConversionError, "XLSX tidak valid"):
            convert(b"not a spreadsheet", "data.xlsx", "XLSX_TO_PDF")


if __name__ == "__main__":
    unittest.main()

"""Reads one untrusted file in a short-lived process of its own. uploads.py starts it with `python -I`.

The process gets no settings and no secrets, and it imports nothing from the project. The file arrives on standard
input and the answer leaves as JSON. The parent ends the process when it takes too long.
"""
import json
import re
import sys
import zlib
from io import BytesIO
from itertools import islice

MEMORY = 1024 ** 3
UNPACKED = 100 * 1024 ** 2
MAX_ROWS = 500
STREAM = re.compile(rb"(?<!end)stream\r?\n")
STRUCTURE = re.compile(rb"/(?:ObjStm|XRef)")
# Parts of a PDF that run code, start programs or carry another file. A worksheet or an answer needs none of them.
ACTIVE = {"JavaScript", "Launch", "EmbeddedFile", "EmbeddedFiles", "EF", "RichMedia", "RichMediaContent", "XFA"}
ACTIVE_TEXT = re.compile(rb"/(?:JavaScript|Launch|EmbeddedFiles?|RichMedia)\b")


class Refused(Exception):
    """Status code, the sentence for the user and, for active content, the kind of security event."""


def bound(data, only=None):
    """Refuse a small file that grows without limit when unpacked, before a reader unpacks it in one piece."""
    left = UNPACKED
    for found in STREAM.finditer(data):
        if only and not only.search(data, max(0, found.start() - 500), found.start()):
            continue
        end = data.find(b"endstream", found.end())
        part, unpack = data[found.end():end if end > 0 else None], zlib.decompressobj()
        try:
            while part and left >= 0:
                left -= len(unpack.decompress(part, 1 << 20))
                part = unpack.unconsumed_tail
        except zlib.error:
            continue  # Not compressed this way.
        if left < 0:
            raise Refused(413, "PDF açılınca çok büyüyor. Daha sade bir dosya yükleyin.")


def pages(data, limit):
    """Tables and text of every page."""
    import pdfplumber
    bound(data)
    result = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        if len(pdf.pages) > limit:
            raise Refused(413, f"PDF en fazla {limit} sayfa olabilir.")
        for page in pdf.pages:
            if len(page.chars) > 20000 or len(page.lines) + len(page.rects) + len(page.curves) > 5000:
                raise Refused(413, "PDF sayfası çok yoğun. Excel veya CSV dosyası yükleyin.")
            result.append((page.extract_tables(), page.extract_text() or ""))
            page.close()
    return result


def check(data, _):
    """Walk every object, also the ones inside compressed object streams, and refuse active content."""
    from pdfminer.pdfdocument import PDFDocument, PDFPasswordIncorrect
    from pdfminer.pdfexceptions import PDFObjectNotFound
    from pdfminer.pdfpage import PDFPage
    from pdfminer.pdfparser import PDFParser
    from pdfminer.pdftypes import PDFStream
    from pdfminer.psparser import PSLiteral
    bound(data, only=STRUCTURE)
    try:
        document = PDFDocument(PDFParser(BytesIO(data)))
    except PDFPasswordIncorrect:
        raise Refused(415, "Şifreli PDF yüklenemez. Şifresini kaldırıp yeniden yükleyin.") from None
    found, todo = bool(ACTIVE_TEXT.search(data)), []
    for number in {number for table in document.xrefs for number in table.get_objids()}:
        try:
            todo.append(document.getobj(number))
        except PDFObjectNotFound:
            continue
        while todo and not found:
            item = todo.pop()
            item = item.attrs if isinstance(item, PDFStream) else item
            if isinstance(item, dict):
                found = not ACTIVE.isdisjoint(item)
                todo.extend(item.values())
            elif isinstance(item, (list, tuple)):
                todo.extend(item)
            elif isinstance(item, PSLiteral):
                found = item.name in ACTIVE
        if found:
            break
    if found:
        raise Refused(415, "PDF içinde çalışabilen içerik veya gömülü dosya var. Belgeyi PDF olarak yazdırıp yeniden yükleyin.",
                      "file_refused")
    if not next(PDFPage.create_pages(document), None):
        raise Refused(415, "PDF içinde sayfa yok.")


def xls(data, _):
    """Rows of the first sheet of an old Excel file."""
    import xlrd
    book = xlrd.open_workbook(file_contents=data, logfile=sys.stderr, on_demand=True)

    def value(cell):
        if cell.ctype == xlrd.XL_CELL_DATE:
            return xlrd.xldate_as_datetime(cell.value, book.datemode).time().isoformat()
        return None if cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK, xlrd.XL_CELL_ERROR) else cell.value
    return [[value(cell) for cell in row] for row in islice(book.sheet_by_index(0).get_rows(), MAX_ROWS)]


if __name__ == "__main__":
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))
    except ImportError:
        pass  # Windows has no such limit. The size checks above and the parent's clock remain.
    task, number = sys.argv[1:]
    try:
        answer = {"result": {"pages": pages, "check": check, "xls": xls}[task](sys.stdin.buffer.read(), int(number))}
    except Refused as refusal:
        answer = {"refused": refusal.args}
    sys.stdout.buffer.write(json.dumps(answer).encode())

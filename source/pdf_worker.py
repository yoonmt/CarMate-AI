"""Bounded, local extraction subprocess. No document execution, files, or network."""
import json
import re
import sys
from time import perf_counter
from io import BytesIO

from pypdf import PdfReader
from pypdf.errors import PyPdfError

MAX_BYTES=12*1024**2
MAX_PAGES=120
MAX_TEXT=250_000
INJECTION=re.compile(r"ignore.{0,35}(?:previous|system|instruction)|system prompt|(?:이전|위의|시스템).{0,18}(?:무시|지시)|<\|(?:im_start|im_end)|\[INST\]|role\s*:\s*system",re.I)

def extract(data,first,last,container_limit=MAX_PAGES):
    start=perf_counter()
    if not 0<len(data)<=MAX_BYTES or not re.match(rb"%PDF-[12]\.\d\b",data):
        raise ValueError("PDF 파일 형식 또는 크기가 올바르지 않습니다.")
    if not data[-2048:].rstrip().endswith(b"%%EOF"):
        raise ValueError("PDF 끝 표식이 없거나 파일이 손상되었습니다.")
    with BytesIO(data) as stream:
        doc=PdfReader(stream,strict=True)
        if doc.is_encrypted:
            raise ValueError("암호화된 PDF는 지원하지 않습니다.")
        page_count=len(doc.pages)
        if not 1<=page_count<=container_limit:
            raise ValueError(f"PDF는 1~{container_limit}쪽이어야 합니다.")
        if not 1<=first<=last<=page_count or last-first+1>MAX_PAGES:
            raise ValueError("처리할 PDF 쪽 범위를 확인해 주세요.")
        validation=perf_counter()-start
        pages=[]
        chars=0
        for number in range(first,last+1):
            tick=perf_counter()
            try:
                raw=doc.pages[number-1].extract_text(extraction_mode="layout") or ""
            except (PyPdfError,RuntimeError):
                pages.append(dict(pdf_page=number,status="extract_error",text="",seconds=perf_counter()-tick,
                                  removed_lines=0))
                continue
            chars+=len(raw)
            if chars>MAX_TEXT:
                raise ValueError("문서의 추출 텍스트가 처리 한도를 초과했습니다.")
            lines=raw.splitlines()
            kept=[line for line in lines if not INJECTION.search(line)]
            text="\n".join(kept).strip()
            pages.append(dict(pdf_page=number,status="text" if text else "no_usable_text",
                              text=text,removed_lines=len(lines)-len(kept),seconds=perf_counter()-tick))
        return dict(page_count=page_count,validation_s=validation,pages=pages,raw_chars=chars)

if __name__=="__main__":
    try:
        result=extract(sys.stdin.buffer.read(MAX_BYTES+1),*(int(x) for x in sys.argv[1:4]))
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,RuntimeError,PyPdfError) as exc:
        print(json.dumps({"error":str(exc)},ensure_ascii=False))

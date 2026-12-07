import re, unicodedata
def normalize_text(value):
    if value is None: return ""
    value=unicodedata.normalize("NFKC",str(value)).casefold()
    return re.sub(r"\s+"," ",re.sub(r"[^\w\s]"," ",value)).strip()
def normalize_isbn(value):
    if not value: return None
    value=re.sub(r"[^0-9Xx]","",str(value)).upper()
    return value if len(value) in (10,13) else None

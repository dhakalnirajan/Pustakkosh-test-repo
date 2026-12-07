from rapidfuzz import fuzz
from .normalize import normalize_text, normalize_isbn

def duplicate_score(a,b):
    ia,ib=normalize_isbn(a.get("isbn")),normalize_isbn(b.get("isbn"))
    if ia and ib and ia==ib: return 1.0,"exact_isbn"
    title=fuzz.token_sort_ratio(normalize_text(a.get("title")),normalize_text(b.get("title")))/100
    author=fuzz.token_sort_ratio(normalize_text(a.get("author")),normalize_text(b.get("author")))/100
    year=1.0 if a.get("year") and a.get("year")==b.get("year") else 0.0
    return .65*title+.25*author+.10*year,"fuzzy_metadata"

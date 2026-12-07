import { useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import { ArrowRight, Clock3, Command, Search, X } from "lucide-react";
import { api } from "../lib/api";
import type { Book } from "../types";
import { BookCover } from "./BookCover";

type Props = {
  onOpenBook: (book: Book) => void;
  onSearchAll: (query: string) => void;
};

type SearchResponse = { items: Book[]; total: number };
const RECENT_KEY = "pustakosh_search_recent_queries";

function readRecent(): string[] {
  try {
    const value = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string").slice(0, 6) : [];
  } catch { return []; }
}

export function SearchCommandPopover({ onOpenBook, onSearchAll }: Props) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Book[]>([]);
  const [total, setTotal] = useState(0);
  const [recent, setRecent] = useState<string[]>(readRecent);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);
  const inputRef = useRef<HTMLInputElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const onGlobalKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const editing = Boolean(target?.closest("input, textarea, select, [contenteditable='true']"));
      const command = (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k";
      if (!open && !editing && (event.key === "/" || command)) {
        event.preventDefault();
        setOpen(true);
      }
      if (open && event.key === "Escape") {
        event.preventDefault();
        close();
      }
      if (open && event.key === "Tab") {
        const focusable = dialogRef.current?.querySelectorAll<HTMLElement>(
          'button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
        );
        if (focusable?.length) {
          const first = focusable[0];
          const last = focusable[focusable.length - 1];
          if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
          else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
        }
      }
    };
    window.addEventListener("keydown", onGlobalKey);
    return () => window.removeEventListener("keydown", onGlobalKey);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const timer = window.setTimeout(() => inputRef.current?.focus(), 0);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const clean = query.trim().slice(0, 120);
    if (clean.length < 2) {
      setResults([]); setTotal(0); setLoading(false); setFailed(false); setActiveIndex(-1);
      return;
    }
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoading(true); setFailed(false);
      const params = new URLSearchParams({ q: clean, limit: "7", offset: "0", sort: "popular" });
      api<SearchResponse>(`/catalog/search?${params.toString()}`, { signal: controller.signal })
        .then((response) => {
          setResults(response.items); setTotal(response.total); setActiveIndex(response.items.length ? 0 : -1);
        })
        .catch((error: unknown) => {
          if (error instanceof DOMException && error.name === "AbortError") return;
          setResults([]); setTotal(0); setFailed(true);
        })
        .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    }, 275);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [open, query]);

  function close() {
    setOpen(false); setQuery(""); setResults([]); setFailed(false); setActiveIndex(-1);
    window.setTimeout(() => triggerRef.current?.focus(), 0);
  }

  function remember(value: string) {
    const clean = value.trim().slice(0, 120);
    if (!clean) return;
    const next = [clean, ...recent.filter((item) => item.toLowerCase() !== clean.toLowerCase())].slice(0, 6);
    setRecent(next);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(next)); } catch { /* Browser storage may be disabled. */ }
  }

  function selectBook(book: Book) {
    remember(query); close(); onOpenBook(book);
  }

  function searchAll(value: string) {
    const clean = value.trim().slice(0, 120);
    if (!clean) return;
    remember(clean); close(); onSearchAll(clean);
  }

  function handleInputKey(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown" && results.length) {
      event.preventDefault(); setActiveIndex((index) => (index + 1) % results.length);
    } else if (event.key === "ArrowUp" && results.length) {
      event.preventDefault(); setActiveIndex((index) => index <= 0 ? results.length - 1 : index - 1);
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (activeIndex >= 0 && results[activeIndex]) selectBook(results[activeIndex]);
      else searchAll(query);
    }
  }

  return (
    <>
      <button ref={triggerRef} type="button" className="global-search-trigger" onClick={() => setOpen(true)} aria-label="Open catalog search" title="Search books, authors and ISBNs" aria-haspopup="dialog" aria-expanded={open}>
        <Search size={15} /><span>Search books, authors, ISBN…</span><kbd><Command size={10} /> K</kbd>
      </button>
      {open && <div className="search-command-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) close(); }}>
        <section ref={dialogRef} className="search-command-dialog" role="dialog" aria-modal="true" aria-labelledby="search-command-title">
          <h2 id="search-command-title" className="visually-hidden">Search the Pustakosh catalog</h2>
          <div className="search-command-input-row"><Search size={19} /><input ref={inputRef} role="combobox" aria-expanded="true" aria-controls="search-command-results" aria-activedescendant={activeIndex >= 0 ? `search-result-${activeIndex}` : undefined} aria-autocomplete="list" value={query} onChange={(event) => setQuery(event.target.value.slice(0, 120))} onKeyDown={handleInputKey} placeholder="Search books, authors, ISBN, subjects…" /><kbd>ESC</kbd><button type="button" onClick={close} aria-label="Close search"><X size={17} /></button></div>
          <div className="search-command-results" id="search-command-results" role="listbox" aria-label="Catalog search suggestions" aria-live="polite">
            {query.trim().length < 2 ? <>
              <div className="search-command-section-title">{recent.length ? "RECENT SEARCHES" : "START EXPLORING"}</div>
              {recent.length ? recent.map((item) => <button type="button" key={item} className="search-recent-row" onClick={() => searchAll(item)}><Clock3 size={15} /><span>{item}</span><ArrowRight size={14} /></button>) : <p className="search-command-hint">Search for a title, author, ISBN, language, or subject. Press “/” or Ctrl/⌘ K from anywhere to open this panel.</p>}
            </> : <>
              <div className="search-command-section-title">BOOKS <span>{loading ? "Searching…" : `${total.toLocaleString()} matches`}</span></div>
              {loading && <div className="search-command-skeletons"><i /><i /><i /></div>}
              {!loading && failed && <p className="search-command-hint">Quick search is temporarily unavailable. You can still open the full search page.</p>}
              {!loading && !failed && results.map((book, index) => <button type="button" role="option" aria-selected={activeIndex === index} id={`search-result-${index}`} key={book.id} className={`search-command-result ${activeIndex === index ? "is-active" : ""}`} onMouseEnter={() => setActiveIndex(index)} onClick={() => selectBook(book)}>
                <BookCover className="search-command-cover" src={book.cover_url} title={book.title} authors={book.authors} variant={index} />
                <span className="search-command-result-copy"><b>{book.title}</b><small>{book.authors?.slice(0, 2).join(", ") || "Author unavailable"}</small><small>{[book.language?.toUpperCase(), book.subjects?.[0]].filter(Boolean).join(" · ")}</small></span>
                <ArrowRight size={15} />
              </button>)}
              {!loading && !failed && !results.length && <p className="search-command-hint">No matching books found. Try a shorter title, a different spelling, or an ISBN.</p>}
            </>}
          </div>
          <div className="search-command-footer"><span>Search suggestions are drawn from the public catalog.</span><button type="button" disabled={!query.trim()} onClick={() => searchAll(query)}>See all results <ArrowRight size={14} /></button></div>
        </section>
      </div>}
    </>
  );
}

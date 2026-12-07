import { useMemo, useState } from "react";
import type { CSSProperties } from "react";
import { ArrowRight, BookOpen, ChevronDown, Layers3 } from "lucide-react";
import type { Book, LibraryOverviewItem } from "../types";

type Props = {
  items: LibraryOverviewItem[];
  totalBooks: number;
  loading?: boolean;
  onOpen: (book: Book) => void;
  onExplore: () => void;
};

type ShelfMode = "curated" | "reading" | "rated";

export function BookshelfHero({ items, totalBooks, loading = false, onOpen, onExplore }: Props) {
  const [mode, setMode] = useState<ShelfMode>("curated");
  const [collapsed, setCollapsed] = useState(false);
  const selected = useMemo(() => {
    const ordered = [...items].sort((a, b) => {
      const aProgress = a.progress?.percent || 0;
      const bProgress = b.progress?.percent || 0;
      const aPriority = aProgress > 0 && aProgress < 100 ? 3 : (a.personal_rating || 0) >= 4 ? 2 : 1;
      const bPriority = bProgress > 0 && bProgress < 100 ? 3 : (b.personal_rating || 0) >= 4 ? 2 : 1;
      return bPriority - aPriority || bProgress - aProgress || (b.personal_rating || 0) - (a.personal_rating || 0);
    });
    if (mode === "reading") return ordered.filter((item) => (item.progress?.percent || 0) > 0 && (item.progress?.percent || 0) < 100).slice(0, 14);
    if (mode === "rated") return ordered.filter((item) => (item.personal_rating || 0) >= 4).slice(0, 14);
    return ordered.slice(0, 14);
  }, [items, mode]);

  return (
    <section className={`bookshelf-hero ${collapsed ? "is-collapsed" : ""}`} aria-label="Your curated bookshelf">
      <div className="bookshelf-hero-header">
        <div><span className="eyebrow">YOUR READING SPACE</span><h2>A shelf that grows with you.</h2><p>{totalBooks.toLocaleString()} saved books across your personal collections</p></div>
        <div className="bookshelf-hero-actions"><label><Layers3 size={14} /><select aria-label="Bookshelf arrangement" value={mode} onChange={(event) => setMode(event.target.value as ShelfMode)}><option value="curated">Curated mix</option><option value="reading">Currently reading</option><option value="rated">Favorite reads</option></select></label><button className="bookshelf-collapse" onClick={() => setCollapsed((value) => !value)}>{collapsed ? "Expand shelf" : "Collapse shelf"}<ChevronDown size={14} /></button></div>
      </div>
      {!collapsed && <div className="bookshelf-stage">
        {loading ? <div className="bookshelf-loading"><span /><span /><span /><span /><span /></div> : selected.length ? [0, 1, 2].map((tier) => {
          const tierBooks = selected.slice(tier * 5, tier * 5 + 5);
          return <div className={`bookshelf-tier tier-${tier}`} key={tier}>
            <div className="bookshelf-cluster">
              {tierBooks.map((item, index) => {
                const book = item.book;
                const featured = (item.progress?.percent || 0) > 0 && (item.progress?.percent || 0) < 100 || (item.personal_rating || 0) >= 4.8;
                const hue = (book.id * 67 + index * 17) % 360;
                const customStyle = { "--spine-hue": hue, "--book-height": `${76 + ((book.id + index) % 4) * 10}px` } as CSSProperties;
                return featured ? <button className="bookshelf-faceout" key={`${item.collection_id}-${book.id}`} style={customStyle} onClick={() => onOpen(book)} aria-label={`Open ${book.title} by ${book.authors.join(", ")}`}>
                  {book.cover_url ? <img src={book.cover_url} alt="" loading="lazy" /> : <span>{book.title.slice(0, 1).toUpperCase()}</span>}
                  {item.progress?.percent ? <i style={{ width: `${Math.max(0, Math.min(100, item.progress.percent))}%` }} /> : null}
                </button> : <button className="bookshelf-spine" key={`${item.collection_id}-${book.id}`} style={customStyle} onClick={() => onOpen(book)} aria-label={`Open ${book.title} by ${book.authors.join(", ")}`}>
                  <span>{book.title}</span><small>{book.authors[0] || "Unknown author"}</small>{item.personal_rating ? <i aria-label={`Your rating ${item.personal_rating} out of 5`}>★</i> : null}
                </button>;
              })}
            </div>
            <div className="bookshelf-shelf-lip"><span /></div>
          </div>;
        }) : <div className="bookshelf-empty"><div className="empty-book-outline">π</div><div><b>Your shelves are waiting.</b><p>Save a few books to build a personal bookshelf. Reading progress and highly rated titles will move to the spotlight.</p><button onClick={onExplore}>Explore books <ArrowRight size={14} /></button></div></div>}
        {selected.length > 0 && <div className="bookshelf-stage-footer"><span><BookOpen size={13} /> {selected.length} curated on your shelf</span><span>{Math.max(0, totalBooks - selected.length)} more in your collections</span></div>}
      </div>}
      {collapsed && <div className="bookshelf-collapsed-note">Bookshelf view is collapsed. Your collection workspace remains below.</div>}
    </section>
  );
}

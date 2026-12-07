import { BookmarkPlus, Orbit, Star, ThumbsDown, ThumbsUp } from "lucide-react";
import type { Book } from "../types";
import { BookCover } from "./BookCover";

type Props = {
  book: Book;
  index: number;
  saved?: boolean;
  rating?: number;
  onOpen: (book: Book) => void;
  onSave: (book: Book) => void;
  onOrbit: (book: Book) => void;
  showFeedback?: boolean;
  feedbackValue?: number;
  onFeedback?: (book: Book, value: 1 | -1) => void;
};

export function BookCard({ book, index, saved, rating, onOpen, onSave, onOrbit, showFeedback, feedbackValue, onFeedback }: Props) {
  const edition = book.editions?.[0];
  const meta = [book.authors?.slice(0, 2).join(", "), edition?.publish_year, book.language?.toUpperCase()]
    .filter(Boolean).join(" · ");
  return (
    <article className="book-card">
      <button className="book-cover-button" onClick={() => onOpen(book)} aria-label={`View ${book.title}`}>
        <BookCover className="cover" src={book.cover_url} title={book.title} authors={book.authors} variant={index} />
      </button>
      <div className="book-info">
        <div className="book-tags">
          {book.language && <span>{book.language.toUpperCase()}</span>}
          {book.subjects?.[0] && <span>{book.subjects[0]}</span>}
        </div>
        <button className="book-title" onClick={() => onOpen(book)}>{book.title}</button>
        <p className="book-meta">{meta || "Bibliographic record"}</p>
        {book.community?.average_rating != null && <div className="book-social-proof" aria-label={`${book.community.average_rating.toFixed(2)} out of 5 from ${book.community.ratings_count.toLocaleString()} ratings`}><Star size={12} fill="currentColor" /><b>{book.community.average_rating.toFixed(2)}</b><span>({compactCount(book.community.ratings_count)})</span>{book.community.reviews_count > 0 && <small>{compactCount(book.community.reviews_count)} reviews</small>}</div>}
        {book.reason && <p className="book-reason">{book.reason}</p>}
        <div className="book-actions">
          <button className={saved ? "is-saved" : ""} onClick={() => onSave(book)} title={saved ? "Saved" : "Save to a collection"}>
            <BookmarkPlus size={15} /> {saved ? "Saved" : "Save"}
          </button>
          <button onClick={() => onOpen(book)} title="Open details and rate this book">
            <Star size={14} fill={rating ? "currentColor" : "none"} /> {rating ? `${rating}/5` : "Rate"}
          </button>
          <button onClick={() => onOrbit(book)} title="Explore related books"><Orbit size={14} /> Orbit</button>
          {showFeedback && <div className="recommendation-feedback" aria-label="Recommendation feedback">
            <button className={feedbackValue === 1 ? "feedback-selected" : ""} onClick={() => onFeedback?.(book, 1)} title="This recommendation is useful" aria-label="Useful recommendation" disabled={Boolean(feedbackValue)}><ThumbsUp size={14} /></button>
            <button className={feedbackValue === -1 ? "feedback-selected" : ""} onClick={() => onFeedback?.(book, -1)} title="This recommendation is not useful" aria-label="Not useful recommendation" disabled={Boolean(feedbackValue)}><ThumbsDown size={14} /></button>
          </div>}
        </div>
      </div>
    </article>
  );
}

function compactCount(value: number) {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}m`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(value);
}

import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { BookOpen, BookmarkPlus, Heart, Orbit, Star, X, BookmarkCheck, ListPlus } from "lucide-react";
import type { Book, CommunityReview, CommunitySource } from "../types";
import { api } from "../lib/api";
import { BookCover } from "./BookCover";

type Props = {
  book: Book | null;
  authenticated: boolean;
  saved: boolean;
  liked: boolean;
  inTbr: boolean;
  inWishlist: boolean;
  rating?: number;
  onClose: () => void;
  onSave: (book: Book) => void;
  onLike: (book: Book) => void;
  onTbr: (book: Book) => void;
  onWishlist: (book: Book) => void;
  onRate: (book: Book, value: number) => void;
  onOrbit: (book: Book) => void;
  onProgress: (book: Book) => void;
};

type CommunityPayload = { community_sources: CommunitySource[]; reviews: CommunityReview[]; total: number };
type FirstPartyReview = { id: number; work_id: number; display_name: string; title?: string | null; body: string; rating?: number | null; contains_spoilers: boolean; moderation_status: string; moderation_reason?: string | null; created_at: string };
type FirstPartyComment = { id: number; review_id: number; display_name: string; body: string; created_at: string };
type ReviewList = { items: FirstPartyReview[]; total: number; average_rating?: number | null; rating_count?: number };

export function BookDetailsDialog({ book, authenticated, saved, liked, inTbr, inWishlist, rating, onClose, onSave, onLike, onTbr, onWishlist, onRate, onOrbit, onProgress }: Props) {
  const [community, setCommunity] = useState<CommunityPayload | null>(null);
  const [communityLoading, setCommunityLoading] = useState(false);
  const [reviewRating, setReviewRating] = useState<number | "">("");
  const [firstPartyReviews, setFirstPartyReviews] = useState<FirstPartyReview[]>([]);
  const [firstPartyTotal, setFirstPartyTotal] = useState(0);
  const [firstPartyAverage, setFirstPartyAverage] = useState<number | null>(null);
  const [firstPartyRatingCount, setFirstPartyRatingCount] = useState(0);
  const [myReview, setMyReview] = useState<FirstPartyReview | null>(null);
  const [reviewBody, setReviewBody] = useState("");
  const [reviewTitle, setReviewTitle] = useState("");
  const [reviewStars, setReviewStars] = useState<number | "">("");
  const [reviewSpoilers, setReviewSpoilers] = useState(false);
  const [reviewNotice, setReviewNotice] = useState("");
  const [reviewBusy, setReviewBusy] = useState(false);
  const [comments, setComments] = useState<Record<number, FirstPartyComment[]>>({});
  const [commentDrafts, setCommentDrafts] = useState<Record<number, string>>({});
  useEffect(() => {
    if (!book) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    document.body.style.overflow = "hidden";
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = ""; };
  }, [book, onClose]);
  useEffect(() => {
    if (!book) {
      setFirstPartyReviews([]); setFirstPartyTotal(0); setFirstPartyAverage(null); setFirstPartyRatingCount(0);
      setMyReview(null); setComments({}); setReviewNotice("");
      return;
    }
    let active = true;
    setMyReview(null); setReviewBody(""); setReviewTitle(""); setReviewStars(""); setReviewSpoilers(false);
    setReviewNotice(""); setComments({});
    const load = async () => {
      const [publicResult, ownResult] = await Promise.all([
        api<ReviewList>(`/catalog/works/${book.id}/reviews`).catch(() => ({ items: [], total: 0 })),
        authenticated ? api<FirstPartyReview[]>("/reviews/me").catch(() => []) : Promise.resolve([]),
      ]);
      if (!active) return;
      setFirstPartyReviews(publicResult.items);
      setFirstPartyTotal(publicResult.total);
      setFirstPartyAverage(publicResult.average_rating ?? null);
      setFirstPartyRatingCount(publicResult.rating_count || 0);
      const own = ownResult.find((item) => item.work_id === book.id) || null;
      setMyReview(own);
      if (own) {
        setReviewBody(own.body); setReviewTitle(own.title || "");
        setReviewStars(own.rating ?? ""); setReviewSpoilers(own.contains_spoilers);
      }
      const commentResults = await Promise.all(publicResult.items.map(async (item) => {
        const result = await api<{ items: FirstPartyComment[] }>(`/reviews/${item.id}/comments`).catch(() => ({ items: [] }));
        return [item.id, result.items] as const;
      }));
      if (active) {
        const mapped: Record<number, FirstPartyComment[]> = {};
        for (const [reviewId, rows] of commentResults) mapped[reviewId] = rows;
        setComments(mapped);
      }
    };
    void load();
    return () => { active = false; };
  }, [book?.id, authenticated]);
  const submitFirstPartyReview = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!book || !authenticated || reviewBody.trim().length < 10) return;
    setReviewBusy(true); setReviewNotice("");
    try {
      const result = await api<FirstPartyReview & { message?: string }>("/reviews", {
        method: "POST", body: JSON.stringify({ work_id: book.id, title: reviewTitle.trim() || null,
          body: reviewBody.trim(), rating: reviewStars === "" ? null : reviewStars,
          contains_spoilers: reviewSpoilers }),
      });
      setMyReview(result); setReviewNotice("Review submitted. It will appear publicly after moderation.");
    } catch (error) {
      setReviewNotice(error instanceof Error ? error.message : "Could not submit review.");
    } finally { setReviewBusy(false); }
  };
  const submitComment = async (reviewId: number) => {
    const body = (commentDrafts[reviewId] || "").trim();
    if (!body || !authenticated) return;
    try {
      await api(`/reviews/${reviewId}/comments`, { method: "POST", body: JSON.stringify({ body }) });
      setCommentDrafts((current) => ({ ...current, [reviewId]: "" }));
      setReviewNotice("Comment submitted for moderation.");
    } catch (error) { setReviewNotice(error instanceof Error ? error.message : "Could not submit comment."); }
  };
  useEffect(() => {
    if (!book) { setCommunity(null); return; }
    let active = true;
    setCommunityLoading(true);
    const qs = reviewRating ? `?rating=${reviewRating}` : "";
    api<CommunityPayload>(`/catalog/works/${book.id}/community${qs}`)
      .then((result) => { if (active) setCommunity(result); })
      .catch(() => { if (active) setCommunity({ community_sources: book.community_sources || [], reviews: [], total: 0 }); })
      .finally(() => { if (active) setCommunityLoading(false); });
    return () => { active = false; };
  }, [book?.id, reviewRating]);
  if (!book) return null;
  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="book-dialog" role="dialog" aria-modal="true" aria-labelledby="book-dialog-title">
        <button className="dialog-close" onClick={onClose} aria-label="Close book details"><X size={19} /></button>
        <div className="dialog-cover"><BookCover className="dialog-cover-art" src={book.cover_url} title={book.title} authors={book.authors} variant={2} loading="eager" /></div>
        <div className="dialog-content">
          <span className="eyebrow">BOOK RECORD · #{book.id}</span>
          <h2 id="book-dialog-title">{book.title}</h2>
          <p className="dialog-author">{book.authors?.join(", ") || "Author details unavailable"}</p>
          {book.authors_detail?.some((author) => author.bio) ? <section className="author-biographies"><h3>About the author</h3>{book.authors_detail.filter((author) => author.bio).map((author) => <article key={author.name}><b>{author.name}</b><p>{author.bio}</p><small>{author.external_book_count ? `${author.external_book_count.toLocaleString()} books` : ""}{author.external_follower_count ? ` · ${author.external_follower_count.toLocaleString()} followers (source-reported)` : ""}</small></article>)}</section> : null}
          <div className="detail-chips">{book.language && <span>{book.language.toUpperCase()}</span>}{book.subjects?.map((subject) => <span key={subject}>{subject}</span>)}</div>
          <p className="dialog-description">{book.description || "This catalog record does not currently include a description."}</p>
          <div className="edition-list">
            <h3><BookOpen size={16} /> Editions and publication details</h3>
            {book.editions?.length ? book.editions.map((edition, index) => (
              <div className="edition-row" key={edition.id || index}>
                <div><b>{edition.publisher || "Publisher not listed"}</b><small>{[edition.publish_year, edition.format, edition.page_count ? `${edition.page_count} pages` : null].filter(Boolean).join(" · ") || "Publication details unavailable"}</small></div>
                <small>{edition.isbn13 || edition.isbn10 || "ISBN unavailable"}</small>
              </div>
            )) : <p className="muted">No edition metadata recorded.</p>}
          </div>
          {book.sources?.length ? <div className="source-list"><h3>Metadata provenance</h3>{book.sources.map((source, index) => <span key={`${source.source}-${source.source_key}-${index}`}>{source.source} · {source.source_key}</span>)}</div> : null}
          <div className="dialog-actions">
            <button className={liked ? "secondary liked-action" : "secondary"} onClick={() => onLike(book)} aria-pressed={liked}><Heart size={16} fill={liked ? "currentColor" : "none"} /> {liked ? "Liked" : "Like"}</button>
            <button className="secondary" onClick={() => onTbr(book)} aria-pressed={inTbr}><BookmarkCheck size={16} /> {inTbr ? "On TBR" : "Want to read"}</button>
            <button className="secondary" onClick={() => onWishlist(book)} aria-pressed={inWishlist}><ListPlus size={16} /> {inWishlist ? "Wishlisted" : "Wishlist"}</button>
            <button className="primary" onClick={() => onSave(book)}><BookmarkPlus size={16} /> {saved ? "Manage saved copy" : "Save to collection"}</button>
            <button className="secondary" onClick={() => onProgress(book)}><BookOpen size={16} /> Track reading</button>
            <button className="secondary" onClick={() => onOrbit(book)}><Orbit size={16} /> Explore orbit</button>
          </div>
          <section className="first-party-review-panel" aria-labelledby="first-party-review-heading">
            <div className="community-review-heading"><div><span className="eyebrow">PUSTAKOSH READERS</span><h3 id="first-party-review-heading">Reader reviews</h3><p>Reviews and comments are moderated before they become public. External-source excerpts are shown separately below.</p></div><span className="review-count-pill">{firstPartyReviews.length} published</span></div>
            {firstPartyTotal ? <div className="first-party-review-summary">{firstPartyTotal} published reviews{firstPartyAverage !== null ? ` · ${firstPartyAverage.toFixed(2)} / 5 from ${firstPartyRatingCount} ratings` : " · no reader ratings yet"}</div> : null}
            {firstPartyReviews.length ? <div className="first-party-review-list">{firstPartyReviews.map((item) => <article className="first-party-review" key={item.id}>
              <div className="external-review-top"><div><b>{item.title || "Reader review"}</b>{item.rating != null && <span className="external-review-stars">{"★".repeat(Math.max(0, Math.min(5, Math.round(item.rating))))}</span>}</div><time>{new Date(item.created_at).toLocaleDateString()}</time></div>
              {item.contains_spoilers ? <details><summary>Spoiler warning — reveal review</summary><p>{item.body}</p></details> : <p>{item.body}</p>}
              <footer><span>By {item.display_name}</span><span>{comments[item.id]?.length || 0} comments</span></footer>
              <div className="first-party-comments">{(comments[item.id] || []).map((comment) => <p key={comment.id}><b>{comment.display_name}:</b> {comment.body}</p>)}
                {authenticated ? <div className="first-party-comment-form"><input aria-label="Write a comment" value={commentDrafts[item.id] || ""} maxLength={3000} onChange={(event) => setCommentDrafts((current) => ({ ...current, [item.id]: event.target.value }))} placeholder="Add a comment…" /><button type="button" onClick={() => void submitComment(item.id)} disabled={!(commentDrafts[item.id] || "").trim()}>Comment</button></div> : null}
              </div>
            </article>)}</div> : <div className="community-no-data">No Pustakosh reader reviews have been published for this book yet.</div>}
            {authenticated ? <form className="first-party-review-form" onSubmit={submitFirstPartyReview}>
              <h4>{myReview ? "Edit your review" : "Write a review"}</h4>
              {myReview?.moderation_status === "pending" ? <small>Your latest review is awaiting moderation.</small> : null}
              {myReview?.moderation_status === "rejected" ? <small>Your previous review was not approved{myReview.moderation_reason ? `: ${myReview.moderation_reason}` : ". You can revise and resubmit it."}</small> : null}
              <label>Review title<input value={reviewTitle} onChange={(event) => setReviewTitle(event.target.value)} maxLength={240} placeholder="A short headline (optional)" /></label>
              <label>Your review<textarea value={reviewBody} onChange={(event) => setReviewBody(event.target.value)} minLength={10} maxLength={10000} rows={4} required placeholder="What did you think of this book?" /></label>
              <div className="first-party-review-options"><label>Rating<select value={reviewStars} onChange={(event) => setReviewStars(event.target.value ? Number(event.target.value) : "")}><option value="">No rating</option>{[5,4,3,2,1].map((value) => <option key={value} value={value}>{value} / 5</option>)}</select></label><label className="spoiler-option"><input type="checkbox" checked={reviewSpoilers} onChange={(event) => setReviewSpoilers(event.target.checked)} /> Contains spoilers</label></div>
              <button className="primary" disabled={reviewBusy || reviewBody.trim().length < 10}>{reviewBusy ? "Submitting…" : myReview ? "Update review" : "Submit review"}</button>
              {reviewNotice ? <small role="status">{reviewNotice}</small> : null}
            </form> : <p className="first-party-login-note">Sign in to write a review or comment.</p>}
          </section>
          <section className="community-review-panel" aria-labelledby="community-review-heading">
            <div className="community-review-heading"><div><span className="eyebrow">READER SIGNALS</span><h3 id="community-review-heading">Community ratings & reviews</h3><p>External community aggregates are shown with source attribution. They are not Pustakosh user ratings.</p></div>{community?.total ? <span className="review-count-pill">{community.total.toLocaleString()} reviews</span> : null}</div>
            {(community?.community_sources?.length || book.community) ? <div className="community-rating-sources">
              {(community?.community_sources?.length ? community.community_sources : [book.community!]).map((source) => <div className="community-rating-card" key={source.source}>
                <div className="community-rating-score"><Star size={18} fill="currentColor" /><b>{source.average_rating == null ? "—" : source.average_rating.toFixed(2)}</b><small>/ 5</small></div>
                <div className="community-rating-detail"><b>{source.ratings_count.toLocaleString()} ratings</b><small>{source.reviews_count.toLocaleString()} written reviews · {source.attribution || source.source}</small></div>
                {source.source_url && <a href={source.source_url} target="_blank" rel="noreferrer">View source ↗</a>}
                <div className="rating-distribution">{[5,4,3,2,1].map((star) => { const row = source.rating_distribution[String(star)] || { count: 0, percentage: 0 }; return <div className="rating-distribution-row" key={star}><span>{star}★</span><i><b style={{ width: `${Math.max(0, Math.min(100, row.percentage))}%` }} /></i><small>{row.count.toLocaleString()}</small></div>; })}</div>
              </div>)}
            </div> : <div className="community-no-data">No external rating aggregates have been imported for this work yet.</div>}
            <div className="review-feed-header"><h4>Published review excerpts</h4><label>Filter <select value={reviewRating} onChange={(event) => setReviewRating(event.target.value ? Number(event.target.value) : "")}><option value="">All ratings</option>{[5,4,3,2,1].map((value) => <option key={value} value={value}>{value} stars</option>)}</select></label></div>
            {communityLoading ? <div className="review-loading"><span /><span /><span /></div> : community?.reviews?.length ? <div className="external-review-list">{community.reviews.map((review) => <article className="external-review" key={review.id}><div className="external-review-top"><div>{review.rating != null && <span className="external-review-stars">{"★".repeat(Math.max(0, Math.min(5, Math.round(review.rating))))}</span>}<b>{review.title || "Reader review"}</b></div><time>{review.review_date ? new Date(review.review_date).toLocaleDateString() : "Date unavailable"}</time></div><p>{review.body}</p><footer><span>{review.attribution || review.source}</span>{review.source_url && <a href={review.source_url} target="_blank" rel="noreferrer">Original source ↗</a>}</footer></article>)}</div> : <div className="community-no-data">{community?.total ? "No review excerpts match this filter." : "No review text is currently cleared for display. Community rating summaries can still be shown above."}</div>}
          </section>
          <div className="rate-row"><span>Your Pustakosh rating</span><div>{[1, 2, 3, 4, 5].map((n) => <button key={n} onClick={() => onRate(book, n)} aria-label={`Rate ${n} out of 5`} className={rating && n <= rating ? "rated" : ""}><Star size={19} fill={rating && n <= rating ? "currentColor" : "none"} /></button>)}</div></div>
        </div>
      </section>
    </div>
  );
}

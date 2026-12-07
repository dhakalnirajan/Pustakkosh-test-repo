import { useCallback, useEffect, useState } from "react";
import { Check, EyeOff, RefreshCw, X } from "lucide-react";
import { api } from "../lib/api";

type QueueReview = { id: number; work_id: number; user_id: number; display_name: string; title?: string | null; body: string; rating?: number | null; moderation_status: string; created_at: string };
type QueueComment = { id: number; review_id: number; user_id: number; display_name: string; body: string; moderation_status: string; created_at: string };
type Queue<T> = { items: T[]; total: number };

export function ReviewModerationQueue({ enabled }: { enabled: boolean }) {
  const [reviews, setReviews] = useState<QueueReview[]>([]);
  const [comments, setComments] = useState<QueueComment[]>([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    if (!enabled) return;
    setLoading(true);
    try {
      const [reviewQueue, commentQueue] = await Promise.all([
        api<Queue<QueueReview>>("/admin/reviews?moderation_status=pending"),
        api<Queue<QueueComment>>("/admin/review-comments?moderation_status=pending"),
      ]);
      setReviews(reviewQueue.items);
      setComments(commentQueue.items);
      setNotice("");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not load moderation queue.");
    } finally { setLoading(false); }
  }, [enabled]);

  useEffect(() => { void load(); }, [load]);

  const moderate = async (kind: "reviews" | "review-comments", id: number, status: "approved" | "rejected" | "hidden") => {
    try {
      await api(`/admin/${kind}/${id}/moderation`, {
        method: "PATCH", body: JSON.stringify({ moderation_status: status }),
      });
      await load();
    } catch (error) { setNotice(error instanceof Error ? error.message : "Moderation action failed."); }
  };

  if (!enabled) return null;
  return <section className="review-moderation-panel">
    <div className="review-moderation-heading"><div><span className="eyebrow">COMMUNITY SAFETY</span><h3>Review moderation</h3><p>New or edited reader content remains private until approved by a tenant administrator.</p></div><button className="secondary" onClick={() => void load()} disabled={loading}><RefreshCw size={14} /> Refresh</button></div>
    {notice ? <p role="status" className="review-moderation-notice">{notice}</p> : null}
    {loading ? <p className="muted">Loading moderation queue…</p> : null}
    <h4>Pending reviews ({reviews.length})</h4>
    {reviews.map((item) => <article className="review-moderation-item" key={`review-${item.id}`}><div><b>{item.title || "Untitled review"}</b><small>Work #{item.work_id} · {item.display_name} · {new Date(item.created_at).toLocaleString()}</small></div><p>{item.body}</p><div className="review-moderation-actions"><button onClick={() => void moderate("reviews", item.id, "approved")}><Check size={13} /> Approve</button><button onClick={() => void moderate("reviews", item.id, "rejected")}><X size={13} /> Reject</button><button onClick={() => void moderate("reviews", item.id, "hidden")}><EyeOff size={13} /> Hide</button></div></article>)}
    <h4>Pending comments ({comments.length})</h4>
    {comments.map((item) => <article className="review-moderation-item" key={`comment-${item.id}`}><div><b>Comment on review #{item.review_id}</b><small>{item.display_name} · {new Date(item.created_at).toLocaleString()}</small></div><p>{item.body}</p><div className="review-moderation-actions"><button onClick={() => void moderate("review-comments", item.id, "approved")}><Check size={13} /> Approve</button><button onClick={() => void moderate("review-comments", item.id, "rejected")}><X size={13} /> Reject</button><button onClick={() => void moderate("review-comments", item.id, "hidden")}><EyeOff size={13} /> Hide</button></div></article>)}
    {!loading && !reviews.length && !comments.length ? <p className="muted">No pending reader content.</p> : null}
  </section>;
}

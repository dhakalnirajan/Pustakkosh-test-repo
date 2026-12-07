import { useEffect, useState } from "react";

type Props = {
  src?: string | null;
  title: string;
  authors?: string[];
  className?: string;
  variant?: number;
  loading?: "eager" | "lazy";
};

/** A fixed 2:3 cover surface with deterministic fallback for missing/broken artwork. */
export function BookCover({ src, title, authors = [], className = "", variant = 0, loading = "lazy" }: Props) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [src]);
  return (
    <div className={`pustakosh-book-cover ${className}`}>
      {src && !failed ? (
        <img src={src} alt={`Cover of ${title}`} loading={loading} decoding="async"
          referrerPolicy="no-referrer" onError={() => setFailed(true)} />
      ) : (
        <div className={`placeholder p${Math.abs(variant) % 5}`}>
          <span>{title.trim().slice(0, 1).toLocaleUpperCase() || "π"}</span>
          <b>{title}</b>
          <small>{authors.slice(0, 1).join("") || "PUSTAKOSH"}</small>
        </div>
      )}
    </div>
  );
}

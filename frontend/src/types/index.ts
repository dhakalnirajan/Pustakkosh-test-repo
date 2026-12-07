export type Edition = {
  id?: number;
  isbn10?: string | null;
  isbn13?: string | null;
  publisher?: string | null;
  publish_year?: number | null;
  page_count?: number | null;
  format?: string | null;
};

export type AuthorDetail = { name: string; bio?: string | null; external_book_count?: number | null; external_follower_count?: number | null };

export type CommunitySource = {
  source: string;
  average_rating?: number | null;
  ratings_count: number;
  reviews_count: number;
  rating_distribution: Record<string, { count: number; percentage: number }>;
  source_url?: string | null;
  attribution?: string | null;
  data_license?: string | null;
};

export type CommunityReview = {
  id: number;
  rating?: number | null;
  title?: string | null;
  body: string;
  review_date?: string | null;
  source: string;
  source_url?: string | null;
  attribution?: string | null;
};

export type Book = {
  id: number;
  title: string;
  description?: string | null;
  cover_url?: string | null;
  language?: string | null;
  subjects: string[];
  authors: string[];
  authors_detail?: AuthorDetail[];
  editions: Edition[];
  sources?: Array<{ source: string; source_key: string; imported_at: string }>;
  community_sources?: CommunitySource[];
  community?: CommunitySource | null;
  created_at?: string | null;
  score?: number;
  reason?: string;
  tier?: string;
  recommendation_request_id?: string;
  feedback_prompt?: boolean;
  feedback_prompt_rate?: number;
};

export type Collection = {
  id: number;
  name: string;
  is_public: boolean;
  items_count: number;
  owner_name?: string;
  created_at?: string;
  is_owner?: boolean;
};

export type UserProfile = {
  id: number;
  email: string;
  display_name: string;
  tenant_id: number;
  role: string;
  effective_role?: string;
  created_at?: string;
};

export type ProfileSummary = {
  ratings: number;
  collections: number;
  reading_items: number;
  completed: number;
  saved_books: number;
};

export type ReadingProgress = {
  work: Book;
  percent: number;
  locator?: string | null;
  updated_at: string;
};

export type Activity = {
  id: number;
  work?: { id: number; title: string } | null;
  event_type: string;
  dwell_seconds: number;
  created_at: string;
};

export type GraphResponse = {
  center: { id: number; title: string };
  neighbors: Array<{
    id: number;
    title: string;
    authors: string[];
    cover_url?: string | null;
    similarity: number;
    relation: string;
    shared_subjects: string[];
  }>;
  method: string;
};

export type ReaderInterests = {
  subjects: Array<{ label: string; score: number }>;
  authors: Array<{ label: string; score: number }>;
  recent_books: Array<{ id: number; title: string }>;
  interaction_count: number;
  preferences: {
    favorite_subjects?: string[]; favorite_authors?: string[]; preferred_languages?: string[];
    avoid_subjects?: string[]; prefers_translated_works?: boolean | null; avoid_series?: boolean | null;
    reading_pace?: string | null; custom?: Record<string, string | number | boolean>;
  };
};

export type LibraryOverviewItem = {
  collection_id: number;
  collection_name: string;
  position: number;
  book: Book;
  progress?: { percent: number; locator?: string | null; updated_at?: string | null } | null;
  personal_rating?: number | null;
};

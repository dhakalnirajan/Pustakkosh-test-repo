import { useCallback, useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  Activity as ActivityIcon, ArrowLeft, ArrowRight, Bookmark, BookMarked, BookOpen,
  Check, ChevronDown, CircleHelp, Compass, FileText, Globe2, Languages,
  LibraryBig, LogIn, LogOut, Menu, Orbit, Plus, RefreshCw, Search, Settings2,
  ShieldCheck, SlidersHorizontal, Sparkles, Star, Trash2, UserRound, X,
} from "lucide-react";
import { BookCard } from "./components/BookCard";
import { BookDetailsDialog } from "./components/BookDetailsDialog";
import { BookOrbitCanvas } from "./components/BookOrbitCanvas";
import { BookshelfHero } from "./components/BookshelfHero";
import { StatCard } from "./components/StatCard";
import { SearchCommandPopover } from "./components/SearchCommandPopover";
import { ReviewModerationQueue } from "./components/ReviewModerationQueue";
import { api, ApiError, clearTokens, getAccessToken, getRefreshToken, jsonBody, saveTokens } from "./lib/api";
import type { Activity, Book, Collection, GraphResponse, ProfileSummary, ReadingProgress, UserProfile, ReaderInterests, LibraryOverviewItem } from "./types";
import AdminLogsPage from "./pages/AdminLogsPage";
import "./style.css";

type Tab = "Discover" | "Search" | "Recommendations" | "Collections" | "My Reading" | "Local Reader" | "Book Orbit" | "Catalog Studio" | "Admin Logs" | "Profile";
type AuthMode = "login" | "register";

const ROUTES: Record<Tab, string> = {
  Discover: "/", Search: "/explore", Recommendations: "/recommendations",
  Collections: "/library", "My Reading": "/reading", "Local Reader": "/reader",
  "Book Orbit": "/graph", "Catalog Studio": "/catalog", "Admin Logs": "/admin/logs", Profile: "/profile",
};
const ROUTE_TABS = Object.fromEntries(Object.entries(ROUTES).map(([tab, route]) => [route, tab])) as Record<string, Tab>;

function tabFromLocation(): Tab {
  const pathname = window.location.pathname.replace(/\/$/, "") || "/";
  if (ROUTE_TABS[pathname]) return ROUTE_TABS[pathname];
  const queryTab = new URLSearchParams(window.location.search).get("tab")?.toLowerCase();
  if (queryTab === "graph" || queryTab === "book-orbit") return "Book Orbit";
  if (queryTab === "explore" || queryTab === "search") return "Search";
  return "Discover";
}

const navigation: Array<{ label: Tab; icon: typeof Compass; description: string }> = [
  { label: "Discover", icon: Compass, description: "Explore the catalog" },
  { label: "Search", icon: Search, description: "Find a specific book" },
  { label: "Recommendations", icon: Sparkles, description: "A ranked reading list" },
  { label: "Collections", icon: Bookmark, description: "Your curated shelves" },
  { label: "My Reading", icon: BookMarked, description: "Track reading progress" },
  { label: "Local Reader", icon: BookOpen, description: "Read a file on this device" },
  { label: "Book Orbit", icon: Orbit, description: "Explore metadata links" },
  { label: "Catalog Studio", icon: LibraryBig, description: "Create catalog records" },
  { label: "Admin Logs", icon: FileText, description: "Inspect backend logs" },
  { label: "Profile", icon: UserRound, description: "Account and settings" },
];

const headings: Record<Tab, { eyebrow: string; title: string; description: string }> = {
  Discover: { eyebrow: "A LIBRARY SHAPED AROUND CURIOSITY", title: "Find your next great read.", description: "Explore books, follow ideas, and build a reading life that is yours." },
  Search: { eyebrow: "THE OPEN CATALOG", title: "Search with intent.", description: "Find works by title, author, ISBN, language, or subject." },
  Recommendations: { eyebrow: "PERSONALIZED DISCOVERY", title: "A thoughtful next read.", description: "A transparent hybrid ranking based on your ratings, saved books, and catalog metadata." },
  Collections: { eyebrow: "YOUR PERSONAL SHELVES", title: "Keep the books that matter.", description: "Create private lists or share selected collections with other readers." },
  "My Reading": { eyebrow: "READING ACTIVITY", title: "Make progress visible.", description: "Track what you are reading without treating reading time as a measure of enjoyment." },
  "Local Reader": { eyebrow: "PRIVATE BY DESIGN", title: "Read files on this device.", description: "Open a PDF or text file locally. Its contents are never uploaded to Pustakosh." },
  "Book Orbit": { eyebrow: "RELATIONSHIPS IN THE CATALOG", title: "Explore the book universe.", description: "Inspect shared authors, subjects, languages, and metadata connections." },
  "Catalog Studio": { eyebrow: "CATALOG EDITOR WORKSPACE", title: "Create bibliographic records.", description: "Add work-level metadata and edition-specific identifiers to the shared catalog." },
  "Admin Logs": { eyebrow: "SYSTEM DIAGNOSTICS", title: "Backend log viewer.", description: "Tail and filter application logs from the workspace." },
  Profile: { eyebrow: "READER ACCOUNT", title: "Your reading profile.", description: "Manage your account, signals, collections, and privacy controls." },
};

function errorMessage(error: unknown) {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "An unexpected error occurred.";
}

function Pill({ children, tone = "blue" }: { children: ReactNode; tone?: "blue" | "neutral" | "green" }) {
  return <span className={`pill pill-${tone}`}>{children}</span>;
}

export default function App() {
  const [tab, setTab] = useState<Tab>(() => tabFromLocation());
  const [books, setBooks] = useState<Book[]>([]);
  const [query, setQuery] = useState(() => new URLSearchParams(window.location.search).get("q")?.slice(0, 120) || "");
  const [searchNonce, setSearchNonce] = useState(0);
  const [language, setLanguage] = useState("");
  const [subject, setSubject] = useState("");
  const [sort, setSort] = useState<"title" | "newest" | "popular">("title");
  const [searchMode, setSearchMode] = useState<"exact" | "lexical" | "semantic" | "hybrid">("lexical");
  const [filters, setFilters] = useState<{ languages: string[]; subjects: string[]; total_works: number }>({ languages: [], subjects: [], total_works: 0 });
  const [page, setPage] = useState(0);
  const [resultsTotal, setResultsTotal] = useState(0);
  const pageSize = 24;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [token, setToken] = useState(getAccessToken());
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [summary, setSummary] = useState<ProfileSummary | null>(null);
  const [interests, setInterests] = useState<ReaderInterests | null>(null);
  const [feedbackByWork, setFeedbackByWork] = useState<Record<number, 1 | -1>>({});
  const [preferenceDraft, setPreferenceDraft] = useState({ subjects: "", authors: "", languages: "", avoid: "", readingPace: "moderate" });
  const [authMode, setAuthMode] = useState<AuthMode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [collections, setCollections] = useState<Collection[]>([]);
  const [libraryOverview, setLibraryOverview] = useState<LibraryOverviewItem[]>([]);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [publicCollections, setPublicCollections] = useState<Collection[]>([]);
  const [activeCollection, setActiveCollection] = useState<Collection | null>(null);
  const [collectionBooks, setCollectionBooks] = useState<Book[]>([]);
  const [collectionName, setCollectionName] = useState("");
  const [collectionPublic, setCollectionPublic] = useState(false);
  const [editingCollection, setEditingCollection] = useState(false);
  const [showCollectionDialog, setShowCollectionDialog] = useState(false);
  const [savingBook, setSavingBook] = useState<Book | null>(null);
  const [saveTargetId, setSaveTargetId] = useState<number | "">("");
  const [selectedBook, setSelectedBook] = useState<Book | null>(null);
  const [ratings, setRatings] = useState<Record<number, number>>({});
  const [savedIds, setSavedIds] = useState<Set<number>>(new Set());
  const [likedIds, setLikedIds] = useState<Set<number>>(new Set());
  const [tbrIds, setTbrIds] = useState<Set<number>>(new Set());
  const [wishlistIds, setWishlistIds] = useState<Set<number>>(new Set());
  const [reading, setReading] = useState<ReadingProgress[]>([]);
  const [activity, setActivity] = useState<Activity[]>([]);
  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [graphCenter, setGraphCenter] = useState<Book | null>(null);
  const [graphSeeds, setGraphSeeds] = useState<Book[]>([]);
  const [graphQuery, setGraphQuery] = useState("");
  const [localFile, setLocalFile] = useState<File | null>(null);
  const [localUrl, setLocalUrl] = useState("");
  const [localText, setLocalText] = useState("");
  const [localProgress, setLocalProgress] = useState(0);
  const [localLocator, setLocalLocator] = useState("");
  const [readerWork, setReaderWork] = useState<Book | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [showDeleteAccount, setShowDeleteAccount] = useState(false);
  const [deletePassword, setDeletePassword] = useState("");
  const [catalogDraft, setCatalogDraft] = useState({
    title: "", authors: "", description: "", language: "", subjects: "", cover_url: "",
    isbn10: "", isbn13: "", publisher: "", publish_year: "", page_count: "", format: "",
  });

  useEffect(() => {
    const targetPath = ROUTES[tab];
    if (window.location.pathname.replace(/\/$/, "") !== targetPath) {
      window.history.pushState({ pustakoshTab: tab }, "", targetPath);
    }
  }, [tab]);

  useEffect(() => {
    const syncRoute = () => {
      const next = tabFromLocation();
      setTab((current) => current === next ? current : next);
      setQuery(new URLSearchParams(window.location.search).get("q")?.slice(0, 120) || "");
    };
    window.addEventListener("popstate", syncRoute);
    return () => window.removeEventListener("popstate", syncRoute);
  }, []);

  const authenticated = Boolean(token);
  const canEditCatalog = Boolean(profile && ["catalog_editor", "tenant_admin", "platform_admin"].includes(profile.effective_role || profile.role));
  const pageCount = Math.max(1, Math.ceil(resultsTotal / pageSize));
  const hero = headings[tab];

  const notify = useCallback((message: string) => {
    setNotice(message);
    setError("");
    window.setTimeout(() => setNotice((current) => current === message ? "" : current), 3800);
  }, []);

  const fail = useCallback((reason: unknown) => {
    setError(errorMessage(reason));
    setNotice("");
  }, []);

  const loadFilters = useCallback(async () => {
    try {
      const result = await api<typeof filters>("/catalog/filters");
      setFilters(result);
    } catch (reason) { fail(reason); }
  }, [fail]);

  const loadCatalog = useCallback(async (nextPage = 0) => {
    setBusy(true);
    setError("");
    try {
      const params = new URLSearchParams({ limit: String(pageSize), offset: String(nextPage * pageSize), sort, mode: searchMode });
      if (query.trim()) params.set("q", query.trim());
      if (language) params.set("language", language);
      if (subject) params.set("subject", subject);
      const result = await api<{ items: Book[]; total: number }>(`/catalog/search?${params.toString()}`);
      setBooks(result.items);
      setResultsTotal(result.total);
      setPage(nextPage);
    } catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }, [fail, language, query, searchMode, sort, subject]);

  const loadRecommendations = useCallback(async () => {
    if (!authenticated) { setTab("Profile"); setError("Sign in to receive recommendations based on your reading signals."); return; }
    setBusy(true);
    try {
      const result = await api<Book[]>("/recommendations?limit=60");
      setBooks(result);
      setFeedbackByWork({});
      setPage(0);
      setError("");
    } catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }, [authenticated, fail]);

  const loadCollections = useCallback(async () => {
    if (!authenticated) { setCollections([]); setSavedIds(new Set()); setRatings({}); return; }
    try {
      const [list, savedIds, rated] = await Promise.all([
        api<Collection[]>("/collections"),
        api<number[]>("/profiles/me/saved-ids"),
        api<Array<{ work_id: number; value: number }>>("/ratings/me"),
      ]);
      setCollections(list);
      setSavedIds(new Set(savedIds));
      setRatings(Object.fromEntries(rated.map((row) => [row.work_id, row.value])));
    } catch (reason) { fail(reason); }
  }, [authenticated, fail]);

  const loadPublicCollections = useCallback(async () => {
    try { setPublicCollections(await api<Collection[]>("/public/collections?limit=24")); }
    catch (reason) { fail(reason); }
  }, [fail]);

  const loadLibraryOverview = useCallback(async () => {
    if (!authenticated) { setLibraryOverview([]); return; }
    setLibraryLoading(true);
    try {
      const result = await api<{ items: LibraryOverviewItem[] }>("/library/overview?limit=60");
      setLibraryOverview(result.items);
    } catch (reason) { fail(reason); }
    finally { setLibraryLoading(false); }
  }, [authenticated, fail]);

  const loadGraphSeeds = useCallback(async (search = "") => {
    setBusy(true);
    try {
      const params = new URLSearchParams({ limit: "18", offset: "0", sort: "popular" });
      if (search.trim()) params.set("q", search.trim().slice(0, 120));
      const result = await api<{ items: Book[]; total: number }>(`/catalog/search?${params.toString()}`);
      setGraphSeeds(result.items);
      setError("");
    } catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }, [fail]);

  const loadProfile = useCallback(async () => {
    if (!authenticated) { setProfile(null); setSummary(null); return; }
    try {
      const [user, stats, readerInterests] = await Promise.all([
        api<UserProfile>("/auth/me"),
        api<ProfileSummary>("/profiles/me/summary"),
        api<ReaderInterests>("/profiles/me/interests"),
      ]);
      setProfile(user);
      setSummary(stats);
      setInterests(readerInterests);
      setPreferenceDraft({
        subjects: (readerInterests.preferences.favorite_subjects || []).join(", "),
        authors: (readerInterests.preferences.favorite_authors || []).join(", "),
        languages: (readerInterests.preferences.preferred_languages || []).join(", "),
        avoid: (readerInterests.preferences.avoid_subjects || []).join(", "),
        readingPace: readerInterests.preferences.reading_pace || "moderate",
      });
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 401) {
        clearTokens();
        setToken("");
        setProfile(null);
      } else fail(reason);
    }
  }, [authenticated, fail]);

  const loadReading = useCallback(async () => {
    if (!authenticated) { setReading([]); setActivity([]); return; }
    try {
      const [progress, events] = await Promise.all([
        api<ReadingProgress[]>("/reading/progress"),
        api<Activity[]>("/activities/me?limit=20"),
      ]);
      setReading(progress);
      setActivity(events);
    } catch (reason) { fail(reason); }
  }, [authenticated, fail]);

  useEffect(() => { void loadFilters(); void loadPublicCollections(); }, [loadFilters, loadPublicCollections]);
  useEffect(() => { if (tab === "Book Orbit" && !graphCenter && !graph) void loadGraphSeeds(""); }, [tab, graphCenter, graph, loadGraphSeeds]);
  useEffect(() => { if (authenticated) { void loadProfile(); void loadCollections(); void loadReading(); } else { setProfile(null); setSummary(null); setCollections([]); setReading([]); setLibraryOverview([]); } }, [authenticated, loadProfile, loadCollections, loadReading, refreshKey]);
  useEffect(() => {
    if (tab === "Discover" || tab === "Search") void loadCatalog(0);
    if (tab === "Recommendations") void loadRecommendations();
    if (tab === "My Reading") void loadReading();
    if (tab === "Collections") { void loadCollections(); if (authenticated) void loadLibraryOverview(); }
  }, [tab, language, subject, sort, authenticated, loadLibraryOverview, searchNonce]);

  useEffect(() => {
    if (!localFile) { setLocalUrl(""); setLocalText(""); return; }
    if (localFile.size > 40 * 1024 * 1024) {
      setError("The browser reader is limited to files of 40 MB or less.");
      setLocalFile(null);
      return;
    }
    const url = URL.createObjectURL(localFile);
    setLocalUrl(url);
    const isText = localFile.type === "text/plain" || localFile.name.toLowerCase().endsWith(".txt");
    if (isText) localFile.text().then(setLocalText).catch(() => setLocalText("Unable to read this text file."));
    else setLocalText("");
    return () => URL.revokeObjectURL(url);
  }, [localFile]);

  async function submitAuth(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const path = authMode === "login" ? "/auth/login" : "/auth/register";
      const payload: Record<string, string> = { email: email.trim(), password };
      if (authMode === "register") { payload.display_name = displayName.trim(); payload.tenant_slug = "public"; }
      const tokens = await api<{ access_token: string; refresh_token: string }>(path, { method: "POST", body: jsonBody(payload) });
      saveTokens(tokens.access_token, tokens.refresh_token);
      setToken(tokens.access_token);
      setPassword("");
      setAuthMode("login");
      setRefreshKey((key) => key + 1);
      notify(authMode === "login" ? "You are signed in." : "Your reader account is ready.");
    } catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }

  async function logout() {
    const refreshToken = getRefreshToken();
    try { if (refreshToken) await api("/auth/logout", { method: "POST", body: jsonBody({ refresh_token: refreshToken }) }, false); }
    catch { /* Local credentials are cleared even if the network is unavailable. */ }
    clearTokens();
    setToken("");
    setProfile(null);
    setSummary(null);
    setCollections([]);
    setSavedIds(new Set());
    setRatings({});
    setTab("Discover");
    setNotice("You have been signed out.");
  }

  async function deleteAccount(event: FormEvent) {
    event.preventDefault();
    if (!window.confirm("Permanently delete your reader account, private collections, ratings, and reading history? This cannot be undone.")) return;
    try {
      await api("/auth/me", { method: "DELETE", body: jsonBody({ password: deletePassword }) });
      clearTokens(); setToken(""); setProfile(null); setSummary(null); setCollections([]); setSavedIds(new Set()); setRatings({});
      setShowDeleteAccount(false); setDeletePassword(""); setTab("Discover");
      notify("Your reader account has been deleted.");
    } catch (reason) { fail(reason); }
  }

  function openBook(book: Book) {
    setSelectedBook(book);
    if (authenticated) {
      void api("/activities", { method: "POST", body: jsonBody({ work_id: book.id, event_type: "view", dwell_seconds: 0 }) }).catch(() => undefined);
      void api<{ is_liked: boolean; in_tbr: boolean; in_wishlist: boolean; rating: number | null }>(`/catalog/works/${book.id}/state`).then((state) => {
        setLikedIds((current) => { const next = new Set(current); state.is_liked ? next.add(book.id) : next.delete(book.id); return next; });
        setTbrIds((current) => { const next = new Set(current); state.in_tbr ? next.add(book.id) : next.delete(book.id); return next; });
        setWishlistIds((current) => { const next = new Set(current); state.in_wishlist ? next.add(book.id) : next.delete(book.id); return next; });
        if (state.rating != null) setRatings((current) => ({ ...current, [book.id]: state.rating! }));
      }).catch(() => undefined);
    }
  }

  async function toggleLike(book: Book) {
    if (!authenticated) { setTab("Profile"); setError("Sign in to like books and save that signal to your reading profile."); return; }
    const wasLiked = likedIds.has(book.id);
    setLikedIds((current) => { const next = new Set(current); wasLiked ? next.delete(book.id) : next.add(book.id); return next; });
    try {
      await api("/feedback/events", { method: "POST", body: jsonBody({ events: [{ work_id: book.id, interaction_type: wasLiked ? "unlike" : "like", surface: "detail", idempotency_key: crypto.randomUUID() }] }) });
      notify(wasLiked ? "Like removed." : "Book liked.");
    } catch (reason) {
      setLikedIds((current) => { const next = new Set(current); wasLiked ? next.add(book.id) : next.delete(book.id); return next; });
      fail(reason);
    }
  }

  function startSave(book: Book) {
    if (!authenticated) { setError("Sign in to save books to a collection."); setTab("Profile"); return; }
    setSavingBook(book);
    setSaveTargetId(collections[0]?.id ?? "");
  }

  async function confirmSave() {
    if (!savingBook) return;
    try {
      let targetId = saveTargetId;
      if (!targetId) {
        const created = await api<Collection>("/collections", { method: "POST", body: jsonBody({ name: "Want to read", is_public: false }) });
        targetId = created.id;
      }
      await api(`/collections/${targetId}/items`, { method: "POST", body: jsonBody({ work_id: savingBook.id }) });
      setSavedIds((current) => new Set(current).add(savingBook.id));
      setSavingBook(null);
      await Promise.all([loadCollections(), loadLibraryOverview()]);
      void loadProfile();
      notify("Book saved to your collection.");
    } catch (reason) { fail(reason); }
  }

  async function rateBook(book: Book, value: number) {
    if (!authenticated) { setTab("Profile"); setError("Sign in to rate books and improve your recommendations."); return; }
    try {
      await api("/ratings", { method: "POST", body: jsonBody({ work_id: book.id, value }) });
      setRatings((current) => ({ ...current, [book.id]: value }));
      void loadProfile();
      notify(`Your ${value}-star rating was saved.`);
    } catch (reason) { fail(reason); }
  }

  async function toggleReaderFlag(book: Book, flag: "tbr" | "wishlist") {
    if (!authenticated) { setTab("Profile"); setError("Sign in to save this reading preference."); return; }
    const state = flag === "tbr" ? tbrIds : wishlistIds;
    const setter = flag === "tbr" ? setTbrIds : setWishlistIds;
    const wasSet = state.has(book.id);
    setter((current) => { const next = new Set(current); wasSet ? next.delete(book.id) : next.add(book.id); return next; });
    try {
      const interaction_type = flag === "tbr" ? (wasSet ? "tbr_remove" : "tbr_add") : (wasSet ? "wishlist_remove" : "wishlist_add");
      await api("/feedback/events", { method: "POST", body: jsonBody({ events: [{ work_id: book.id, interaction_type, surface: "detail", idempotency_key: crypto.randomUUID() }] }) });
      notify(flag === "tbr" ? (wasSet ? "Removed from your TBR." : "Added to your TBR.") : (wasSet ? "Removed from wishlist." : "Added to wishlist."));
    } catch (reason) {
      setter((current) => { const next = new Set(current); wasSet ? next.add(book.id) : next.delete(book.id); return next; });
      fail(reason);
    }
  }

  async function createCollection(event: FormEvent) {
    event.preventDefault();
    try {
      const result = await api<Collection>("/collections", { method: "POST", body: jsonBody({ name: collectionName, is_public: collectionPublic }) });
      setCollections((current) => [result, ...current]);
      setCollectionName(""); setCollectionPublic(false); setShowCollectionDialog(false);
      notify("Collection created.");
      await loadCollections();
    } catch (reason) { fail(reason); }
  }

  async function openCollection(collection: Collection) {
    setActiveCollection(collection);
    setTab("Collections");
    setBusy(true);
    try {
      const path = collection.is_owner ? `/collections/${collection.id}/items` : `/public/collections/${collection.id}/items`;
      setCollectionBooks(await api<Book[]>(path));
    }
    catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }

  async function saveCollectionChanges(event: FormEvent) {
    event.preventDefault();
    if (!activeCollection) return;
    try {
      const updated = await api<Collection>(`/collections/${activeCollection.id}`, {
        method: "PATCH", body: jsonBody({ name: collectionName, is_public: collectionPublic }),
      });
      setActiveCollection(updated);
      setEditingCollection(false);
      await loadCollections();
      notify("Collection settings updated.");
    } catch (reason) { fail(reason); }
  }

  async function deleteCollection(collection: Collection) {
    if (!window.confirm(`Delete the collection “${collection.name}”? The catalog records will not be deleted.`)) return;
    try {
      await api(`/collections/${collection.id}`, { method: "DELETE" });
      setActiveCollection(null); setCollectionBooks([]);
      await loadCollections();
      notify("Collection deleted.");
    } catch (reason) { fail(reason); }
  }

  async function removeFromCollection(book: Book) {
    if (!activeCollection) return;
    try {
      await api(`/collections/${activeCollection.id}/items/${book.id}`, { method: "DELETE" });
      setCollectionBooks((items) => items.filter((item) => item.id !== book.id));
      // A book can belong to more than one personal collection; recompute saved IDs.
      await loadCollections();
    } catch (reason) { fail(reason); }
  }

  async function loadOrbit(book: Book) {
    setGraphCenter(book);
    setGraph(null);
    setSelectedBook(null);
    setTab("Book Orbit");
    setBusy(true);
    try { setGraph(await api<GraphResponse>(`/graph/works/${book.id}?limit=18`)); }
    catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }

  async function openProgress(book: Book) {
    setReaderWork(book);
    setLocalProgress(reading.find((row) => row.work.id === book.id)?.percent ?? 0);
    setLocalLocator(reading.find((row) => row.work.id === book.id)?.locator ?? "");
    setSelectedBook(null);
    setTab("My Reading");
  }

  async function updateProgress(event: FormEvent) {
    event.preventDefault();
    if (!readerWork) return;
    if (!authenticated) { setTab("Profile"); setError("Sign in to save reading progress. The local file reader remains available without an account."); return; }
    try {
      await api(`/reading/${readerWork.id}/progress`, { method: "POST", body: jsonBody({ percent: localProgress, locator: localLocator || null }) });
      await loadReading();
      setReaderWork(null);
      notify("Reading progress updated.");
    } catch (reason) { fail(reason); }
  }

  async function removeProgress(item: ReadingProgress) {
    try {
      await api(`/reading/${item.work.id}/progress`, { method: "DELETE" });
      await loadReading();
      notify("Reading progress removed.");
    } catch (reason) { fail(reason); }
  }

  async function submitCatalogWork(event: FormEvent) {
    event.preventDefault();
    if (!canEditCatalog) { fail(new Error("Catalog editor role required.")); return; }
    setBusy(true);
    try {
      const hasEdition = Boolean(catalogDraft.isbn10 || catalogDraft.isbn13 || catalogDraft.publisher || catalogDraft.publish_year || catalogDraft.page_count || catalogDraft.format);
      const payload = {
        title: catalogDraft.title.trim(),
        authors: catalogDraft.authors.split(/[;,]/).map((item) => item.trim()).filter(Boolean),
        description: catalogDraft.description.trim() || null,
        language: catalogDraft.language.trim() || null,
        subjects: catalogDraft.subjects.split(/[;,]/).map((item) => item.trim()).filter(Boolean),
        cover_url: catalogDraft.cover_url.trim() || null,
        editions: hasEdition ? [{
          isbn10: catalogDraft.isbn10.trim() || null,
          isbn13: catalogDraft.isbn13.trim() || null,
          publisher: catalogDraft.publisher.trim() || null,
          publish_year: catalogDraft.publish_year ? Number(catalogDraft.publish_year) : null,
          page_count: catalogDraft.page_count ? Number(catalogDraft.page_count) : null,
          format: catalogDraft.format.trim() || null,
        }] : [],
      };
      const created = await api<Book>("/catalog/works", { method: "POST", body: jsonBody(payload) });
      setCatalogDraft({ title: "", authors: "", description: "", language: "", subjects: "", cover_url: "", isbn10: "", isbn13: "", publisher: "", publish_year: "", page_count: "", format: "" });
      await Promise.all([loadFilters(), loadCatalog(0)]);
      notify(`Added “${created.title}” to the catalog.`);
      setSelectedBook(created);
    } catch (reason) { fail(reason); }
    finally { setBusy(false); }
  }

  function navigate(next: Tab) {
    setTab(next);
    setMobileMenuOpen(false);
    setSelectedBook(null);
    if (next !== "Collections") setActiveCollection(null);
  }

  function searchFromCommand(value: string) {
    const searchUrl = new URL(window.location.href);
    searchUrl.pathname = ROUTES.Search;
    searchUrl.search = "";
    searchUrl.searchParams.set("q", value.slice(0, 120));
    window.history.pushState({ pustakoshTab: "Search" }, "", `${searchUrl.pathname}${searchUrl.search}`);
    setQuery(value);
    setLanguage("");
    setSubject("");
    setSort("popular");
    setPage(0);
    setTab("Search");
    setSearchNonce((count) => count + 1);
  }

  async function submitRecommendationFeedback(book: Book, value: 1 | -1) {
    if (!book.recommendation_request_id || feedbackByWork[book.id]) return;
    try {
      await api("/recommendations/feedback", { method: "POST", body: jsonBody({
        work_id: book.id, request_id: book.recommendation_request_id, value,
        reason: value > 0 ? "useful" : "not_relevant",
      }) });
      setFeedbackByWork((current) => ({ ...current, [book.id]: value }));
      notify(value > 0 ? "Recommendation feedback recorded." : "Feedback recorded; future recommendations will adapt.");
    } catch (reason) { fail(reason); }
  }

  async function saveReaderPreferences(event: FormEvent) {
    event.preventDefault();
    const split = (value: string) => value.split(",").map((item) => item.trim()).filter(Boolean).slice(0, 40);
    try {
      await api("/profiles/me/preferences", { method: "PUT", body: jsonBody({
        favorite_subjects: split(preferenceDraft.subjects), favorite_authors: split(preferenceDraft.authors),
        preferred_languages: split(preferenceDraft.languages), avoid_subjects: split(preferenceDraft.avoid),
        reading_pace: preferenceDraft.readingPace, custom: {},
      }) });
      await loadProfile();
      notify("Your reading preferences have been updated.");
    } catch (reason) { fail(reason); }
  }

  function renderBookGrid(items: Book[], emptyTitle: string, emptyDescription: string) {
    if (busy) return <div className="loading-grid"><div /><div /><div /><div /></div>;
    if (!items.length) return <div className="empty-state"><div className="empty-icon"><LibraryBig size={26} /></div><h3>{emptyTitle}</h3><p>{emptyDescription}</p></div>;
    return <div className="book-grid">{items.map((book, index) => (
      <BookCard key={book.id} book={book} index={index} saved={savedIds.has(book.id)} rating={ratings[book.id]}
        onOpen={openBook} onSave={startSave} onOrbit={loadOrbit}
        showFeedback={tab === "Recommendations" && Boolean(book.feedback_prompt)}
        feedbackValue={feedbackByWork[book.id]} onFeedback={submitRecommendationFeedback} />
    ))}</div>;
  }

  const authPanel = (
    <section className="account-layout">
      <div className="account-intro">
        <div className="account-mark">π</div>
        <Pill tone="blue">Reader account</Pill>
        <h2>Make your library<br />more personal.</h2>
        <p>Save books, keep collections, record reading progress, and receive recommendations based on signals you control.</p>
        <div className="privacy-points"><span><ShieldCheck size={16} /> Passwords are Argon2-hashed</span><span><Globe2 size={16} /> Shared open catalog</span><span><FileText size={16} /> Reading files stay local</span></div>
      </div>
      <div className="account-form-panel">
        {authenticated && profile ? (
          <>
            <div className="form-heading"><span className="eyebrow">ACCOUNT SETTINGS</span><h2>Welcome, {profile.display_name}.</h2><p>{profile.email}</p></div>
            <div className="profile-role-row"><span>Account role</span><Pill>{profile.role.replaceAll("_", " ")}</Pill></div>
            <div className="profile-stats">
              <StatCard label="Saved books" value={summary?.saved_books ?? 0} detail="Across your shelves" glyph="▣" />
              <StatCard label="Ratings" value={summary?.ratings ?? 0} detail="Signals you provided" glyph="★" />
              <StatCard label="Reading" value={summary?.reading_items ?? 0} detail={`${summary?.completed ?? 0} completed`} glyph="◷" />
              <StatCard label="Collections" value={summary?.collections ?? 0} detail="Your curated shelves" glyph="∞" />
            </div>
            <div className="personalization-panel">
              <div className="personalization-heading"><span className="eyebrow">PERSONALIZATION VECTOR</span><h3>Your reading interests</h3><p>{interests?.interaction_count ?? 0} recorded interactions shape these affinities. Preferences remain editable and are stored separately from behavioral features.</p></div>
              {interests?.subjects?.length ? <div className="interest-bars">{interests.subjects.slice(0, 8).map((item) => {
                const max = Math.max(...interests.subjects.map((x) => Number(x.score) || 0), 0.001);
                return <div className="interest-bar" key={item.label}><div><span>{item.label}</span><small>{Math.round((item.score / max) * 100)}%</small></div><span className="interest-track"><i style={{ width: `${Math.max(4, Math.min(100, (item.score / max) * 100))}%` }} /></span></div>;
              })}</div> : <p className="muted">Your interest map will form as you browse, save, rate, and read books.</p>}
              <form className="preference-form" onSubmit={saveReaderPreferences}>
                <div className="preference-form-head"><h4>Explicit preferences</h4><span>Used for cold-start personalization</span></div>
                <label>Favorite subjects<input value={preferenceDraft.subjects} onChange={(e) => setPreferenceDraft((v) => ({ ...v, subjects: e.target.value }))} placeholder="science, Nepali literature, history" /></label>
                <label>Favorite authors<input value={preferenceDraft.authors} onChange={(e) => setPreferenceDraft((v) => ({ ...v, authors: e.target.value }))} placeholder="Author names, separated by commas" /></label>
                <label>Preferred languages<input value={preferenceDraft.languages} onChange={(e) => setPreferenceDraft((v) => ({ ...v, languages: e.target.value }))} placeholder="ne, hi, en" /></label>
                <label>Avoid subjects<input value={preferenceDraft.avoid} onChange={(e) => setPreferenceDraft((v) => ({ ...v, avoid: e.target.value }))} placeholder="Subjects you want to see less" /></label>
                <label>Reading pace<select value={preferenceDraft.readingPace} onChange={(e) => setPreferenceDraft((v) => ({ ...v, readingPace: e.target.value }))}><option value="slow">Slow and reflective</option><option value="moderate">Moderate</option><option value="fast">Fast-paced</option></select></label>
                <button className="primary" type="submit"><Settings2 size={15} /> Save preferences</button>
              </form>
            </div>
            <div className="account-actions"><button className="secondary" onClick={() => { void loadProfile(); void loadCollections(); }}><RefreshCw size={16} /> Refresh account</button><button className="danger-button" onClick={() => void logout()}><LogOut size={16} /> Sign out</button></div>
            <button className="delete-account-link" onClick={() => setShowDeleteAccount(true)}>Delete reader account and personal data</button>
            <div className="account-footnote">Your user identity and tenant membership are derived from the signed token. Client-provided user IDs are not used for authorization.</div>
          </>
        ) : (
          <>
            <div className="form-heading"><span className="eyebrow">{authMode === "login" ? "WELCOME BACK" : "JOIN PUSTAKOSH"}</span><h2>{authMode === "login" ? "Sign in to your library." : "Create your reader account."}</h2><p>{authMode === "login" ? "Continue building your personal reading universe." : "Accounts begin in the public reader tenant."}</p></div>
            <form className="auth-form" onSubmit={submitAuth}>
              {authMode === "register" && <label>Display name<input autoComplete="name" value={displayName} onChange={(event) => setDisplayName(event.target.value)} minLength={1} maxLength={100} required placeholder="How should we address you?" /></label>}
              <label>Email address<input autoComplete="email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} required placeholder="reader@example.com" /></label>
              <label>Password<input autoComplete={authMode === "login" ? "current-password" : "new-password"} type="password" value={password} onChange={(event) => setPassword(event.target.value)} required minLength={authMode === "register" ? 12 : 1} maxLength={128} placeholder="Enter your password" />{authMode === "register" && <small>Use at least 12 characters. Avoid reusing passwords.</small>}</label>
              <button className="primary wide" disabled={busy}>{busy ? "Please wait…" : authMode === "login" ? <><LogIn size={16} /> Sign in</> : <><Plus size={16} /> Create account</>}</button>
            </form>
            <p className="auth-switch">{authMode === "login" ? "New to Pustakosh?" : "Already have an account?"} <button className="link-button" onClick={() => { setAuthMode(authMode === "login" ? "register" : "login"); setError(""); }}>{authMode === "login" ? "Create an account" : "Sign in instead"}</button></p>
            <div className="account-footnote">Private tenant onboarding is invitation-only. OpenAI/third-party sign-in is not configured in this build.</div>
          </>
        )}
      </div>
    </section>
  );

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileMenuOpen ? "sidebar-open" : ""}`}>
        <button className="brand" onClick={() => navigate("Discover")} aria-label="Pustakosh home"><span className="brand-mark">π</span><span>Pustakosh<small>BOOK DISCOVERY SYSTEM</small></span></button>
        <div className="nav-caption">YOUR LIBRARY</div>
        <nav className="main-nav">
          {navigation.filter(({ label }) => label !== "Catalog Studio" || canEditCatalog).map(({ label, icon: Icon, description }) => (
            <button key={label} className={`nav-item ${tab === label ? "active" : ""}`} onClick={() => navigate(label)} title={description}>
              <Icon size={18} strokeWidth={1.8} /><span>{label}</span>{label === "Recommendations" && <span className="nav-dot" />}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-note"><span className="pi-note">π</span><b>Read beyond the familiar.</b><p>A catalog for local voices and global ideas.</p></div>
          <div className="sidebar-user">
            <div className="avatar">{authenticated ? (profile?.display_name?.slice(0, 1) || "R").toUpperCase() : "P"}</div>
            <div className="sidebar-user-text"><b>{profile?.display_name || (authenticated ? "Reader" : "Guest reader")}</b><small>{authenticated ? "Reader account" : "Explore without signing in"}</small></div>
            {authenticated ? <button className="sidebar-icon-button" onClick={() => void logout()} title="Sign out"><LogOut size={16} /></button> : <button className="sidebar-icon-button" onClick={() => navigate("Profile")} title="Sign in"><LogIn size={16} /></button>}
          </div>
        </div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <button className="mobile-menu" onClick={() => setMobileMenuOpen((open) => !open)} aria-label="Toggle navigation"><Menu size={20} /></button>
          <div className="breadcrumbs"><span>PUSTAKOSH</span><span className="crumb-slash">/</span><b>{tab}</b></div>
          <div className="topbar-actions">
            <SearchCommandPopover onOpenBook={openBook} onSearchAll={searchFromCommand} />
            <span className="catalog-indicator"><span /> {filters.total_works.toLocaleString()} works indexed</span>
            <button className="topbar-profile" onClick={() => navigate("Profile")}><span className="avatar small">{authenticated ? (profile?.display_name?.slice(0, 1) || "R").toUpperCase() : "P"}</span><span>{profile?.display_name || "Account"}</span><ChevronDown size={14} /></button>
          </div>
        </header>

        <div className="page-wrap">
          <section className="page-heading"><div><span className="eyebrow">{hero.eyebrow}</span><h1>{hero.title}</h1><p>{hero.description}</p></div><div className="heading-orbit" aria-hidden="true"><span>π</span><i /><b /></div></section>
          {error && <div className="alert alert-error" role="alert"><CircleHelp size={17} /><span>{error}</span><button onClick={() => setError("")} aria-label="Dismiss error"><X size={16} /></button></div>}
          {notice && <div className="alert alert-success" role="status"><Check size={17} /><span>{notice}</span><button onClick={() => setNotice("")} aria-label="Dismiss message"><X size={16} /></button></div>}

          {(tab === "Discover" || tab === "Search") && (
            <>
              {tab === "Discover" && <section className="discovery-hero"><div className="discovery-hero-copy"><Pill tone="neutral">Metadata-first · Multilingual</Pill><h2>Stories, knowledge,<br /><em>and new perspectives.</em></h2><p>From Nepali and Hindi literature to science, philosophy, and the wider world of books.</p><button className="hero-cta" onClick={() => navigate("Search")}>Explore the catalog <ArrowRight size={16} /></button><div className="hero-proof"><span><b>01</b> Open metadata catalog</span><span><b>02</b> Reader-led discovery</span></div></div><div className="hero-artwork" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="hero-book book-amber"><span>०१</span><b>कथा</b><small>NEPALI LITERATURE</small></div><div className="hero-book book-blue"><span>02</span><b>Ideas<br />in Motion</b><small>SCIENCE & THOUGHT</small></div><div className="hero-book book-green"><span>03</span><b>नई<br />दुनिया</b><small>HINDI STORIES</small></div><div className="hero-pi">π</div></div></section>}
              <section className="search-toolbar">
                <div className="search-field"><Search size={19} /><input value={query} onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") void loadCatalog(0); }} placeholder="Search title, author, ISBN, or subject…" aria-label="Search books" /><button onClick={() => void loadCatalog(0)}>Search</button></div>
                <div className="filter-row"><div className="filter-label"><SlidersHorizontal size={15} /> Refine results</div><label><span>Language</span><select value={language} onChange={(event) => { setLanguage(event.target.value); setPage(0); }}><option value="">All languages</option>{filters.languages.map((item) => <option value={item} key={item}>{item.toUpperCase()}</option>)}</select></label><label><span>Subject</span><select value={subject} onChange={(event) => { setSubject(event.target.value); setPage(0); }}><option value="">All subjects</option>{filters.subjects.map((item) => <option value={item} key={item}>{item}</option>)}</select></label><label><span>Search mode</span><select value={searchMode} onChange={(event) => { setSearchMode(event.target.value as typeof searchMode); setPage(0); }}><option value="hybrid">Hybrid</option><option value="lexical">Lexical</option><option value="semantic">Semantic</option><option value="exact">Exact</option></select></label><label><span>Sort by</span><select value={sort} onChange={(event) => setSort(event.target.value as typeof sort)}><option value="title">Title A–Z</option><option value="newest">Recently added</option><option value="popular">Reader ratings</option></select></label><button className="filter-reset" onClick={() => { setQuery(""); setLanguage(""); setSubject(""); setSort("title"); setSearchMode("lexical"); }}>Reset</button></div>
              </section>
              <section className="section-title-row"><div><span className="eyebrow">{tab === "Discover" ? "CURATED DISCOVERY" : "CATALOG RESULTS"}</span><h2>{tab === "Discover" ? "A world of reading" : "Search results"}</h2><p>{query || language || subject ? `Showing matching records${language ? ` · ${language.toUpperCase()}` : ""}${subject ? ` · ${subject}` : ""}` : "Browse the shared catalog and explore beyond familiar genres."}</p></div><button className="icon-action" onClick={() => void loadCatalog(page)} title="Refresh results"><RefreshCw size={16} /></button></section>
              {renderBookGrid(books, "The catalog is waiting for its first records.", "No matching metadata is available yet. Add an approved catalog source or adjust your search and filters.")}
              {resultsTotal > pageSize && <div className="pagination"><span>Page {page + 1} of {pageCount}</span><div><button disabled={page <= 0 || busy} onClick={() => void loadCatalog(page - 1)}><ArrowLeft size={15} /> Previous</button><button disabled={(page + 1) * pageSize >= resultsTotal || busy} onClick={() => void loadCatalog(page + 1)}>Next <ArrowRight size={15} /></button></div></div>}
            </>
          )}

          {tab === "Recommendations" && <>
            {!authenticated ? <div className="empty-state"><Sparkles size={28} /><h3>Your recommendation profile starts with you.</h3><p>Sign in and rate or save books to create reader signals.</p><button className="primary" onClick={() => navigate("Profile")}>Sign in</button></div> : <>
              <section className="recommendation-explainer"><div className="rec-icon"><Sparkles size={20} /></div><div><b>Personalized recommendation cascade</b><p>Tenant-scoped profile and metadata signals generate candidates first. When a matching tenant model release is active, the private inference service adds learned ranking and recent-history sequence signals; otherwise a transparent popularity/content fallback remains available. Scores are ranking signals, not probabilities.</p></div><Pill tone="green">Tenant-scoped</Pill></section>
              {renderBookGrid(books, "Not enough signals yet.", "Rate a few books or save titles to your collections. Recommendations improve as the profile gains meaningful interactions.")}
            </>}
          </>}

          {tab === "Collections" && <>
            {activeCollection ? (
              <>
                <div className="collection-detail-header"><button className="back-link" onClick={() => { setActiveCollection(null); setEditingCollection(false); void loadCollections(); }}><ArrowLeft size={16} /> All collections</button><div className="collection-detail-actions">{activeCollection.is_owner && <><button className="secondary" onClick={() => { setCollectionName(activeCollection.name); setCollectionPublic(activeCollection.is_public); setEditingCollection((value) => !value); }}><Settings2 size={15} /> Edit</button><button className="danger-button compact" onClick={() => void deleteCollection(activeCollection)}><Trash2 size={15} /> Delete</button></>}</div></div>
                <div className="collection-detail-title"><div><Pill>{activeCollection.is_public ? "Public collection" : "Private collection"}</Pill><h2>{activeCollection.name}</h2><p>{collectionBooks.length} books · Curated by {activeCollection.owner_name || "you"}</p></div><div className="collection-decoration">π</div></div>
                {editingCollection && <form className="inline-edit-form" onSubmit={saveCollectionChanges}><label>Collection name<input value={collectionName} onChange={(event) => setCollectionName(event.target.value)} required maxLength={160} /></label><label className="checkbox-label"><input type="checkbox" checked={collectionPublic} onChange={(event) => setCollectionPublic(event.target.checked)} /> Make this collection public</label><button className="primary">Save changes</button></form>}
                {busy ? <div className="empty-state">Loading collection…</div> : collectionBooks.length ? <div className="book-grid">{collectionBooks.map((book, index) => <div className="collection-book-wrap" key={book.id}><BookCard book={book} index={index} saved={savedIds.has(book.id)} onOpen={openBook} onSave={startSave} onOrbit={loadOrbit} />{activeCollection.is_owner && <button className="remove-book" onClick={() => void removeFromCollection(book)}><X size={13} /> Remove from shelf</button>}</div>)}</div> : <div className="empty-state"><Bookmark size={27} /><h3>{activeCollection.is_owner ? "This shelf is empty." : "No books have been shared on this shelf yet."}</h3><p>{activeCollection.is_owner ? "Add books from Discover or Search using the Save action." : "The owner has not added any catalog records to this public collection."}</p>{activeCollection.is_owner && <button className="primary" onClick={() => navigate("Discover")}>Find books</button>}</div>}
              </>
            ) : (
              <>
                {authenticated && <BookshelfHero items={libraryOverview} totalBooks={collections.reduce((total, item) => total + item.items_count, 0)} loading={libraryLoading} onOpen={openBook} onExplore={() => navigate("Search")} />}
                <div className="section-title-row"><div><span className="eyebrow">PERSONAL LIBRARY</span><h2>Your collections</h2><p>Save ideas for later, group books by theme, or build a public reading list.</p></div><button className="primary" onClick={() => setShowCollectionDialog(true)}><Plus size={16} /> New collection</button></div>
                {authenticated ? (collections.length ? <div className="collection-grid">{collections.map((collection, index) => <article className="collection-card" key={collection.id}><div className={`collection-art art-${index % 4}`}><span>π</span><i>{String(index + 1).padStart(2, "0")}</i></div><div className="collection-card-body"><div className="collection-meta"><Pill tone={collection.is_public ? "green" : "neutral"}>{collection.is_public ? "Public" : "Private"}</Pill><small>{collection.items_count} books</small></div><h3>{collection.name}</h3><p>{collection.items_count ? "A shelf of titles saved for later." : "A new shelf ready for its first book."}</p><button className="collection-open" onClick={() => void openCollection(collection)}>Open collection <ArrowRight size={15} /></button></div></article>)}</div> : <div className="empty-state"><Bookmark size={27} /><h3>No personal collections yet.</h3><p>Start a shelf for books you want to read, revisit, or recommend to others.</p><button className="primary" onClick={() => setShowCollectionDialog(true)}><Plus size={15} /> Create your first collection</button></div>) : <div className="empty-state small-empty"><Bookmark size={22} /><h3>Sign in to create personal collections.</h3><p>You can still explore the public reading lists below.</p><button className="secondary" onClick={() => navigate("Profile")}>Sign in</button></div>}
                <section className="community-shelves"><div className="section-title-row compact-heading"><div><span className="eyebrow">OPEN TO EVERYONE</span><h2>Community shelves</h2><p>Public collections shared by Pustakosh readers.</p></div><button className="icon-action" onClick={() => void loadPublicCollections()} title="Refresh public collections"><RefreshCw size={16} /></button></div>{publicCollections.length ? <div className="collection-grid">{publicCollections.map((collection, index) => <article className="collection-card" key={collection.id}><div className={`collection-art art-${(index + 1) % 4}`}><span>π</span><i>{String(index + 1).padStart(2, "0")}</i></div><div className="collection-card-body"><div className="collection-meta"><Pill tone="green">Public</Pill><small>{collection.items_count} books</small></div><h3>{collection.name}</h3><p>Shared by {collection.owner_name || "a reader"}.</p><button className="collection-open" onClick={() => void openCollection(collection)}>Explore shelf <ArrowRight size={15} /></button></div></article>)}</div> : <div className="empty-state small-empty"><h3>No public shelves have been shared yet.</h3><p>Public collections will appear here when readers choose to share them.</p></div>}</section>
              </>
            )}
          </>}

          {tab === "My Reading" && <>
            {!authenticated ? <div className="empty-state"><BookMarked size={28} /><h3>Sign in to track reading progress.</h3><p>Reading files remain local either way; the account stores only your progress and optional page locator.</p><button className="primary" onClick={() => navigate("Profile")}>Sign in</button></div> : <>
              <section className="reading-summary"><div><span className="eyebrow">YOUR READING ACTIVITY</span><h2>{reading.length ? `${reading.length} books in your reading record` : "A reading record, not a reading score."}</h2><p>Track progress when it helps you. Completion percentages do not measure quality, attention, or enjoyment.</p></div><div className="reading-summary-stats"><div><b>{reading.filter((item) => item.percent >= 100).length}</b><small>Completed</small></div><div><b>{reading.filter((item) => item.percent > 0 && item.percent < 100).length}</b><small>In progress</small></div></div></section>
              <div className="reading-content-grid"><section><div className="section-title-row compact-heading"><div><h2>Continue reading</h2><p>Your latest saved progress.</p></div><button className="icon-action" onClick={() => void loadReading()}><RefreshCw size={16} /></button></div>{reading.length ? <div className="reading-list">{reading.map((item) => <article className="reading-row" key={item.work.id}><div className="reading-cover">{item.work.cover_url ? <img src={item.work.cover_url} alt="" /> : <span>{item.work.title.slice(0, 1)}</span>}</div><div className="reading-row-main"><b>{item.work.title}</b><small>{item.work.authors.join(", ") || "Unknown author"}</small><div className="progress-track"><span style={{ width: `${Math.max(0, Math.min(100, item.percent))}%` }} /></div><small>{Math.round(item.percent)}% complete{item.locator ? ` · ${item.locator}` : ""}</small></div><div className="reading-row-actions"><button className="secondary compact" onClick={() => void openProgress(item.work)}>Update</button><button className="icon-action subtle-icon" onClick={() => void removeProgress(item)} title="Remove progress"><Trash2 size={15} /></button></div></article>)}</div> : <div className="empty-state small-empty"><BookOpen size={25} /><h3>Nothing in progress yet.</h3><p>Open a book record and choose Track reading.</p><button className="secondary" onClick={() => navigate("Discover")}>Browse books</button></div>}</section><section className="activity-panel"><div className="section-title-row compact-heading"><div><h2>Recent activity</h2><p>Reader actions recorded by the app.</p></div><ActivityIcon size={18} /></div>{activity.length ? <div className="activity-list">{activity.map((item) => <div className="activity-row" key={item.id}><span className="activity-dot" /><div><b>{activityLabel(item.event_type)}</b><small>{item.work?.title || "Catalog record"}</small><time>{new Date(item.created_at).toLocaleDateString()}</time></div></div>)}</div> : <p className="muted">Your activity will appear here when you interact with catalog records.</p>}</section></div>
            </>}
          </>}

          {tab === "Local Reader" && <section className="local-reader-panel"><div className="reader-intro"><div className="reader-icon"><BookOpen size={25} /></div><div><h2>Your file stays on your device.</h2><p>Choose a PDF or plain-text file. Pustakosh creates a temporary browser URL; the file is not sent to the server or included in backups.</p></div><Pill tone="green">Browser local</Pill></div><label className="dropzone"><input type="file" accept="application/pdf,.pdf,text/plain,.txt" onChange={(event) => setLocalFile(event.target.files?.[0] || null)} /><div className="upload-symbol"><Plus size={22} /></div><b>Choose a PDF or TXT file</b><span>Maximum file size: 40 MB · Files are not uploaded</span></label>{localFile && <div className="local-file-section"><div className="reader-file-meta"><div className="file-type-icon"><FileText size={18} /></div><div><b>{localFile.name}</b><small>{(localFile.size / 1024 / 1024).toFixed(2)} MB · {localFile.type || "Local document"}</small></div><button className="text-button" onClick={() => setLocalFile(null)}>Close file</button></div>{localFile.type === "application/pdf" || localFile.name.toLowerCase().endsWith(".pdf") ? <iframe className="pdf-reader" src={localUrl} title="Local PDF reader" /> : localFile.type === "text/plain" || localFile.name.toLowerCase().endsWith(".txt") ? <pre className="text-reader">{localText}</pre> : <div className="empty-state small-empty"><p>Unsupported format. This version supports PDF and TXT only.</p></div>}</div>}<div className="reader-privacy"><ShieldCheck size={17} /><span><b>No upload endpoint exists for book files.</b> Only bibliographic metadata, ratings, collection references, and optional reading locators are sent to the API.</span></div></section>}

          {tab === "Book Orbit" && <>
            {graphCenter && graph ? <>
              <div className="orbit-heading-row">
                <div>
                  <button className="back-link" onClick={() => { setGraphCenter(null); setGraph(null); }}><ArrowLeft size={15} /> Back to public graph</button>
                  <h2>{graph.center.title}</h2>
                  <p>{graph.neighbors.length} related catalog records · accessible without an account</p>
                </div>
                <Pill tone="green">Public graph</Pill>
              </div>
              <BookOrbitCanvas
                center={graphCenter}
                graph={graph}
                onRecenter={(neighbor) => void loadOrbit({ id: neighbor.id, title: neighbor.title, authors: neighbor.authors, cover_url: neighbor.cover_url, subjects: neighbor.shared_subjects, language: "", editions: [] })}
                onOpen={openBook}
              />
            </> : <section className="public-graph-discovery">
              <div className="public-graph-copy"><Pill tone="green">Public · no account required</Pill><h2>Explore the book universe.</h2><p>Choose a book to inspect relationships by shared subjects and language. The graph is read-only for guests; signing in adds your own taste overlay and saved reading signals.</p><form className="graph-search" onSubmit={(event) => { event.preventDefault(); void loadGraphSeeds(graphQuery); }}><Search size={17} /><input value={graphQuery} onChange={(event) => setGraphQuery(event.target.value)} placeholder="Search a title or author to center the graph" maxLength={120} /><button className="primary">Find a book</button></form></div>
              <div className="graph-seed-heading"><div><span className="eyebrow">START EXPLORING</span><h3>{graphQuery ? "Matching books" : "Popular graph starting points"}</h3></div><span>{graphSeeds.length} works</span></div>
              {graphSeeds.length ? <div className="graph-seed-grid">{graphSeeds.map((book, index) => <button className="graph-seed-card" key={book.id} onClick={() => void loadOrbit(book)}><div className={`graph-seed-cover seed-cover-${index % 5}`}>{book.cover_url ? <img src={book.cover_url} alt={`Cover of ${book.title}`} loading="lazy" /> : <span>{book.title.slice(0,1)}</span>}</div><b>{book.title}</b><small>{book.authors?.slice(0,2).join(", ") || "Author unavailable"}</small><span className="graph-seed-action">Open graph <ArrowRight size={13} /></span></button>)}</div> : <div className="empty-state small-empty"><Orbit size={26} /><h3>{busy ? "Loading public graph seeds…" : "No matching books in this catalog yet."}</h3><p>Try another title or author, or import more metadata into the public catalog.</p></div>}
            </section>}
          </>}

          {tab === "Catalog Studio" && (canEditCatalog ? (
            <section className="catalog-studio">
              <div className="catalog-studio-intro"><div><span className="eyebrow">EDITORIAL METADATA</span><h2>Work and edition are different records.</h2><p>Enter the intellectual work once. ISBN, publisher, year, format, and page count describe a particular edition. Only metadata is stored.</p></div><Pill tone="green">Editor access</Pill></div>
              <form className="catalog-editor-form" onSubmit={submitCatalogWork}>
                <div className="catalog-form-section"><h3>Work metadata</h3><div className="catalog-form-grid"><label className="span-two">Title *<input value={catalogDraft.title} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, title: event.target.value }))} required maxLength={500} placeholder="Book or work title" /></label><label>Authors<input value={catalogDraft.authors} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, authors: event.target.value }))} maxLength={1000} placeholder="Separate authors with commas" /></label><label>Language code<input value={catalogDraft.language} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, language: event.target.value }))} maxLength={16} placeholder="ne, hi, en…" /></label><label className="span-two">Subjects<input value={catalogDraft.subjects} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, subjects: event.target.value }))} maxLength={2000} placeholder="Literature, history, science…" /></label><label className="span-two">Description<textarea value={catalogDraft.description} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, description: event.target.value }))} maxLength={20000} rows={4} placeholder="A concise bibliographic description" /></label><label className="span-two">Cover image URL<input type="url" value={catalogDraft.cover_url} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, cover_url: event.target.value }))} placeholder="https://…" /></label></div></div>
                <div className="catalog-form-section"><h3>Edition metadata <span>Optional</span></h3><div className="catalog-form-grid"><label>ISBN-13<input inputMode="numeric" value={catalogDraft.isbn13} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, isbn13: event.target.value }))} maxLength={13} placeholder="978…" /></label><label>ISBN-10<input value={catalogDraft.isbn10} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, isbn10: event.target.value }))} maxLength={10} placeholder="10 characters" /></label><label>Publisher<input value={catalogDraft.publisher} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, publisher: event.target.value }))} maxLength={300} /></label><label>Publication year<input type="number" min="1400" max="2100" value={catalogDraft.publish_year} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, publish_year: event.target.value }))} /></label><label>Page count<input type="number" min="1" max="100000" value={catalogDraft.page_count} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, page_count: event.target.value }))} /></label><label>Format<input value={catalogDraft.format} onChange={(event) => setCatalogDraft((draft) => ({ ...draft, format: event.target.value }))} maxLength={50} placeholder="Hardcover, paperback…" /></label></div></div>
                <div className="catalog-submit-row"><p>ISBN checksum and duplicate checks are performed by the API before the record is saved.</p><button className="primary" disabled={busy}><Plus size={16} /> {busy ? "Saving metadata…" : "Create catalog record"}</button></div>
              </form>
              <ReviewModerationQueue enabled={profile?.role === "tenant_admin" || profile?.role === "platform_admin"} />
            </section>
          ) : <div className="empty-state"><ShieldCheck size={27} /><h3>Catalog editor role required.</h3><p>This area is visible only to catalog editors and administrators. Role assignment is an operator-controlled database operation.</p></div>)}

          {tab === "Admin Logs" && ((profile?.role === "tenant_admin" || profile?.role === "platform_admin") ? (
            <AdminLogsPage />
          ) : (
            <div className="empty-state"><ShieldCheck size={27} /><h3>Administrator role required.</h3><p>System logs are visible only to tenant or platform administrators.</p></div>
          ))}

          {tab === "Profile" && authPanel}

          <footer className="app-footer"><div className="footer-brand"><span className="brand-mark small-mark">π</span><b>PUSTAKOSH</b><span>Discover with intention.</span></div><div><span><Languages size={14} /> Multilingual metadata</span><span><ShieldCheck size={14} /> Metadata only</span><button onClick={() => navigate("Profile")}>Account and privacy</button></div></footer>
        </div>
      </main>

      <BookDetailsDialog book={selectedBook} authenticated={Boolean(token)} saved={selectedBook ? savedIds.has(selectedBook.id) : false} liked={selectedBook ? likedIds.has(selectedBook.id) : false} inTbr={selectedBook ? tbrIds.has(selectedBook.id) : false} inWishlist={selectedBook ? wishlistIds.has(selectedBook.id) : false} rating={selectedBook ? ratings[selectedBook.id] : undefined}
        onClose={() => setSelectedBook(null)} onSave={startSave} onLike={toggleLike} onTbr={(book) => void toggleReaderFlag(book, "tbr")} onWishlist={(book) => void toggleReaderFlag(book, "wishlist")} onRate={rateBook} onOrbit={loadOrbit} onProgress={openProgress} />

      {savingBook && <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setSavingBook(null); }}><section className="small-dialog" role="dialog" aria-modal="true" aria-labelledby="save-dialog-title"><button className="dialog-close" onClick={() => setSavingBook(null)}><X size={18} /></button><span className="eyebrow">YOUR COLLECTIONS</span><h2 id="save-dialog-title">Save this book.</h2><p>{savingBook.title}</p>{collections.length ? <label className="dialog-label">Choose a collection<select value={saveTargetId} onChange={(event) => setSaveTargetId(Number(event.target.value))}>{collections.map((collection) => <option key={collection.id} value={collection.id}>{collection.name}</option>)}</select></label> : <p className="muted">No collections exist yet. A private “Want to read” collection will be created.</p>}<div className="dialog-actions"><button className="secondary" onClick={() => setSavingBook(null)}>Cancel</button><button className="primary" onClick={() => void confirmSave()}><Bookmark size={15} /> Save book</button></div></section></div>}

      {showCollectionDialog && <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setShowCollectionDialog(false); }}><section className="small-dialog" role="dialog" aria-modal="true" aria-labelledby="collection-dialog-title"><button className="dialog-close" onClick={() => setShowCollectionDialog(false)}><X size={18} /></button><span className="eyebrow">NEW SHELF</span><h2 id="collection-dialog-title">Create a collection.</h2><form className="auth-form" onSubmit={createCollection}><label>Collection name<input autoFocus value={collectionName} onChange={(event) => setCollectionName(event.target.value)} required maxLength={160} placeholder="e.g. Books to revisit" /></label><label className="checkbox-label"><input type="checkbox" checked={collectionPublic} onChange={(event) => setCollectionPublic(event.target.checked)} /> Make this collection public</label><button className="primary wide"><Plus size={15} /> Create collection</button></form></section></div>}

      {showDeleteAccount && <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setShowDeleteAccount(false); }}><section className="small-dialog" role="dialog" aria-modal="true" aria-labelledby="delete-account-title"><button className="dialog-close" onClick={() => setShowDeleteAccount(false)}><X size={18} /></button><span className="eyebrow">ACCOUNT DELETION</span><h2 id="delete-account-title">Delete your account?</h2><p>This removes your reader account, private collections, ratings, refresh sessions, activity records, and reading progress. Shared catalog works are retained.</p><form className="auth-form" onSubmit={deleteAccount}><label>Confirm your password<input type="password" value={deletePassword} onChange={(event) => setDeletePassword(event.target.value)} required autoComplete="current-password" /></label><div className="dialog-actions"><button type="button" className="secondary" onClick={() => setShowDeleteAccount(false)}>Cancel</button><button className="danger-button">Delete account</button></div></form></section></div>}

      {readerWork && <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setReaderWork(null); }}><section className="small-dialog" role="dialog" aria-modal="true" aria-labelledby="progress-dialog-title"><button className="dialog-close" onClick={() => setReaderWork(null)}><X size={18} /></button><span className="eyebrow">READING PROGRESS</span><h2 id="progress-dialog-title">{readerWork.title}</h2><p>Record a progress estimate. It is a personal tracking signal, not a measure of reading quality.</p><form className="progress-form" onSubmit={updateProgress}><label>Completion <b>{localProgress}%</b><input type="range" min="0" max="100" step="1" value={localProgress} onChange={(event) => setLocalProgress(Number(event.target.value))} /></label><label>Optional locator<input value={localLocator} onChange={(event) => setLocalLocator(event.target.value)} placeholder="Page 42, chapter 3…" maxLength={500} /></label><div className="dialog-actions"><button type="button" className="secondary" onClick={() => setReaderWork(null)}>Cancel</button><button className="primary">Save progress</button></div></form></section></div>}

      {mobileMenuOpen && <button className="mobile-scrim" onClick={() => setMobileMenuOpen(false)} aria-label="Close navigation" />}
    </div>
  );
}

function activityLabel(event: string) {
  const labels: Record<string, string> = { view: "Viewed a book", click: "Opened a catalog record", save: "Saved a book", start_reading: "Updated reading progress", finish_reading: "Marked a book complete", rate: "Rated a book", dismiss: "Dismissed a recommendation" };
  return labels[event] || "Reader activity";
}

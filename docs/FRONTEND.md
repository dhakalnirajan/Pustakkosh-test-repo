# Pustakosh frontend

The web client is a React + TypeScript single-page application built with Vite. Direct paths are supported for `/`, `/explore`, `/recommendations`, `/library`, `/reading`, `/reader`, `/graph`, `/catalog` and `/profile`; the client maps these paths to the corresponding screen and responds to browser back/forward. In particular, `/graph` is public and does not require a login. It uses DM Sans, a Noto Sans Devanagari fallback, primary blue `#206EA6`, and π-inspired geometry for circular controls, pills, button edges and shelf motifs. Layout proportions use a small spacing/radius scale and CSS custom properties rather than one-off decorative styling. The catalog supports Nepali, Hindi, and other languages to the extent that metadata and font glyph coverage are available.

## Screens and flows

- **Discover/Search:** catalog browsing, query over title/author/ISBN/subject, language and subject filters, sort, pagination, book detail dialog, edition/provenance metadata, save, rate, and Book Orbit navigation.
- **Recommendations:** asynchronous fetch after the page state mounts; personalized result cards render prompt/skeleton/empty states without blocking catalog browsing. The API includes an explanation and feedback-sampling flag per recommendation. Useful/not-useful input is posted to the backend with the recommendation request ID.
- **Personalization profile:** editable favorite subjects/authors/languages, avoided subjects, translation/series settings, and reading pace. A subject affinity visual summarizes the user's derived interaction signals; explicit preferences and behavioural features are stored separately in the backend.
- **Collections:** create, rename, delete, choose public/private visibility, add/remove works, open personal shelves, and browse public community shelves.
- **My Reading:** update/remove progress, completion summaries, and recent activity.
- **Local Reader:** open PDF/TXT via browser-local object URLs with a 40 MB guard. File bytes are never submitted to the API or saved by Pustakosh. EPUB and synchronized annotations are not implemented.
- **Book Orbit (`/graph`):** public, read-only graph discovery for guests with searchable seed books, related catalog records, and shared-author/subject/language relationship explanations. Authenticated personalization overlays and mutations remain private and tenant-scoped. The UI currently visualizes a bounded set of related works; it is not a learned graph embedding or an arbitrary million-node graph canvas.
- **Profile/Account:** register, login, refresh statistics, sign out, and delete the account after password confirmation. The API exposes session management; a complete UI for inspecting/revoking individual sessions remains a follow-up.
- **Catalog Studio:** shown for provisioned editors/admins; create works and edition metadata through role-gated API operations. The backend, not the UI, enforces permissions and ISBN validation.

## Signal collection and feedback policy

The UI records explicit reader actions through backend activity, rating, progress and collection APIs. Recommendation feedback is an explicit binary signal; it is not silently inferred from a single click. The backend samples requests heavily during the first five feedback responses, then tapers the prompt rate as feedback accumulates both per reader and across the tenant, while preserving a low ongoing sample. The signal is stored tenant/user/work/request scoped and included in the pseudonymized training export. Feedback collection should be tested for accessibility, clear intent, duplicate suppression and opt-out before increasing frequency.

Recommendations are fetched after the client loads, not as a server-side-render blocking dependency. If recommendations fail or a reader is new, the page preserves catalog browsing and displays an empty/cold-start fallback message. The API can return its metadata/profile/popularity fallback if an internal model service is unavailable.

## Client/API boundary

`src/lib/api.ts` provides a typed fetch wrapper, JSON parsing, structured `ApiError`, bearer-token headers, and single-flight refresh rotation. `src/types/index.ts` contains shared API-facing data contracts. Book cards, details dialog and statistics cards are reusable components. Vite proxies `/api` and health paths to the backend in development; Compose routes API/health through the Nginx gateway and other requests to the static frontend container.

Tokens are currently stored in browser localStorage. This is a known security tradeoff: successful XSS can expose them. A production deployment should migrate refresh credentials to Secure, HttpOnly, SameSite cookies with CSRF defenses and a strict CSP before broad public release. See `docs/SECURITY.md`.

## Running and checks

```bash
cd frontend
npm ci
npm run dev
npm run build
npm test
```

The repository includes a pinned `package.json` dependency manifest. An npm lockfile could not be generated because the npm registry was unreachable in this environment. A full dependency-backed build/browser test still needs to run in CI or a network-enabled environment; the development environment used to prepare this package did not have the npm dependencies installed.

## Global command search

The top navigation includes `SearchCommandPopover`. It opens by click or the `/` and Ctrl/⌘+K shortcuts, debounces public catalog suggestions by 275 ms, aborts stale requests, remembers up to six recent queries locally, and supports Arrow Up/Down, Enter and Escape. The dialog includes a focus trap and returns focus to its trigger when dismissed. Suggestions use the existing tenant-scoped public catalog search endpoint; selecting a result opens the full book record, while “See all results” opens the Search page with the selected query. The search history is a small browser preference and is not sent to the backend.

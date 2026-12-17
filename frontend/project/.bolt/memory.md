# Project memory

## Product intent & audience

- **Wasl AI (وصل)** — frontend-only prototype of an AI clinical documentation & digital prescription platform for Jordan.
- Three user roles with fully separate experiences: doctor (consultations, patient records, SOAP notes, prescriptions), patient (personal prescriptions, medication instructions, medical history, appointments), pharmacist (QR prescription verification/redemption).
- Hard constraints: no backend, no database, no external AI APIs, no auth services, no real WhatsApp/SMS/delivery. All data is mock; simulated actions via React state only.

## Brand personality & voice

- Professional healthcare SaaS; premium, modern, trustworthy.
- Arabic-first UI, fully RTL; clinical copy in Arabic.

## Visual design & UX direction

- Palette: dark navy, medical teal, white, light gray.
- Arabic typography; Tailwind-based styling; Lucide icons only.
- Responsive across desktop/tablet/mobile.
- Premium dashboard patterns: stat cards, status chips/timelines, quick actions, toast notifications (auto-dismiss), simulated voice waveform/recording indicator, animated QR scan frame (`animate-scan` custom Tailwind animation).
- QR codes are purely visual, drawn programmatically; prescription codes are copyable.
- Avoid non-standard Tailwind values — stick to the standard scale.

## Decisions, constraints & rationale

- Framework: Vite + React + TypeScript; Tailwind; `@/` alias imports; lucide-react; no extra UI/icon packages.
- Auth is mock-only via React state: three demo accounts (Doctor / Patient / Pharmacist) with distinct roles, each with a unique role value; login screen has three demo buttons.
- Role-based routing: `/doctor/dashboard`, `/patient/dashboard`, `/pharmacist/dashboard`; each role has an explicit allowed-pages list; access to another role's page silently redirects to that role's own dashboard.
- Root cause fixed (not a workaround): the shell previously rendered doctor navigation for all roles and never gated pages per role; now sidebar/top bar render per-role navigation with correct name/role, and logout returns to the login screen.
- Pages: Doctor keeps all six (Dashboard, New Consultation with mock streaming transcription + SOAP generation, Clinical Review with mock drug-interaction warning, Digital Prescription, Pharmacist Portal, Patient View) — patient and pharmacist roles see only their own dashboards; no page rebuilds, existing components preserved.
- Full flow works end-to-end via React state; typecheck and production build pass.
- Known limitation: current view not restored on browser refresh (no deep-linking from URL yet).

## Open questions & assumptions

- Whether the prototype will later connect to a real backend/AI service or remain a visual demo.
- Voice features (recording, transcription, patient guidance) are simulated; real speech integration is undefined.
- URL-based deep-linking/refresh restoration for per-role routes not yet implemented.
- Accessibility beyond RTL/Arabic support (e.g., screen-reader specifics) not yet addressed.
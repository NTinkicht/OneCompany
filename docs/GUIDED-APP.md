# Guided application: operator guide

`python onecompany.py guided-app` renders the eight guided screens
(Welcome, Discovery, Brief, Team, Build, Quality, Preview, Mission Control) as one
accessible, responsive, no-JavaScript page styled from `.onecompany/ui/design-tokens.json`.
It only **reads** saved output from other OneCompany commands. It never runs them,
never approves anything, never qualifies an actor and never deploys.

The page honours the browser's forced-colors (high contrast) mode with system colours for borders, links and the focus ring, and uses no animation.

## Quick start

1. Render once to a file: `python onecompany.py guided-app --out guided.html`
2. Or serve it read-only on your own machine: `python onecompany.py guided-app --serve`
   and open `http://127.0.0.1:8765/`. `GET /` and `GET /healthz` only; every other method is refused.
3. Feed it real status by saving the output of the commands below and passing the file.
   With no input every screen honestly reads "Not started".

## Which saved output feeds which screen

| Flag | Producing command (save its stdout to a file) | Screens it can set |
|---|---|---|
| `--onboard` | `python onecompany.py onboard --json` | Welcome, Discovery |
| `--journey` | `python onecompany.py journey --json` | Discovery, Brief, Build |
| `--brief-status` | `python onecompany.py brief-status <brief>` | Brief |
| `--team` | `python onecompany.py team --declare <actors> --json` | Team |
| `--ac-coverage` | `python onecompany.py ac-coverage --json` | Quality |
| `--preview-evidence` | `python scripts/local_preview_evidence.py --revision <git-sha> --url <running-preview-url>` | Preview |
| `--mission-truth` | `python scripts/mission_truth.py --cache <cache-file> --live <live-observation-file>` | Mission Control |
| `--status` | a hand-written JSON map of screen to `ready`, `empty`, `error` or `slow` | any |

`<git-sha>` is the exact revision being previewed and `<running-preview-url>` is the localhost URL it is served on. `<cache-file>` and `<live-observation-file>` are the saved mission cache and live observation files that `mission_truth.py` requires.

With `--journey`, the Discovery screen also lists up to five bounded journey blockers and the Brief screen lists which of the five
fixed intake answers are still missing. Text is escaped, stripped of control characters and never shown if the input is malformed.

With `--journey` at a stage where Build is ready, the Build screen also shows the journey's bounded `next_action` as one "Next:" line (never shown for a blocked journey).

With `--mission-truth`, the Mission Control screen also lists one line of work-unit counts per state and up to five ids of work units that are blocked, drifted or unable to verify. Ids that are not plain identifiers are ignored, never echoed. The lines never say a mission is complete.

With `--brief-status`, the Brief screen also lists up to five bounded "Blocked" and "Still needed" lines from the summary (blockers first).

With `--team`, the Team screen also says how many assignments are proposed (always "none qualified") and lists up to five roles whose actor is BLOCKED.

With `--onboard`, the Welcome screen says which path was chosen (create, adopt or blocked) and the Discovery screen lists up to five bounded safety blockers, after any journey blockers.

With `--preview-evidence`, the Preview screen states the exact 40-character revision and that the preview is local, disposable and not deployable.

With `--ac-coverage`, the Quality screen also shows how many approved acceptance criteria are covered and lists up to five uncovered criterion ids.

## Interactive mode (opt-in, Team, Brief and admission forms)

`python onecompany.py guided-app --serve --interactive` adds two writes. The first is a form on the Team screen
that posts `POST /team`. The server then runs the existing `python onecompany.py team --declare <actors> --json`
(argument list, no shell, 30 s limit) and shows its proposal on the Team screen; the proposal is kept
only in a private temporary directory for that server session. It never approves anything, qualifies an
actor or starts work. A write is refused (nothing is run, nothing changes) unless the per-session CSRF token matches,
`Host` is the bound loopback address and port, any `Origin` is that same origin, the body is a form of at most 1024
bytes with exactly the `csrf` and `declare` fields, and `declare` is comma-separated actor ids. `--interactive` requires `--serve`
and cannot be combined with `--status`, `--team`, `--brief-status` or `--out`. Without it the server stays read-only.

The second write is a form on the Brief screen (audience, problem, outcome, first feature, optional constraints,
optional target directory and `OWNER/REPO`) that posts `POST /brief`. The server runs the existing
`python onecompany.py brief ... --save-to <new file> --json` (argument list, no shell, `--name=value` form so an answer can never be read
as an option, 60 s limit). The file is created exclusively inside the same private temporary directory, so a second save in
one session is refused with the command's own text and nothing is overwritten. The server remembers only the optional target directory and `OWNER/REPO` the draft was saved with. The Brief screen then shows the status that
the existing `brief-status` command reports for the saved file (never complete, never approved). All checks of the Team form
apply (CSRF token, loopback `Host`/`Origin`, form content type); in addition the body is at most 16384 bytes, only the known
fields may appear, once each, in strict UTF-8, and a draft whose status cannot be shown is removed again.

Once a draft is saved, the Brief screen also offers a revision form (`POST /brief/revise`) with the five answers prefilled. The server
re-runs the existing `brief --save-to <new file>` with the same target and `OWNER/REPO` as the first save (a revision cannot change
them), then `brief-status` on the new file, then `python onecompany.py brief-diff --json <previous> <revised>`. Only when all three
succeed does the revised file become the current draft, and then the Brief screen lists up to five escaped `field: before -> after`
lines (each at most 200 characters) from the command's own output, or "No answers changed." If any step refuses, the previous draft
stays current, the new file is removed and the command's first refusal line is shown. Any admission preview made before a revision is
discarded, so its confirmation is refused ("no matching preview: preview again"; the digest check also covers it). The same CSRF,
loopback `Host`/`Origin`, content type, size and form-shape refusals apply, and the form may not carry `target` or `repository`.
A revision never approves the brief. There is no revision control or route without `--interactive`.

The third write is a two-step owner-confirmed admission, shown on the Brief screen only after a draft is saved. Step 1 is a form
(work unit id, full 40-character head and base commits, planning reference, write scope one path per line) that posts
`POST /approve/preview`. The server runs the existing `python onecompany.py approve-brief ... --approve-wu <id>` without `--owner-ack`,
which is the command's read-only preview, and shows a confirmation page that names the exact work unit id and title, its write scope
and what it will not start. Nothing is written yet. Step 2 is a separate button on that page that posts `POST /approve/confirm`
with a one-time ticket; only then does the server run the same command with `--owner-ack`, so the result is byte-for-byte what the
command line writes for the same inputs (checked by a self-test). Nothing is admitted without that second click, and nothing starts
a worker, lease or merge. A request is refused, running nothing and writing nothing, when the CSRF token, `Host` or `Origin` is wrong,
the form is malformed, the ticket is unknown, already used or replaced by a newer preview, the saved brief changed since the preview
(its digest is checked again), or the command itself refuses (brief not ready, unknown planning reference, active WU stream present,
invalid scope); the command's own first refusal line is shown. Without `--interactive` there is no approval control and both paths answer 405.

After a confirmed admission, the Build screen of that server session lists up to three admitted work units as
"Admitted: <id>: <title>" followed by "Not started: no worker, lease or merge was started." The lines come only from the
command's own successful `--owner-ack` result, never from a preview or a refused request; they add text only and never change
the Build state. They are kept in memory for that server session and are gone after a restart.

The Mission Control screen of that session also shows "Admitted this session: N work unit(s)" and "Next: a worker must take a
lease; nothing has started." These two lines come first in its reason list so the five-line bound cannot cut them off; they add
text only and never change the Mission Control state.

Discovery from the browser: start the server with `--serve --interactive --target <project directory>` and the Discovery screen
offers a "Run discovery" button that posts `POST /discovery`. The server runs the existing read-only
`python onecompany.py onboard --target=<that directory> --json` (never `--apply`; argument list, no shell, 60 s limit) on the
directory given at start-up only; the form carries nothing but the `csrf` field, so a request can never choose another target.
Welcome and Discovery then show the same path and safety blockers as `--onboard` would. The report is kept only in the session's
private temporary directory and nothing is written to the project. The same CSRF, loopback `Host`/`Origin`, content type and
1024-byte size refusals apply; a report that is not proposed-only or otherwise unexpected, or an onboard refusal, is refused and
the screens keep their previous state. Without `--target` the route answers 422; without `--interactive` it answers 405.
`--target` requires `--serve --interactive` and cannot be combined with `--onboard`.

The Preview screen of that session also shows "No preview of the admitted work yet: nothing has been built." after any
preview-evidence lines (which describe a different, already-built revision); it adds text only and never changes the Preview state.

The Quality screen of that session also shows "No test evidence for the admitted work yet: nothing has been built." first in its
reason list (the `--ac-coverage` counts describe already-approved criteria, not tests of the admitted work), so the five-line bound
cannot cut it off; it adds text only and never changes the Quality state.

Other flags: `--out FILE` writes the page to a file instead of stdout, `--rtl` renders right-to-left,
`--serve` serves instead of rendering once, `--host` (a literal loopback address) and `--port`
(default 8765) configure `--serve`.

Example, with the saved files `onboard.json` and `team.json`:

`python onecompany.py guided-app --onboard onboard.json --team team.json --out guided.html`

## Honesty rules (these are tested)

- No screen ever says "complete". The only states are Ready, Not started, Error and Loading.
- Each derived input sets only the screens listed above, and only conservatively: a proposal is
  "Ready", never an approval. Approval of a brief, qualification of an actor, deployability and write
  leases are always refused if the saved output claims them.
- A malformed, oversized, duplicate-key, non-regular or unreadable input is refused. In a static render
  the command exits with status 2; when serving, every screen shows Error until the input is fixed.
- `--status` cannot be combined with any derived input.
- `--serve` binds only to a literal loopback address (`127.0.0.1` or `::1`), sends no-store and CSP
  headers, and re-reads the input files on every request.
- `--serve` cannot be combined with `--out`.
- Only `--serve --interactive` accepts a write (`POST /team`, `POST /brief`, the two-step `POST /approve/preview` and `POST /approve/confirm`, and `POST /discovery` with `--target`); see Interactive mode above.

## Related

- [Guided first-run journey](FIRST-RUN-JOURNEY.md)
- [Command reference](COMMAND-REFERENCE.md)
- [Onboarding](ONBOARDING.md)

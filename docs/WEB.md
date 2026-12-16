# Local web UI (M9)

Studio includes a browser interface for the same projects. It runs **only on your own computer**. It is not a website and not a hosted or multi-user service, and nothing is uploaded. The project owner approved this scope on 2026-12-11 ("local-only web UI").

## Starting it

- **Desktop app:** Tools → Open in browser (local web UI). This serves the open project and opens your default browser. The link stops working when you close Studio.
- **Command line:** `pcb-studio-cli --web FOLDER` (from source: `python -m pcb_studio --web FOLDER`).
  - FOLDER can be one project, or a folder that contains several projects.
  - Add `--no-browser` to print the link instead of opening a browser.
  - Add `--port N` to choose a fixed port.
  - Press Ctrl+C to stop.

The link looks like `http://127.0.0.1:PORT/#token=…`. The token sits after `#`, so the browser never sends it in a request line, a log or a Referer header. The page moves it into the tab's session storage and removes it from the address bar. Opening the bare address without the token shows a warning and no data.

## What it does

The web UI covers the same evidence workflow as the desktop app:
- **Board view:** the board photo for each side, with components and connections drawn over it. Each evidence class has its own line style, and parts from the other side appear through the registration.
- **Connections:** add a connection, change its evidence class (with evidence and linked readings), or delete it.
- **Measurements:** record readings. The same safe-measurement rules apply: resistance, continuity, diode and capacitance readings are refused on a powered board.
- **AI proposals:** accept or reject each one. An accepted proposal is recorded with source `ai` as an unverified candidate.
- **Nets and checks:** verified nets, unresolved pins, the verification queue, recent audit entries, any contradiction warning.
- **Analysis and outputs:** run the analysis, download the HTML report, export all files to `<project>/exports`, edit notes.

These stay desktop-only for now: photo import and stitching, landmarks and registration, calibration, part editing beyond adding and moving through the API, detection, OCR, the knowledgebase, AI requests, the training studio, and undo/redo. The browser view is meant for reviewing a project and doing verification work, for example on a second screen or a laptop next to the bench.

## Same rules as the desktop

Every change goes through the existing `pcb_studio.core` functions. Nothing is reimplemented, so every rule holds:
- only electrical (verified) records form nets;
- evidence is mandatory;
- changes the browser makes are recorded with source `manual`, and an AI proposal can only become a candidate;
- every change goes into the audit trail (plus a `web_action` entry) and is saved atomically.

The page asks for confirmation before you record a link as verified.

**Desktop and browser together.** Both edit the same `project.json`:
- Each browser write must carry the file's current revision (its SHA-256). If the file changed in the meantime, the write is refused with 409, nothing is saved, and the page reloads.
- The desktop app now remembers the revision it opened. Before overwriting a file changed by another program, it asks first.
- Since v0.12 the check and the write happen together under an OS-level lock shared by every Studio process (compare-and-swap), so two writers can no longer both pass the check and overwrite each other.

## Security model

| Threat | Control |
|---|---|
| Access from another machine | Binds to 127.0.0.1, ::1 or localhost only. Any other address is refused in code; there is no option to allow it |
| Other local programs or web pages calling the API | Every API call needs a 256-bit per-launch token in the `X-PCB-Token` header, compared in constant time. A web page on another site can't read the token or send that header without a CORS preflight, which the server never approves |
| DNS rebinding / cross-site requests | The `Host` header must be the loopback address and port (otherwise 421). A foreign `Origin` is refused (403) |
| Script injection from project text | The UI builds DOM nodes with `textContent` only; tests check for `innerHTML`, `eval` and similar. Strict Content-Security-Policy (`default-src 'none'`, scripts and styles from self only, no external hosts) |
| Report HTML | Served as a download with a sandboxing CSP |
| Path traversal | Project ids must be existing sub-folders of the workspace. Photos are served only from the project folder, only image types, never SVG |
| Oversized or malformed input | JSON bodies only, at most 1 MiB, objects only. Only the whitelisted actions below can run. Project files keep the 64 MiB load limit |
| Data leaving the machine | The page loads no external resources (CSP blocks them) and the server makes no outbound requests. The server writes no request log, because paths can contain project names |

What the token does **not** protect against: other programs running as your own user account. They can read your project files directly anyway.

## API v1

Every call needs the `X-PCB-Token` header. Responses are JSON unless noted. `{id}` is a project folder name, or `_` when the served folder is itself a project.

| Call | Purpose |
|---|---|
| `GET /api/v1/info` | API version, Studio version, schema, evidence classes, measurement modes, the list of actions and their arguments |
| `GET /api/v1/projects` | Projects in the workspace |
| `GET /api/v1/projects/{id}` | Project view: `rev`, parts, connections, measurements, proposals (with descriptions), diagnosis, notes, endpoints, verified nets, contradiction, unresolved pins, verification queue, per-side overlay (photo size, parts, lines), photo-hash problems, last 30 audit entries |
| `GET /api/v1/projects/{id}/image/{front,back}` | The stored photo |
| `GET /api/v1/projects/{id}/analysis` | `analysis.analyse()` output and its text summary |
| `GET /api/v1/projects/{id}/report` | The HTML engineering report (`text/html`, sandboxed) |
| `POST /api/v1/projects/{id}/action` | Body `{"rev": "<sha256>", "action": "<name>", "args": {…}}`. Returns `{"result", "project"}`. 409 if `rev` is stale |
| `POST /api/v1/projects/{id}/export` | Body `{"overwrite": false, "rev": "<sha256>"}`. Writes all export files (with export-audit.json and export-manifest.json) to `<project>/exports`, from the revision given; 409 if `rev` is stale or files exist. Returns `revision` and `audit_ok` |

The actions, each a direct call to the core function of the same name:
- `add_connection(a, b, state, evidence)`
- `set_connection_state(id, state, evidence, measurement_ids?, reviewer?, evidence_type?, reference?, exception?, path_inspected?)` — verification follows docs/VERIFICATION.md §4; `measurement_ids` must be a list of strings and `path_inspected` a boolean
- `retract_measurement(id, reason)`
- `delete_connection(id)`
- `add_measurement(a, b, mode, value, unit, conditions, power_state, instrument?)`
- `decide_proposal(id, accept, note?)`
- `add_part(ref, kind, mark, side, x, y, pins)`
- `move_part(ref, x, y)`
- `set_notes(notes)`

The API uses the project schema (v8 since v0.12). A future hosted port could reuse these endpoints over the same core. It would first need real authentication, per-user storage, upload limits and a privacy review. None of that is built, and none of it is planned without a new owner decision.

## Tests

- `tests/test_m9.py` (13 tests) covers the security controls above, the core evidence rules through the API, revision conflicts, export and overwrite, overlay mapping and single-project folders.
- The GUI tests cover starting the web UI from the desktop app, and the desktop refusing to silently overwrite changes made in the browser.
- `pcb-studio-cli --selftest` starts the server and reads a project through the API, so installed builds are checked too.
- During development, a headless Chromium session loaded the page, added a connection, ran the analysis and switched sides with no console errors.

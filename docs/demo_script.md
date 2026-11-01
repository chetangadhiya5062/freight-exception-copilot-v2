# Demo script: a 2-minute GIF

For Chetan to record by hand. The GIF is not in the repository yet; save it as `docs/demo.gif`, the
file the README links. The case and the number of actions come from the seeded demo data
(`demo_seed.py`: first case `DEMO-0001`, the golden scenario; its proposal has 4 actions, 3
`write` and 1 `regulated_write`). A test checks both against the code.

## Before recording

Record from a fresh clone, not from the dev folder. This is also your own dry run of the README:
if a step below does not work as written, the README is wrong.

1. In the dev folder run `docker compose down` (no `-v`, never `-v` in the dev folder) so the ports are free.
2. In a new folder outside the repository, for example `~/fec-demo-record`, follow the README Quickstart exactly: the `git clone ... && cd ...` line, then `docker compose up -d --build --wait --wait-timeout 900`.
3. Open http://127.0.0.1:8080 in two browser windows side by side (tab A left, tab B right), both on the queue.
4. Window about 1280 x 720, zoom 100%, a screen recorder set to about 10 frames per second so the GIF stays small.

## Script (about 2 minutes)

| Time | Do | Show |
| --- | --- | --- |
| 0:00 | Tab A: the queue. | Five `DEMO-` cases; columns case, container, state, top severity, demurrage accrued; `DEMO-0001` in state AWAITING_APPROVAL. |
| 0:10 | Click `DEMO-0001`. | The summary card: container ZXOU8849202 and state badge, what is wrong (one line per finding), "Cost running" (demurrage so far and per day), and what to approve ("Action 1 of 4" ...). Then the "Live updates" line. |
| 0:20 | Scroll to **Findings**. Click a "Show ... box" button. | The page view with the evidence box drawn on the document. Click a second one. |
| 0:40 | Scroll to **Proposal**. | Facts (readable text), assumptions and open questions in separate lists; the Money list. The routing table stays closed under "Why fields were routed to review"; open it to show the cross-document reasons. |
| 0:50 | Tab B: open `DEMO-0001`. | Both tabs on the same case. |
| 0:55 | Tab A: type a name in "Acting as". Click **Approve action 1 of 4**. | "Approved by ..." in tab A, and tab B updates by itself. |
| 1:10 | Tab A: approve the other actions in turn. For the customs action also type a licence ID in "Licence ID (customs)". | Each action shows its decision. |
| 1:30 | Tab A: click **Execute action 1 of 4**, then each approved action in turn. | "Execution: ..." per action in both tabs. |
| 1:50 | Look at both tabs. | State RESOLVED in tab A and in tab B, live, and the stream closes. |
| 2:00 | Stop recording. | |

## After recording

1. In the `~/fec-demo-record` clone only, run `docker compose down -v` (safe there: it holds the demo's own database), then delete the folder.
2. Trim to about 2 minutes, convert to a GIF (for example with `ffmpeg` or a screen-recorder export) and keep it small.
3. Save it as `docs/demo.gif` in the repository and commit it. No names or secrets are on screen: the typed name is a demo value and the licence ID is made up.
4. The README image link then works. Until then the README shows the missing-image note.

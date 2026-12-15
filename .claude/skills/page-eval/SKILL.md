---
name: page-eval
description: Run COMPASS's page eval - check every feature of one page (buttons, logic, data written, quality) in the browser on the local eval database, and write a dated report. Use when asked to "run the eval on <page>", "eval the Directory", "eval my last changes" or "check every feature".
---

# Page eval

Checks one page of COMPASS, or the features a set of changes touches, against its
written feature list, and reports Pass, Fail or Couldn't check for each line with
evidence. It finds problems; it fixes nothing (fixes need the user's yes).

## 1. Choose what to check

- A page: its feature list is `docs/evals/<page>.md` (e.g. `docs/evals/directory.md`).
  If the page has no list yet, say so and offer to write one first; don't improvise.
- "My changes" / a commit range: read `git diff` (or `git log -p <range>`), name the
  page(s) touched, and check the lines those changes affect plus their neighbours (the
  same component, the same button's other states). Say which lines you chose and why.
- A feature the changes add that the list lacks: add its line to the list first.

## 2. Safety (never skip)

- Only the local eval database `ghus_v2_eval_test`. Never the new Supabase project,
  the live database or the local copy; never a server on port 8040.
- Nothing that costs money unless the user names a budget for this run. The eval server
  has no AI keys; a page whose features need paid research is checked with research off,
  and its paid lines are "Couldn't check (paid)".
- No change to code while evaluating. Seed data only through the seed script.

## 3. Start from the same data

1. `.venv/bin/python -m scripts.seed_eval_directory --rebuild` (each page's list names
   its own seed script). It prints the records' ids.
2. Start the server with `preview_start` `{name: "compass-eval"}` (port 8043). If that
   entry is missing from `.claude/launch.json`, add it as written in the page's list
   setup (it is a local file, never committed).

## 4. Go through every line

For each line of the list, in order, in the built-in browser:

1. Do exactly what "How to try it" says. Prefer `find` / `read_page` refs and
   `get_page_text` over screenshots; take a screenshot for layout lines and as proof of
   a failure.
2. Check all that apply:
   - the screen: what it shows against "Expected", word for word where the list quotes;
   - the request: `read_network_requests` for the call it made and its status code;
   - the database, when the feature writes: read the row and its `decision` with a
     read-only query on the eval database;
   - the console: `read_console_messages` errors, split into the page's own requests
     and known others (Monitor and Deep Pull are not on the new database yet).
3. On every new screen also check `docs/evals/QUALITY_RULES.md` (Q1-Q13), and at the
   end resize to 375 px (W2), then back to desktop.
4. Record the result at once: Pass, Fail (what happened instead) or Couldn't check (why).
   A line that writes data changes later lines' starting point: follow the list's order.

## 5. Report

Write `docs/evals/runs/<YYYY-MM-DD>-<page>.md`:

- a header: date, branch and commit (`git log -1 --oneline`), database, what was checked;
- a summary line: N pass, N fail, N couldn't check;
- one table row per line: ID, result, evidence (short);
- quality findings by rule ID;
- "Couldn't check" grouped by reason (accounts, paid, no data).

Add every Fail to `docs/CHECKLIST.md`, dated, owner N, pointing at the report. Then
tell the user the summary and the failures, and ask which to fix; fix nothing unasked.

## 6. Keep the loop healthy

- When the user rejects something the eval passed, add the reason as a quality rule or
  sharpen the feature line, so the next run catches it.
- A line that passed the same way three runs in a row can become a scripted check
  (Python, since Node is not installed here); suggest it, don't do it unasked.

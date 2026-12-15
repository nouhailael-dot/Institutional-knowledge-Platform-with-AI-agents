# Quality rules for every page

What "good" means on any COMPASS screen, checked on every screen of a page eval. Each
rule comes from a decision; add one whenever a screen is rejected for a reason not here.

| ID | Rule | From |
|---|---|---|
| Q1 | No raw values on screen: no `undefined`, `null`, `NaN`, `[object Object]`, record ids, JSON, code or tool names | Planner bug, 14 Dec |
| Q2 | Dates in US style, as the page's own date code writes them; never `2027-05-04` shown to a person (date inputs excepted) | GHUS, 2 Dec |
| Q3 | Missing information never hides a record and never blocks a save; an empty value is left out or shown with the page's empty mark | 29 Nov, 14 Dec |
| Q4 | Nothing is invented: a value on screen is in the database or its source; nothing is guessed to fill a gap | AGENTS rule 7 |
| Q5 | No form asks a person to type their own name; who did something comes from the account | 23 Nov |
| Q6 | A destructive or saving button asks once, names the record, and its message afterwards says what happened to which record | 27 Nov, 12 Nov |
| Q7 | Labels and headings in title case, as the rest of the page; the same thing has the same name everywhere (Parked, Pending Review, Verified) | 27 Oct |
| Q8 | A link to another record opens that record's page; a name with no record is plain text, never a dead link | 14 Dec |
| Q9 | An outside link opens in a new tab | – |
| Q10 | A count on screen equals what it counts | – |
| Q11 | No console error from the page's own requests | – |
| Q12 | At phone width (375 px): no sideways scroll of the page; every button reachable | – |
| Q13 | Wording: plain and short, no praise, no "AI" jargon, no promise the page does not keep | 29 Nov |

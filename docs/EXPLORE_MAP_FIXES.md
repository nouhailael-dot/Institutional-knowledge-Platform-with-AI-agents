# Explore and Map — fixes checklist

From the test of 28 Nov 2026: 3 new maps (phosphate fertilizers and soil health in
Florida; desalination and water-reuse events in the US; AI for agriculture in
California), 53 cards read one by one, and 3 re-runs of map 3 on 29 Nov 2026.
The agent is `src/map_agent/`; the page is `frontend/index.html`.

## Done

- [x] 1. Wrong websites (a blog, CB Insights, another organization's site): a website is
      kept only when its address carries the organization's name — `c69ccfe`.
- [x] 2. Missing websites: one search for each selected organization without one — `c69ccfe`.
- [x] Website search cost: $0.044 → $0.020 a search (card's own pages first, then a
      links-only search on Haiku) — `ecb300e`.
- [x] A lab or project no longer matches on its university's words (Wan Du Lab →
      vista.ucmerced.edu) — `ecb300e`.
- [x] 3. People: an organization map carries no people; people are a separate search
      ("Find relevant people" on a card, or a request). The plan's summary no longer
      promises them and offers the experts next — `2be3aeb`.

## Results quality (agent)

- [x] 4. Startups pushed out of the top 10 (map 3: every startup "Not among the top 10"):
      every map used the 80/20 academia rule and the planner turned it into a preference.
      The searches now look for the kinds the request names; map 3 re-run: 4 startups in
      the top 10 (#1, #2, #5, #6) — `c7e4041`.
- [x] The planner still adds a preference of its own ("established teams with clear
      expertise", map 3, 29 Nov): told not to add quality criteria the user did not name.
- [ ] DECISION: slash-joined cards ("UC Davis Department of Plant Sciences / Cooperative…"):
      the rules already say one record per unit; splitting them needs facts per unit.
- [x] 5. Wrong or weak sources: FIPR cites a Wikipedia page about Phil L. Rinaldi;
      yahoo.com, autos.yahoo.com, marketresearchreports.com; a 1999 article as the only source.
      A page source must now name the organization in its own text (not its reference
      list): on the 4 test maps this drops the 2 Rinaldi sources of 51 and keeps the rest.
      One line per article (the same page twice, one article on three yahoo.com sites).
      A source's year shows when its address carries one ("archive.news.ufl.edu (1999)").
      Weak sites are kept: a list of bad sites would be guesswork. New maps only for the
      first two; the year shows on saved maps too.
- [x] 6. Backwards relationship: Florida Poly "Operated by FIPR" (FIPR is a unit of Florida Poly).
      When two cards each claim to belong to the other, the "unit of" is kept.
- [x] 7. Same line repeated: "Unit of Florida Polytechnic University" ×3. One line per
      relationship and organization, also when two finds merge.
- [x] 8. Repeated facts: Mosaic "Ownership", "Ownership & Size", "Ownership and scale";
      two "Institution control" lines joined. One fact per template column, under the
      template's name, keeping the most detailed value.
- [x] 9. The AI's reasoning in descriptions and facts ("not provided in supplied sources",
      "indicating the symposium itself occurs…"). The AI is told not to write about its
      sources, and clauses that do are taken out ("amount not disclosed" stays). Ismail's
      withoutAgentNotes also hides such notes on the page.
- [x] 10. Facts in the wrong place: Mosaic's Funding describes money Mosaic gives;
      WateReuse California's description talks about Texas. Funding is now "money this
      organization received or holds"; a description is only about the organization.
- [ ] 11. Wrong category: FIPR as a university; JPL category type "Consortium-Operated".
      DECISION: the intern guide makes a unit run by a university "University / Academic
      Institution", so FIPR (part of Florida Poly) follows the guide. JPL (run by Caltech)
      should be "University-Operated"; that is the AI's choice, not a rule.
- [x] 12. False duplicate warnings: two different UF centers; WateReuse Symposium vs
      Florida WateReuse Conference; Membrane Technology Conference vs ACE27. Two names that
      each have a word of their own are not flagged; near-copies still are.
- [x] 13a. Internal numbers in reasons ("duplicate of entry 4"): the candidate's name is
      shown instead.
- [ ] 13b. DECISION: a card with no location found: keep it or leave it out of a California
      map? (Farmblox kept, Cropsy left out.) The Arizona symposium had a year (2027), the
      Florida and Texas ones none, so the date rule treated them as asked.

## Events

- [x] 14. Region lost: "Las Vegas, NV (Caesars Palace)", "Honolulu, United States". A venue
      no longer hides the state, well-known conference cities give theirs, and the AI is
      asked for "City, ST - venue".
- [x] 15. Doubtful listings: decided 29 Nov — an event whose only source is conferenceindex.org
      is left out (the desalination re-run had 6 of 9 picks from it alone). Events GHUS
      cannot attend (a regulator-only summit) are still shown: not decided.
- [x] 16. The 12-month window shrinks: "through mid-2027", then "in 2027". The planner is
      given the exact window (today to the same day next year).

## Planner wording

- [x] 20. The first reply opens "Thanks for that — this is helpful".
- [x] The planner's questions promise "Either way, I'll get both".

## Display (page)

- [x] 17. After "+ New map", the header shows the previous map's title.
- [x] 18. Cards disappear while the map runs (19 → 8): they are candidates; the left-out
      ones move under "results that don't match". A note now says so while the map runs.
- [x] 19. "No entities found…" shows while the search is still running.
- [x] 21. "Not found" and "Not Found" mixed (now Not Found); "2027 (Exact Date Not Found)
      (Upcoming)" (now "· Upcoming"); "#=228" (now "#228 (tied, Global)"). The missing space
      between rankings was a reading error: they are separate pills.
- [x] 22. Messy names: "Mosaic Company (The Mosaic Company / Mosaic Fertilizantes)": the
      names in such a bracket become other names.
- [x] Clicking a website link replaced the map page: not a bug. Links open a new tab; the
      in-app test browser opened it in the same one.

## Small website follow-ups

- [x] A one-word name inside another address: Verdi → verdichorus.org (a choir). The
      address must now be the name, or the name with a short ending (verdiag.com, mosaicco.com).
- [x] Startups whose search returns only directories (Arable, Phytech, Blue River): a test
      on 29 Nov ($0.06) found all three sites with the name, what it does and the
      directories left out. The one website search now uses that wording (no extra cost).
- [x] Kearney REC: kare.ucanr.edu refused ("kare" starts its initials KAREC but is not them).
- [x] Deep pages as the website (sensoterra.com/soil-moisture-…): use the front page.
- [ ] DECISION (optional): a "Web page" fallback for labs and projects with no site of their own.

## Found on the map 3 re-run (29 Nov 2026, after all the fixes)

- [x] Agrisense Technologies (California) got agrisensehub.in: a US organization's
      website may not end in another country's code (.in, .uk...); .ai, .io, .co stay.
- [x] While the planner was thinking, the page could read the map as finished: no Stop
      button and no progress line for the whole run. The page shows it running again
      once the plan starts.
- [ ] GroGuru: groguru.com exists but the website search did not return it.
- [ ] The first reply still adds a little praise ("That's a strong foundation"): left as it
      is (decided 29 Nov).

## Found on the events and Florida re-runs (29 Nov 2026)

- [x] The cheaper website search rewrote the query (dropped "official website" and the
      directory exclusions), so FIPR, Florida Poly and Nutrien got no website. It now searches
      the query word for word; the focus words are used for startups only; an address spelled
      from the name's words is accepted (floridapoly.edu for Florida Polytechnic University).
- [x] Mosaic "funded by University of Florida": backwards (Mosaic funds UF). The instructions
      now say "funded by X" means X gives money to this organization.
- [x] Two Mosaic cards ("The Mosaic Company", "Mosaic Company (Florida Phosphate Operations)"),
      neither merged nor flagged. A leading "The" no longer makes two names differ: they merge.
- [x] The planner asked "start with the research centers or the companies?" although the
      request named both. It no longer asks when several kinds are named.
- [x] Tested on 29 Nov: conferenceindex.org events left out (4 on the desalination map; the
      4 picks are real events). The website search now runs word for word.
- [ ] FIPR got mosaicfloridaphosphate.com (Mosaic's site): the name word "phosphate" sits
      inside the address. A name word should count only at the start of an address part.
- [ ] Four UF units got blogs.ifas.ufl.edu: refuse a blog or news sub-site as a website.
- [ ] Mosaic got no website: the cheaper search returned nothing; then run the regular one.

## Verify, Park and Reject tested (29 Nov 2026)

- [x] Park, Unpark and Reject work (events map).
- [x] Verify failed on every card with a topic: the backend still read the topic table
      removed by migration 820 — fixed (cf6b266, Ismail's file).
- [x] A startup without a published development stage could not be verified (AgWaterAI):
      information not found no longer stops a record — fixed (84c1ae6, platform and backend).
- [x] A verified event saved no place ("City, ST - venue"): the save reads it now.
- [x] UF/IFAS Southwest Florida REC said "In the directory" but the writer held it as a
      possible duplicate of University of Florida (UF): the card says "Not saved" with the
      reason now.
- [ ] Why the writer matched a UF center with University of Florida (UF) at score 1.0
      (its website is a faculty page): Ismail's duplicate check or that record's data.
- [ ] WateReuse California Annual Conference 2027 is in the Directory without its place
      (saved before the fix): add Palm Desert, California with Edit.
- In the Directory after the test: WateReuse California Annual Conference 2027, Next
  Generation Water Summit 2027, AgWaterAI.

## Not tested yet

- Excel and PowerPoint downloads, "Monitor this topic", "Find relevant people" (paid).

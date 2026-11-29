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
- [ ] The planner still adds a preference of its own ("established teams with clear
      expertise", map 3, 29 Nov).
- [ ] Slash-joined cards ("UC Davis Department of Plant Sciences / Cooperative…"); the
      rules say one record per unit.
- [x] 5. Wrong or weak sources: FIPR cites a Wikipedia page about Phil L. Rinaldi;
      yahoo.com, autos.yahoo.com, marketresearchreports.com; a 1999 article as the only source.
      A page source must now name the organization in its own text (not its reference
      list): on the 4 test maps this drops the 2 Rinaldi sources of 51 and keeps the rest.
      One line per article (the same page twice, one article on three yahoo.com sites).
      A source's year shows when its address carries one ("archive.news.ufl.edu (1999)").
      Weak sites are kept: a list of bad sites would be guesswork. New maps only for the
      first two; the year shows on saved maps too.
- [ ] 6. Backwards relationship: Florida Poly "Operated by FIPR" (FIPR is a unit of Florida Poly).
- [ ] 7. Same line repeated: "Unit of Florida Polytechnic University" ×3.
- [ ] 8. Repeated facts: Mosaic "Ownership", "Ownership & Size", "Ownership and scale";
      two "Institution control" lines joined.
- [ ] 9. The AI's reasoning in descriptions and facts ("not provided in supplied sources",
      "indicating the symposium itself occurs…").
- [ ] 10. Facts in the wrong place: Mosaic's Funding describes money Mosaic gives;
      WateReuse California's description talks about Texas.
- [ ] 11. Wrong category: FIPR as a university; JPL category type "Consortium-Operated".
- [ ] 12. False duplicate warnings: two different UF centers; WateReuse Symposium vs
      Florida WateReuse Conference; Membrane Technology Conference vs ACE27.
- [ ] 13. "Don't match" reasons inconsistent (Farmblox kept, Cropsy left out, both with no
      location; Arizona symposium kept without a date, Florida and Texas ones left out) and
      internal numbers shown ("duplicate of entry 1").

## Events

- [ ] 14. Region lost: "Las Vegas, NV (Caesars Palace)", "Honolulu, United States".
- [ ] 15. Events GHUS cannot attend (regulator-only summit) or doubtful listings
      (a single conferenceindex.org page).
- [ ] 16. The 12-month window shrinks: "through mid-2027", then "in 2027".

## Planner wording

- [ ] 20. The first reply opens "Thanks for that — this is helpful".
- [ ] The planner's questions promise "Either way, I'll get both".

## Display (page)

- [x] 17. After "+ New map", the header shows the previous map's title.
- [x] 18. Cards disappear while the map runs (19 → 8): they are candidates; the left-out
      ones move under "results that don't match". A note now says so while the map runs.
- [x] 19. "No entities found…" shows while the search is still running.
- [x] 21. "Not found" and "Not Found" mixed (now Not Found); "2027 (Exact Date Not Found)
      (Upcoming)" (now "· Upcoming"); "#=228" (now "#228 (tied, Global)"). The missing space
      between rankings was a reading error: they are separate pills.
- [ ] 22. Messy names: "Mosaic Company (The Mosaic Company / Mosaic Fertilizantes)" (agent, not page).
- [x] Clicking a website link replaced the map page: not a bug. Links open a new tab; the
      in-app test browser opened it in the same one.

## Small website follow-ups

- [x] A one-word name inside another address: Verdi → verdichorus.org (a choir). The
      address must now be the name, or the name with a short ending (verdiag.com, mosaicco.com).
- [ ] Startups whose search returns only directories (Arable, Phytech, Blue River): no
      website found.
- [ ] Kearney REC: kare.ucanr.edu refused ("kare" starts its initials KAREC but is not them).
- [ ] Deep pages as the website (sensoterra.com/soil-moisture-…): use the front page.
- [ ] Optional: a "Web page" fallback for labs and projects with no site of their own.

## Not tested yet

- Verify, Park and Reject (they write to the live database), Excel and PowerPoint
  downloads, "Monitor this topic", "Find relevant people" (paid).

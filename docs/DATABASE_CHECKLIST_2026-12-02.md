# Database checklist - meeting with the manager and team (2 Dec 2026)

Built from the meeting summary. Tick a line only once it is done and checked.
The Excel version is `docs/COMPASS - Database checklist (2 Dec).xlsx`.

Owners: **N** Nouhaila, **I** Ismail, **F** Fatima Zahra, **G** a team decision.
A line with no owner was not assigned in the meeting.

---

## 1. Data field descriptions

- [ ] Prepare the data field descriptions.

## 2. Database architecture

- [ ] Agree the tables, columns and data fields, with no unused columns. G
- [ ] Add a source column and rename the three sources: Data Feed, Explore and Map,
      Original Mapping. G
- [ ] Align Explore and Map's labels ("AI mapped", "imported") with the new names. N

## 3. Data cleaning

- [ ] Merge Fatima Zahra's and David's spreadsheets and resolve the cross-mapping.
      *Open: how one organization in two sectors is shown (e.g. UMC Space).*
- [ ] Remove duplicates, keeping similar organizations apart (e.g. the two Northwestern
      departments).
- [ ] Fix the wrong aggregate labels (John Deere, Nutrien, Orsted, US Dept. of Energy).
- [ ] Remove the 13 "imported phase 1" test organizations and the headings entered as
      organizations. I

## 4. AI enrichment and descriptions

- [ ] Write the enrichment prompt: descriptions that fit the mapped sector (UC Davis for
      agriculture, not just "university").
- [ ] Review the prompts before any run. F
- [ ] Run the existing enrichment agent separately, not through the platform UI, as a
      dry run first.
- [ ] Use one shared set of descriptions for both agents.
- [ ] Confirm rankings are included in both agents' output.

## 5. Feed the imported data to the database

- [ ] Load the cleaned and enriched data into the new database through the approved
      backend writers, as a dry run first.
- [ ] Check what was loaded: organization count, sources, sectors, descriptions.
- [ ] Show it in the platform (Directory, Ask).

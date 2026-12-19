# Tracker: every slide's decisions, explanations and visuals in the rare-responders chapter

The teaching deck (`_Docs/teaching/rare_responders/deck/project/slides/`, 40 slides) and the chapter
(`_Docs/teaching/rare_responders/chapter/detecting-rare-responders.html`) were compared slide by slide against the
chapter's full text. Each row below is something a slide states, decides or draws that the chapter lacks, states only
in part, or contradicts. A row goes to `done` when the chapter carries it and, for a number, when
`_Docs/teaching/rare_responders/check.py` checks the chapter quotes it; a new figure is `done` once it has been rendered
and looked at. This file is deleted by the pull request that closes its last row.

States: `todo`, `doing`, `done`, `declined` (with the reason).

Counts are read from the rows (count the rows whose State column says done, todo and so on); they are not typed here.

| # | Slides | What the chapter lacks | Where it goes | State | Evidence |
|---|---|---|---|---|---|
| 1 | 2 | The DC–T cell assay: a protein drug, dendritic cells presenting it on MHC, a matching CD4 T cell dividing, anti-drug antibodies in patients; the in-vitro assay and its literature (Jawa 2020, Joubert 2016, Siegel 2022, Delluc 2011); drug-specific T cells at 0.01–0.3 per million | §1, new opening subsection, with a figure | done | §1 "The assay": four-step chain, assay, rarity, four sources with DOIs; figure assay (figures.py) |
| 2 | 3 | Why a bulk culture hides responders: flow cytometry samples 20,000 of 63,500 cells and sees about 20 responder events; imaging the whole well counts all 64 but the total rises only 4 %; cytokines lift bystanders | §1 | done | §1 "Why a shared well hides the responders": flow 20 of 20,000 of 63,500, imaging +4 %, bystanders; figure bulk A |
| 3 | 4 | Dividing a well into nanowells isolates responders: each nanowell is its own co-culture, its walls keep cytokines in, cells stay in place so plain images count them with no dye | §1 | done | §1, same subsection: nanowells as co-cultures, walls hold cytokines, no dye; figure bulk B |
| 4 | 5, 39 | The plate design: six donors per plate, each a block of control and molecules A, B, C in four replicate wells; comparisons always within a donor | §1, with a plate-map figure | done | §1 "The plate": six donors, 4 × 4 blocks, comparisons within a donor; figure platemap |
| 5 | 6, 7 | How a nanowell is seeded (one DC loaded with the well's molecule, zero to three T cells at random) and followed over time (nanowell 417, 2 → 8 T cells, FC 4; the midway image is not used) | §1, with a figure | done | §1 "One nanowell, followed over time": seeding, nanowell 417, 2 → 4 → 8, midway unused; figure nanowell |
| 6 | 8, 9 | The example plate drawn as beeswarms: one column per well, 1 blue dot = 10 nanowells, every nanowell past the cutoff drawn in orange; the cutoff pooled from all control nanowells; wells are never merged | §4 opening, new figure beside Figure 13 | done | §4 opening: one pooled cutoff, wells never merged, counts of all four conditions; figure beeswarm |
| 7 | 9, 22, 24 | The example plate's three molecules A, B and C (B 9, 10, 64, 13; C 13, 15, 15, 14) as real molecules of one donor, with their results; the chapter's treated wells T1–T4 named as molecule A's | §4.1, §5 | doing | |
| 8 | 10 | The well-level causes of r in this assay (which T-cell precursors a well happens to receive, each well's own batch of DCs, plate position, imaging); a count of 20 or more at r = 0.002 (6 % of untreated wells) beside 0.3 % and 15 % | §3.2, §3.3 | done | §3.2 the assay’s own causes (T-cell sampling, DC batch, plate position, imaging); §3.3 r = 0.002 gives SD about 5 and 6 % |
| 9 | 11, 20 | The algorithm as six steps on one page, run for A and for B side by side; only the gap δ is tested, r is never tested but decides the test | §4.1, new summary table | done | §4.1 "The whole algorithm on one page": six stages for A and B; only δ tested, r decides |
| 10 | 13 | The worked table from average count to rate, odds and log-odds for control and A | §4.1 step 3 | done | §4.1 step 3: table control 10 / 1.0 % / 0.0101 / −4.60 and A 24 / 2.4 % / 0.0246 / −3.71; δ = 0.89, e^0.89 = 2.43 |
| 11 | 14 | One well scored under two guesses: P(K = 7) is 0.090 at 1.0 % and 0.00003 at 2.4 %; the one-rate guess with r = 0 scores log L = −32.3 | §4.1 step 5 | done | §4.1 step 5 box "one well, two guesses": 0.090 against 0.00003 |
| 12 | 15, 38 | The log-likelihood hill against δ: step 3 at its top, step 4 at δ = 0, the climb of the search, and the 95 % interval read 1.92 below the top (δ 0.53 to 1.27, odds ratio 1.7 to 3.6) | §4.1, new figure | done | §4.1 after the seven-steps box: profile hill, search, 1.92 line, δ 0.53–1.27, C’s interval includes 1; figure hill |
| 13 | 17 | The what-if fit with one rate and r forced to 0 (log L −32.3), and why step 3 then wins by 12.1 rather than 7.12 | §4.1 step 6 | done | §4.1 step 6: the what-if with r forced to 0, log L −32.33, wins by 12.08 not 7.12 |
| 14 | 19, 12 | A and B side by side: same average 24, B's r = 0.008, log L −29.78 and −30.22, D 0.89, z 0.95, p 0.17; fitted averages 13.3 and 20.8; B's 95 % range of 0 to about 53; one well with many responders is not evidence | §4.1, new subsection | done | §4.1 "Two molecules with the same average": table, r 0.008 → 0.009, fitted 13.3 / 20.8, range 0 to about 53 |
| 15 | 22 | What the test assumes, listed; the odds ratio and interval for A, C and B; each A well's per-well p of 0.2 | §4.1 | done | §4.1 "What the test assumes": eight assumptions, table for A, C, B with odds-ratio intervals, per-well p 0.2 |
| 16 | 22, 39 | Contradiction: the chapter says a plate term is added for wells on several plates; the slides decide no plate offset is fitted and a donor's wells on several plates are treated as one set | §4.1, rewrite | done | §4.1 "Wells on more than one plate" rewritten: no plate offset fitted, a donor’s plates one set, adds to r |
| 17 | 25 | The relabelling statistic for the exceedance test itself (mean count of the "treated" wells; A at 1/70) and the Fisher fallback below 3 + 2 wells, labelled anti-conservative | §4.6, §6 | todo | |
| 18 | 24 | Benjamini–Hochberg worked on A, C and B (p 0.00008, 0.041, 0.17 → q 0.00024, 0.061, 0.17); 14 % family-wise for three null molecules; the correction runs within each donor | §5 | todo | |
| 19 | 26 | Caution: a shift of the whole distribution also raises the count (made-up well, K = 35); check medians; the seeding look-alike; per-well normalisation is off | §4.5 | todo | |
| 20 | 27 | Choosing the cutoff: the 95th / 99th / 99.9th trade-off table, declared in advance, the other two reported beside it | new §4.7 | todo | |
| 21 | 28 | The precision of r from four wells: three simulated sets with true r = 0.01 giving 0.001, 0.005, 0.016; half the time below half the truth | §3.4 | done | §3.4: three simulated sets at true r = 0.01 give 0.001, 0.005, 0.016; below half the truth about half the time |
| 22 | 29 | How precisely a group's rate is known: more nanowells levels off (±0.70, 0.52, 0.50) while more wells keeps shrinking (±0.74, 0.35, 0.26) | §3.5 | done | §3.5: ±0.70 / 0.52 / 0.50 against ±0.74 / 0.35 / 0.26; figure precision |
| 23 | 30 | Simpler tests on the example plate: pooled Fisher, Welch t-test and rank test against this test for A, C and B | §4.4 or new box | todo | |
| 24 | 31 | How far to trust p: per-design false-call rates (4 + 4 to 8 + 8), z had to pass 1.91 for a true 5 %, C treated as not shown | §7 | todo | |
| 25 | 32 | Molecule B's well at 64: two readings, what the test can and cannot say, what would tell them apart | §4.1, box | done | §4.1 box "reading not detected as does nothing": two readings, what tells them apart |
| 26 | 33 | The effect stated three ways (odds ratio 2.4, rate 1.0 → 2.4 %, about 14 extra nanowells per 1,000, roughly 7 to 25) and what it does not say; about 58 % of an A well's exceedances attributable | §4.1 | done | §4.1 "The size of the effect, three ways": 2.4 (1.7–3.6), 1.0 → 2.4 %, 14 (7–25) per 1,000, 58 % |
| 27 | 34 | The beta and beta-binomial drawn for step 4 of A and for B's fit, with a = π(1 − r)/r, b = (1 − π)(1 − r)/r and step 4's a = 6.4, b = 367 | §4.1 or §2.3, new figure | done | §4.1: a = π(1 − r)/r, b = (1 − π)(1 − r)/r, a = 6.4, b = 367, B’s 0.4–5.2 %; figure beta |
| 28 | 35 | Power against the true odds ratio for r = 0, 0.0027, 0.008 at 4 + 4 and 8 + 4 wells | §7, new figure | todo | |
| 29 | 36 | One shared r or one per group: z and p for A, C, B both ways, and why the test shares one | §4.1, box | done | §4.1 box "one shared r, or one per group?": z and p both ways for A, C, B |
| 30 | 37 | Leave-one-out: variances 17 (pooled), 36 (leave-one-out), 25 (known cutoff); leave-one-out errs on the cautious side | §4.1 Going deeper | done | §4.1 leave-one-out box: variances 17, 36, 25, leave-one-out errs cautious |
| 31 | 39 | Several donors and plates: within a donor, correction per donor, reading across donors | new §6 subsection | todo | |
| 32 | 12, 40 | Symbols the slides use that the chapter writes differently (xᵢ for the well indicator, Kᵢ, P(Kᵢ given π, r)); the appendix to match | equation (20), appendix | doing | |

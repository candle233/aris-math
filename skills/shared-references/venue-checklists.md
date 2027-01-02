# Venue Checklists for ML Conferences, IEEE, and Math / Theory Journals

Use this reference near the end of `paper-plan` and during the final checks in `paper-write`.
For the full 33-journal math/theory catalog, generic publisher codes, and reviewer personas, see [`math-journal-catalog.md`](math-journal-catalog.md).

## When to Read

- Read once when setting the target venue.
- Read again before locking the outline.
- Read again during final submission-readiness checks.

## Universal Requirements

Across these venues, the following are usually expected:

- blinding matches the target venue policy (double-blind for most ML conferences, `OR`, and `TMLR`; single-blind for most math journals and IEEE),
- enough proof detail or experimental detail for independent verification/reproduction,
- honest limitations and scope boundaries,
- clear mapping from claims to evidence.

## Universal Math & Theory Journal Requirements

Across AMS, SIAM, Springer Nature, Elsevier, IMS, INFORMS, JMLR, and TMLR math/theory submissions:

- **Blinding**: follow the specific journal's rule — do **not** strip author blocks for single-blind journals, and strictly anonymize double-blind journals (`OR`, `TMLR`, and any portal marked double-blind).
- **Length**: flexible unless a journal explicitly states a guideline (e.g., *Operations Research* ~32 pp. double-spaced). Do **not** artificially truncate proofs to fit a 9-page ML conference cutoff.
- **Proof placement**: place complete proofs in the main body unless the journal explicitly uses a separate electronic companion / online supplement (e.g., INFORMS).
- **Metadata**: include **MSC 2020** classification codes and **keywords** where required (most math journals).
- **Mathematical hygiene**: collect standing assumptions and a notation summary early; check every quantifier, measurability/integrability/regularity side condition, and boundary case.
- **Class-collision guard**: never load `amsthm` or redefine `theorem`/`lemma`/`proposition`/`corollary`/`definition` under `siamart220329` or `jmlr2e`.

## AMS / General Math Journals (`AMS_MATH`: e.g., `ANNALS`, `JAMS`, `TAMS`, `MCOM`, `CPAM`, `OMS`, `MATHFIN`)

Planning implications:
- Use `ams_math.tex` (`\documentclass[11pt,reqno]{amsart}`, native in TeX Live) as submission or local drafting template.
- Single-blind by default; include `\author`, `\address`, `\email`, `\thanks`.
- Include `\subjclass[2020]{Primary ...; Secondary ...}` and `\keywords{...}` (note: `ANNALS` does not require keywords).
- Structure around clear main theorems stated in Section 1, followed by preliminaries, auxiliary lemmas, complete proofs, and optional numerical illustrations.

Final-check implications:
- Verify equation numbering (`\numberwithin{equation}{section}`), `\bibliographystyle{amsplain}` (or target journal's `.bst`), and all cross-references via `cleveref`.
- Confirm non-AMS Wiley/T&F journals (`CPAM`, `MATHFIN`, `OMS`) are checked against their portal upload notes before submission.

## SIAM Journals (`SIAM_JOURNAL`: `SIOPT`, `SIFIN`, `SIMODS`, `SINUM`, `SIMA`, `SICON`)

Planning implications:
- Use `siam_journal.tex` (`\documentclass[review,hidelinks,onefignum,onetabnum]{siamart220329}`). Download `siamart220329.cls` from SIAM before final build; draft locally with `amsart` fallback if missing.
- Single-blind; include `\headers`, `\funding`, `\begin{keywords}`, and `\begin{AMS}` (MSC 2020).
- `SIOPT` and `SIMODS` generally expect numerical experiments accompanying algorithmic/data-science contributions; `SINUM` expects rigorous error/stability proofs alongside convergence tests; `SIMA` is pure analysis.

Final-check implications:
- Confirm `amsthm` is **NOT** loaded and `\newsiamthm` / `\newsiamremark` are used for custom environments.
- Confirm `\bibliographystyle{siamplain}` and line numbers (`review` option) are enabled for initial submission.

## Springer Nature Math Journals (`SPRINGER_MATH`: `MATHPROG`, `JOTA`, `COAP`, `PTRF`, `FINSTOCH`, `FOCM`, `NUMMATH`, `ARMA`, `CVPDE`, `INVENT`)

Planning implications:
- Use `springer_math.tex` (`\documentclass[pdflatex,sn-mathphys-num]{sn-jnl}` or `sn-basic`/`sn-mathphys-ay`). Draft locally with `ams_math.tex` if `sn-jnl.cls` is absent.
- Single-blind default; include `\keywords`, `\pacs[MSC Classification]{...}`, Funding, and Statements and Declarations (competing interests).
- Match empirical bar: `COAP` expects strong computational benchmarking; `MATHPROG` Series A is theory-first while Series B welcomes computational depth.

Final-check implications:
- Confirm all backmatter declarations (`Funding`, `Statements and Declarations`) are present and theorem styles use `thmstyleone`/`thmstyletwo`/`thmstylethree`.

## Elsevier Math Journals (`ELSEVIER_MATH`: `SPA`, `JFA`, etc.)

Planning implications:
- Use `elsevier_math.tex` (`\documentclass[preprint,12pt]{elsarticle}`, native in TeX Live).
- Do **not** load `cite` — `elsarticle` loads `natbib`. Choose `elsarticle-num` or `elsarticle-harv`.
- Include `\begin{keyword} ... \sep ... \MSC[2020] ... \end{keyword}` inside `frontmatter`.

Final-check implications:
- Verify `\cortext` / `\affiliation` / `\ead` fields, Highlights file (if requested by the journal portal), and CRediT / declaration of competing interest.

## IMS Journals (`IMS_JOURNAL`: `AOP`, `AAP`, `AOS`, `BERNOULLI`)

Planning implications:
- Use `ims_journal.tex` (`\documentclass[aop|aap|aos|bj]{imsart}`). Draft locally with `ams_math.tex` if `imsart.cls` is absent.
- Confirm blinding rule on the specific IMS journal EJMS portal before upload (default single-blind; check special tracks).
- Include `\begin{keyword}[class=MSC]` (MSC 2020) and `\begin{funding}`.

Final-check implications:
- Confirm journal class option matches the target journal (`aop`/`aap`/`aos`/`bj`), `\bibliographystyle{imsart-number}` (or `imsart-nameyear`), and all proofs/measurability/integrability conditions are self-contained.

## INFORMS Journals (`INFORMS_JOURNAL`: `MOR`, `OR`)

Planning implications:
- Use `informs_journal.tex` (`\documentclass[moor,nonblindrev]{informs3}` for **single-blind** `MOR`; `\documentclass[opre,blindrev]{informs3}` for **double-blind** `OR`, or `informs4` per portal).
- Include `\KEYWORDS`, `\MSCCLASS`, and `\ORMSCLASS`. Use `natbib` + `\bibliographystyle{informs2014}`.
- For `OR`, budget **~32 pages double-spaced (including references)** and place extended proofs/studies in the e-companion / appendices; `MOR` allows flexible length and pure-theory contributions.

Final-check implications:
- **Critical for `OR`**: verify complete anonymization (`[blindrev]`, no identifying `\ARTICLEAUTHORS`, grants, or self-citation leaks).
- Confirm managerial/operational relevance (`OR`) or foundational OR mathematical depth (`MOR`).

## JMLR (`JMLR`)

Planning implications:
- Use `jmlr.tex` (`\documentclass[twoside,11pt]{article}` + `\usepackage{jmlr2e}`). Single-blind, flexible length (~25–50 pp.).
- Significant expansion expected if building on a prior conference paper (new theory, deeper analysis, or substantially broadened experiments).

Final-check implications:
- Confirm `amsthm` is **NOT** loaded alongside `jmlr2e`.
- Include `\begin{keywords}`, `\acks{...}`, and clearly state any prior conference version.

## TMLR (`TMLR`)

Planning implications:
- Use `tmlr.tex` (`\documentclass[10pt]{article}` + `\usepackage{tmlr}`). **Double-blind** on OpenReview; flexible length.
- Optimize for **claims supported by clear evidence** and audience interest — avoid hype or unsupported generality claims.

Final-check implications:
- Confirm anonymous `\usepackage{tmlr}` (not `[preprint]` or `[accepted]`) for submission, complete reproducibility details, and `\bibliographystyle{tmlr}`.

## NeurIPS

Planning implications:

- The paper checklist is mandatory.
- Claims in the Abstract and Introduction must align with the actual evidence.
- The paper should discuss limitations honestly.
- Reproducibility details, hyperparameters, data access, and compute usage should be documented.
- Statistical reporting should specify error bars, number of runs, and how uncertainty is computed.

Final-check implications:

- Confirm the paper checklist is complete.
- Ensure limitations, reproducibility details, and compute reporting exist somewhere appropriate.
- Verify theory papers include assumptions and full proofs in the main paper or appendix.

## ICML

Planning implications:

- The paper must budget space for an ICML-style Broader Impact statement.
- Reproducibility expectations are strong: data splits, hyperparameters, search ranges, and compute should be documented.
- Statistical reporting should state whether uncertainty uses standard deviation, standard error, or confidence intervals.

Final-check implications:

- Ensure the Broader Impact statement is present in the expected location.
- Confirm anonymization is strict: no author names, acknowledgments, grant IDs, or self-identifying repository links.
- Verify experimental details are detailed enough for replication.

## ICLR

Planning implications:

- Reproducibility and ethics statements are often recommended even if not always mandatory.
- If LLMs materially contributed to ideation or writing to the point of authorship-like contribution, plan a disclosure section or appendix note.
- Keep the story front-loaded because ICLR reviewers often judge quickly from the early pages.

Final-check implications:

- Decide whether LLM disclosure is required for this project.
- Confirm the paper includes enough reproducibility guidance, code/data availability information, and limitations discussion.
- Check that the contribution is already clear by the end of the Introduction.

## IEEE Journal (Transactions / Letters)

Planning implications:

- IEEE journals are typically **not anonymous** — include full author names, affiliations, and IEEE membership status from submission.
- Use `\documentclass[journal]{IEEEtran}` with `\cite{}` (numeric citations via `cite` package). Do NOT use `natbib`.
- References **count toward the page limit**. IEEE Transactions typically allow 12-14 pages total; IEEE Letters (e.g., WCL, CL, SPL) typically allow 4-5 pages total. Check the specific journal's author guidelines.
- Include an `\begin{IEEEkeywords}` block immediately after the abstract.
- The bibliography style must be `IEEEtran.bst` (produces numeric `[1]` style citations).
- IEEE journals may require a biosketch (`\begin{IEEEbiography}`) for each author in the camera-ready version.
- Some IEEE journals require a cover letter addressing how the paper differs from conference versions (if applicable).

Final-check implications:

- Confirm author names and IEEE membership grades are correct (Member, Senior Member, Fellow).
- Verify the total page count including references is within the journal's limit.
- Check that all figures meet IEEE quality requirements: 300 dpi minimum, proper axis labels, readable when printed in grayscale.
- Ensure the paper uses two-column IEEE format throughout (the `[journal]` option handles this).
- Verify no `\citep` or `\citet` commands are present — IEEE uses `\cite{}` only.
- Check that `\bibliographystyle{IEEEtran}` is used.

## IEEE Conference (ICC, GLOBECOM, INFOCOM, ICASSP, etc.)

Planning implications:

- Most IEEE conferences are **not anonymous** (except some like IEEE S&P). Include full author information.
- Use `\documentclass[conference]{IEEEtran}` with `\cite{}` (numeric citations).
- References **count toward the page limit**. Typical limit: 5-6 pages (e.g., ICC, GLOBECOM), some allow up to 8 pages (e.g., INFOCOM). Extra pages may incur additional charges.
- Include `\begin{IEEEkeywords}` after the abstract.
- Conference papers do NOT include author biographies.
- Some IEEE conferences accept 2-page extended abstracts — confirm the paper category before planning.

Final-check implications:

- Verify total page count including references fits within the conference limit.
- Check that figures are readable at the two-column conference format size.
- Ensure `\bibliographystyle{IEEEtran}` is used.
- Verify no `\citep` or `\citet` commands are present.
- Confirm the correct `\documentclass` option (`[conference]`, not `[journal]`).
- Some conferences require IEEE copyright notice — check submission portal for specific requirements.

## Minimal Submission Checklist

Before submission, verify:

- the venue-specific required sections and metadata (e.g., MSC 2020/keywords for math journals, paper checklist for NeurIPS, Broader Impact for ICML) are present,
- the page budget is satisfied for the venue (strict main-body or all-inclusive limit for conferences/IEEE/`OR`; flexible completeness without artificial truncation for math journals),
- the contribution bullets do not overclaim,
- citations, figures, tables, proofs, and references are internally consistent,
- blinding matches the target venue policy (anonymized for double-blind venues incl. ML conferences, `OR`, and `TMLR`; full author block included for single-blind math journals and IEEE).

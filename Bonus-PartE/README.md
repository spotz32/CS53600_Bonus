# CS 536 Bonus Project — Part E: report, summary and presentation

Part E holds the final technical report, the one-page submission summary and the
ten-slide in-class presentation, with every figure and evidence file they use. Building
the PDFs needs nothing outside this folder. The built PDFs are already included:
`main.pdf`, `submission-summary.pdf` and `presentation.pdf`.

---

## 1. Build the PDFs manually (any OS, no PowerShell scripts)

Any one of these works. Run the commands from `Bonus-PartE`.

**Option A — Tectonic** (a single self-contained LaTeX program that downloads the
packages it needs on first use; needs Internet once). Get version 0.17.0 from
https://github.com/tectonic-typesetting/tectonic/releases, then:

```text
tectonic main.tex
tectonic submission-summary.tex
tectonic presentation.tex
```

**Option B — TeX Live or MiKTeX** (needs the `acmart` and `beamer` packages; `acmart.cls`
is also included in this folder):

```text
latexmk -pdf main.tex
latexmk -pdf submission-summary.tex
latexmk -pdf presentation.tex
```

Without `latexmk`, run `pdflatex main`, `bibtex main`, then `pdflatex main` twice.

**Option C — Overleaf:** upload this folder (including `figures/`, `acmart.cls` and
`references.bib`) and compile `main.tex` with pdfLaTeX.

Output:

- `main.pdf` — the technical report, 5 pages, ACM `sigconf`, 10 pt, two columns
- `submission-summary.pdf` — the one-page Gradescope submission summary
- `presentation.pdf` — 10 slides (16:9)

---

## 2. Optional: PowerShell scripts for Windows

If PowerShell refuses to run scripts: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

```powershell
.\Install-PartE.ps1     # downloads Tectonic 0.17.0 into tools\ (no other TeX install needed)
.\Build-PartE.ps1       # builds all three PDFs
```

The build prints a harmless "Fontconfig" notice.

---

## 3. File structure

```text
Bonus-PartE/
├── README.md
├── main.tex, main.pdf                 technical report (source and built PDF)
├── submission-summary.tex, .pdf       one-page submission summary
├── presentation.tex, .pdf             ten-slide in-class presentation
├── acmart.cls                         ACM template class, version 2.20
├── references.bib                     bibliography
├── figures/
│   ├── final/                         figures used by the report and slides
│   └── parta_vs_partd/                Part A vs Part D comparison figures and their tables
├── evidence/                          copies of every result the documents cite, with SHA-256
│                                      provenance (source_manifest.json) and the capture
│                                      inventory (capture_coverage.json)
├── prepare_artifacts.py               (optional) refreshes evidence/ and figures from Parts B–D
├── Install-PartE.ps1, Build-PartE.ps1 (optional) Windows helpers
└── tools/                             Tectonic, downloaded by Install-PartE.ps1 (not in Git)
```

**Refreshing the evidence** is needed only if results in Parts B–D change; building the
PDFs never runs it. `prepare_artifacts.py` is the only file here that reads outside this
folder (the sibling `Bonus-PartB`, `Bonus-PartC` and `Bonus-PartD` folders, including
their local `data/`). Run it from the folder that contains all five parts, with Part C's
environment:

```text
Bonus-PartC\.venv\Scripts\python Bonus-PartE\prepare_artifacts.py
```

(set `PYTHONPATH=Bonus-PartC/src` first if Part C was not installed with `pip install -e`).

---

## 4. How this meets the assignment

| Requirement (PDF, Part E and "Materials to turn in") | Where |
|---|---|
| Technical report, 4–6 pages, 10 pt, two columns, LaTeX | `main.pdf` — 5 pages |
| Latest ACM template (version 2.20), `[sigconf,10pt]{acmart}` | `main.tex` line 1 uses `\documentclass[sigconf,10pt]{acmart}`; `acmart.cls` is v2.20 |
| Describe what was done and the results; performance evaluation and enhancements in text **and** figures | `main.pdf` sections on Parts A–D, with figures from `figures/final/` and `figures/parta_vs_partd/` |
| One-page submission summary (what was done, what the demo covers) | `submission-summary.pdf` |
| 10-minute in-class presentation | `presentation.pdf` (10 slides) |
| Demo of Parts A and B in class (Part D optional) | Run with the Part B README, Section 1.5 (streaming plus on-phone recognition); Part D with the Part D README, Section 1.5 |

### Notes on the evidence

- The report keeps two kinds of runs apart: A/D streaming comparisons with recognition
  off, and gesture captures with recognition on, used to compare inference timing.
- Coverage on two phones (Pixel 5 and OnePlus CPH2611) shows the system working on more
  than one device; it does not separate hardware effects from network and scene
  differences.
- The s01 confusion matrix comes from the saved held-out evaluation. The deployed
  six-session phone model and the held-out training recipe are different artifacts, and
  earlier exploratory inspection of s01 is disclosed.
- `evidence/augmentation_study_report.md` is a copied Part C result, not documentation;
  its hash is recorded in `evidence/source_manifest.json`.

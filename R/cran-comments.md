## Submission

This is an update of varunayan from 0.4.0 to 0.5.0. It adds data sources
(CMIP6, NEX-GDDP-CMIP6, MODIS vegetation indices, live weather) and corrects
how daily and monthly totals are computed. No exported function was removed.

## Test environments

* local macOS (aarch64-apple-darwin23), R 4.6.2, `R CMD check --as-cran`
* win-builder, R-devel (2026-12-21 r91136 ucrt)
* GitHub Actions: Linux and Windows (devel, release, oldrel-1), macOS
  (release, oldrel-1)

## R CMD check results

0 errors | 0 warnings | 1 note

* Possibly misspelled words in DESCRIPTION: Didan, Eyring. These are the
  surnames of cited authors and are spelled correctly.

## Reverse dependencies

There are none on CRAN.

## Notes for reviewers

* Functions that download data need network access, and the 'ERA5' and 'CMIP6'
  functions also need Copernicus Climate Data Store credentials. Examples that
  need credentials or large downloads run only in interactive sessions; short
  downloads are wrapped in `\donttest{}`. The vignette shows the download code
  without running it.
* Tests use synthetic data. Tests that download from the IMD server run only
  when `VARUNAYAN_LIVE_TESTS=true` and are skipped on CRAN.

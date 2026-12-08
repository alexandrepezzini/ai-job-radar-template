# AI Job Radar offline matching pilot

Keep the current scoring method unless a blind holdout evaluation shows that the alternative ranks alerts better. The fit score helps prioritize jobs. It does not predict whether an applicant tracking system will approve an application. This kit does not change production, collect jobs, send alerts, or use personal résumés.

## Run the demo

Use Python 3.12. Run these commands from this kit's directory:

```bash
python3.12 -B evaluate.py --jobs demo_jobs.csv --labels demo_labels.csv --split calibration
python3.12 -B -m unittest -v
```

The kit uses a local copy of the scoring code from commit `8851553bddf99fffea70f6c1428bdd863347972e`. You do not need to install dependencies or have Git available. The evaluator does not import production modules or load a production profile.

The demo postings and labels are fictional. Use the demo to check that the evaluator runs, not to decide whether to switch scoring methods. `gates: null` means the evaluator did not have enough data to apply the decision criteria. Each profile needs at least 10 eligible jobs and at least one job rated 2, and each method must produce at least one alert overall at the 40% cutoff.

## Prepare pilot data

1. Copy the job and label CSV templates to `jobs.csv` and `labels.csv`. Save them as UTF-8, comma-separated files. To preserve line breaks in a `description`, quote the entire CSV field. Do not use real profile data. Use only public or licensed postings that you are allowed to use.
2. Collect about 30 postings for `calibration` and about 60 for `holdout`. Give each job a unique `job_id`. Use the same `company_group` for the same company across spelling variations and sources, and keep each company group in just one split. Set `language` to `en`, `pt`, or `es`. Include all three languages and multiple sources in each split, and favor more recent postings for the holdout. Remove near-duplicates manually. The script rejects identical title and description pairs after normalizing case and whitespace, but cannot recognize company aliases for you.
3. Freeze the three fictional profiles in `profiles.json`. Use whole years in `experience`, with `0` for a skill mentioned without a duration. The optional `referrals` field maps fictional companies to referral counts. Use the same counts for both scoring methods.
4. For each profile and job pair, apply the same mandatory eligibility filters before comparing scores. These may include title, region, remote work, pay, shift, and posting age. Record why in `reason`. The evaluator uses these fixed eligibility decisions and does not reapply collection or delivery filters. For ineligible pairs, use `eligible=0` and leave `relevance` blank. For eligible pairs, use `eligible=1` and assign `2` for an immediate alert, `1` for the weekly digest, or `0` for an irrelevant job. Give every pair a short reason without looking at the scores. If two reviewers are available, have them label the pairs independently before resolving disagreements.
5. Keep the holdout labels separate during calibration. Run the demo command with your own files and `--split calibration` first. Use `--split holdout` only after freezing the alternative and the decision criteria. Save the input files and JSON output from each run locally so you can reproduce the results.

## Metrics and decision

- The baseline uses the frozen scoring code. Variant A, shown as `unscaled_lexical` in the report, changes only the lexical multiplier, from `1.8` to `1.0`, and keeps the same cap. Both methods rank by rounded fit score, use referrals only as a tiebreaker, and use `job_id` as the final tiebreaker.
- `ndcg10` uses a gain of `2^relevance - 1`. It is undefined when no job has a positive relevance grade. `precision5` and `precision10` divide by 5 and 10, respectively, even when there are fewer results. Only grade 2 counts as a hit. Ranking metrics include all eligible jobs, without a fit cutoff.
- `threshold` counts alerts at the default 40% fit cutoff. `matched_volume` takes the top jobs from each ranking using the number of baseline alerts at 40% for that profile. Both report total alerts, irrelevant alerts (grade 0), and relevant alerts (grade 2). The irrelevant alert rate is `null` when there are no alerts. The overall rate pools alerts across profiles, and the overall ranking metrics give each profile equal weight.
- On the holdout, consider switching only if Variant A improves nDCG@10 by at least 0.03, does not lower Precision@5, does not increase the irrelevant alert rate at 40%, and finds at least as many grade 2 jobs at matched volume. Even if all criteria pass, check each profile. If a few postings account for most of the gain, expand the pilot before changing production. Do not treat calibration results as confirmation.

## Scoring checks and future rounds

For the specific synthetic résumé text `Senior Support Engineer troubleshooting customer workflows`, the job title `Senior Support Engineer` and requirement `Strong customer empathy and workflow documentation` give a baseline lexical score of about 0.5095 and a fit score of 39.8%. The demo's `support_sre` profile intentionally uses different text. When both Python and SQL requirements are met, the requirements component is 47.5%; fixing the lexical score at 0.40 gives a fit score of 45.2%. With the binary requirement cutoff, four years of Kubernetes for a five-year minimum, unspecified duration, and a missing skill all score zero on the requirements component.

Minimum scores, fallback scoring, partial credit, and historical inverse document frequency (IDF) are possible future experiments, not options in this evaluator. If testing IDF, freeze a reference collection from before the holdout period. Check whether identical inputs give stable results separately from changes caused by updating that collection. Do not present radar score percentiles as job market percentiles.

# AI Job Radar offline matching pilot

Keep the current scoring method unless a blind holdout evaluation shows that the alternative ranks alerts better. The fit score helps prioritize jobs. It does not predict whether an applicant tracking system will approve an application. The ranking pilot runs offline without modifying production or sending alerts. The optional title-snapshot exporter is the only command below that makes listing requests.

## Replay title scope on a fixed snapshot

From the repository root, using the existing project environment:

```bash
python -B -m matching_evaluation.replay_titles \
  --snapshot matching_evaluation/demo_title_snapshot.json \
  --profile matching_evaluation/demo_title_profile.json \
  --proposed-titles matching_evaluation/demo_proposed_titles.json
```

This separate, read-only CLI uses the current production filters, scoring, and posting identity, not the frozen ranking-pilot baseline. It compares two title lists against the same postings and timestamp. It does not collect postings, publish the profile, send alerts, or update seen-job state. Use it as a standalone process because it loads the runtime profile into process-local configuration.

The proposed titles file is a JSON list or an object containing `target_titles`. The snapshot contains an ISO `captured_at` timestamp with a time zone and `postings` objects in collector format, with `published_dt` stored as an ISO timestamp or `null`. The profile loader uses `sanitized_resume.md` next to the profile if present. Keep real inputs and output outside the public repository. An aggregate audit report is not a snapshot.

The output lists postings that started or stopped receiving a score and the reason each was excluded in the other run. It isolates the title filter, not changes to upstream searches that also use the title list. The synthetic demo cannot measure gain on live data.

### Capture and review a live sample locally

From the repository root, with the project environment active, choose a private output directory outside the checkout. The capture is optional and makes network requests to the built-in public boards and feeds only. It does not use your résumé or profile values in listing requests. LinkedIn, Gupy, and Workday are excluded; their absence and any partial collection are not evidence of an empty catalog. Existing request and pagination limits still apply.

```bash
umask 077
python -B -m matching_evaluation.export_title_snapshot \
  --capture --profile /private/path/user_profile.json --output /private/path/snapshot.json
python -B -m matching_evaluation.replay_titles \
  --snapshot /private/path/snapshot.json --profile /private/path/user_profile.json \
  --proposed-titles /private/path/proposed_titles.json \
  --blind-review /private/path/review.csv > /private/path/report.json
```

Use new output filenames. The exporter and blind review sheet refuse to overwrite existing files; shell redirection for the technical report does not. The snapshot includes the capture time and per-source coverage, and does not update runtime state or send alerts. Keep all real inputs and outputs local.

Give reviewers only `review.csv`, not `report.json`. The sheet mixes all newly scored postings with a reproducible sample of other postings below the threshold and does not show scores, score bands, or group membership. Inspect the postings and freeze one label per `posting_key` before opening the technical report. If fewer controls are available than the sampling quotas, the sheet contains fewer rows. This capture is not a full monitor run and does not measure changes to upstream searches.

## Compare SmartRecruiters cards with public posting details

After capturing a local snapshot, opt in explicitly to the [SmartRecruiters Posting API](https://developers.smartrecruiters.com/docs/endpoints) detail pilot. Run from the repository root with the usual dependencies installed:

```bash
PYTHONPATH=. python3.12 -B matching_evaluation/smartrecruiters_pilot.py \
  --enrich --snapshot /private/path/snapshot.json --profile /private/path/user_profile.json
```

Only posting IDs and board slugs from configured SmartRecruiters boards are sent to the provider. The local profile and résumé are used only for the paired comparison, and the JSON report goes to stdout. This does not update the snapshot, seen history, or alerts. It is not a full collection or a measurement of new alert volume.

The pilot makes at most 15 sequential detail requests with a 60-second request budget, no redirects and no retries. It preserves results already gathered and stops on HTTP 401, 403, 422, 429, or 999. Up to five slots are reserved for technical titles outside the configured scope. These titles are reported for manual review and do not receive fit scores. Unknown regions are permitted in the initial sample; the normal filters still determine eligibility afterward.

The paired report counts descriptions of at least 250 characters, locations updated, passes gained after enrichment, and crossings of your configured fit cutoff. These are sample counts, not relevance labels. Use fresh snapshots across runs and count each posting only once across runs before interpreting gains. Review the recovered postings manually before enabling enrichment in the monitor.

## Read exported LinkedIn alerts offline

Export only job-alert messages you choose to review as local `.eml` files. From the repository root:

```bash
python3.12 -B matching_evaluation/read_linkedin_alerts.py uploads/alert-1.eml uploads/alert-2.eml
```

The reader accepts HTTPS LinkedIn job paths under `/jobs/view/` and `/comm/jobs/view/`, deduplicates by posting ID,
and rebuilds links without query parameters or fragments. A title is included only when the visible label is usable.
Redirect wrappers and plain-text-only messages are not read as job leads.
No mailbox permissions, requests, image loads, provider credentials, scores, or alert delivery are involved. The tool
accepts files up to 5 MiB each. Treat the results as leads, not confirmed or currently active job listings.
Keep exported emails and any results local. The default output is JSON printed to the terminal;
if you redirect it, use the ignored `linkedin_alert_leads.json` filename.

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

### Track collection and reposts

Copy [`collection_template.csv`](collection_template.csv) to `collection.csv` and keep the completed sheet local. This sheet is for auditing collection, not an evaluator input. Keep the existing `jobs.csv` schema and use the same `job_id` and `company_group` in both files for retained postings.

- Before labeling, record a cutoff date. Use ISO 8601 dates in UTC and set `date_basis` to `published` when the original publication date is verified, or `collected` if only the collection date is known. Leave an unknown `published_at` blank. Keep jobs dated on or before the cutoff in `calibration` and later jobs with verified publication dates in `holdout`.
- Record the original posting ID or stable application URL when available. Put suspected reposts in the same group, verify them manually, and retain only one eligible version of an original posting. Use `notes` to record uncertainty or exclusions. Do not move postings to the wrong side of the date cutoff to fill a split quota.
- Keep each `company_group` in one split. If two versions or the same company cross splits, exclude the conflicting rows from one split. Report unique postings and the number of profiles separately; profile and posting pairs are not independent observations.

## Labeling rubric and reviewer disagreement

Judge each fictional profile and job posting pair from the candidate's perspective. Do not view radar scores, extracted skills, rankings, or alert decisions while labeling.

### 1. Decide eligibility

- Set `eligible=0` and leave `relevance` blank if the posting explicitly conflicts with a mandatory profile constraint, such as location, remote status, or a disclosed salary below the minimum. Record the evidence in `reason`.
- Set `eligible=1` if no mandatory exclusion applies under the pilot's rules. Agree in advance on how to handle undisclosed pay, unspecified work hours, and other missing information. Missing information is not proof of a conflict.

### 2. Label each eligible pair

| Label | Meaning | Decision rule |
| --- | --- | --- |
| `2` | Worth an immediate alert | The posting provides enough evidence that the role and core requirements fit the profile. The candidate would seriously consider applying now. |
| `1` | Worth a weekly digest | The role is plausible, but a material gap or uncertainty makes it unsuitable for an immediate alert. |
| `0` | Not worth recommending | The role's core work or a central requirement is incompatible with the profile, or the posting does not provide enough evidence to justify recommending it. |

- **Experience duration:** A skill listed without a duration can satisfy a skill requirement that does not specify years. It is not evidence that an explicit minimum is met. If the role is otherwise plausible, record a near-miss. If the posting clearly makes the unmet requirement non-negotiable, use `0`.
- **Related technologies:** Do not treat AWS and GCP, or Python and Java, as interchangeable. Treat an alternative as meeting a requirement only if the posting accepts it. Otherwise, a strong match on the rest of the role may still warrant `1`.
- **Sparse postings:** Do not assign `2` based on a title alone. A credible role summary can justify `1`; a vague title without supporting detail does not.
- **Example:** A backend profile with two years of Docker experience is a near-miss if the posting asks for three years of Docker and the rest of the role fits. Do not apply that Docker minimum if the posting asks for three years of general backend experience instead.

### 3. Resolve disagreements before looking at scores

1. Copy [`reviewer_labels_template.csv`](reviewer_labels_template.csv) to a separate local file for each reviewer, such as `reviewer_a_labels.csv`. Use a pseudonymous `reviewer_id` such as `reviewer_a`, not a name or email. Enter one row per profile and job pair. Keep these completed files local and retain the original independent decisions and reasons.
2. Resolve disagreements about eligibility before comparing relevance labels. For a one-point relevance disagreement, prefer the lower label if the evidence remains ambiguous. Record the reason for the final choice.
3. For a `2` versus `0` disagreement, review the posting and the profile together. Record which requirement or interpretation decided the label.
4. Copy the final decisions into `labels.csv` using [`labels_template.csv`](labels_template.csv). Do not include `reviewer_id` in that file. Freeze the final labels before opening the scores, and do not revise a label just because a ranking result looks unexpected.

## Metrics and decision

- The baseline uses the frozen scoring code. Variant A, shown as `unscaled_lexical` in the report, changes only the lexical multiplier, from `1.8` to `1.0`, and keeps the same cap. Both methods rank by rounded fit score, use referrals only as a tiebreaker, and use `job_id` as the final tiebreaker.
- `ndcg10` uses a gain of `2^relevance - 1`. It is undefined when no job has a positive relevance grade. `precision5` and `precision10` divide by 5 and 10, respectively, even when there are fewer results. Only grade 2 counts as a hit. Ranking metrics include all eligible jobs, without a fit cutoff.
- `threshold` counts alerts at the default 40% fit cutoff. `matched_volume` takes the top jobs from each ranking using the number of baseline alerts at 40% for that profile. Both report total alerts, irrelevant alerts (grade 0), and relevant alerts (grade 2). The irrelevant alert rate is `null` when there are no alerts. The overall rate pools alerts across profiles, and the overall ranking metrics give each profile equal weight.
- On the holdout, consider switching only if Variant A improves nDCG@10 by at least 0.03, does not lower Precision@5, does not increase the irrelevant alert rate at 40%, and finds at least as many grade 2 jobs at matched volume. Even if all criteria pass, check each profile. If a few postings account for most of the gain, expand the pilot before changing production. Do not treat calibration results as confirmation.

## Validate the pilot sheets before opening scores

After collecting postings and reconciling labels, run the read-only preflight with the last calibration date and one `--reviewer` argument per independent sheet:

```bash
python3.12 -B check_pilot_sheets.py --jobs jobs.csv --labels labels.csv \
  --collection collection.csv --reviewer reviewer_a_labels.csv \
  --reviewer reviewer_b_labels.csv --cutoff 2026-01-31
```

Use UTC dates in `YYYY-MM-DD` form. Holdout postings must have a verified original publication date after the cutoff. Without a verified publication date, include a posting only in calibration and only if it was collected by the cutoff. Keep later collection-only postings outside the primary evaluation.

The report checks that the collection sheet matches the jobs sheet and that the final labels and every supplied reviewer sheet cover all profile and job pairs. It exits with status `1` when it finds validation errors. It reports pairwise eligibility disagreements, raw relevance agreement among jointly eligible pairs, and `2` versus `0` cases. No jointly eligible pairs means agreement is undefined (`null`). Review possible reposts and shared production identities manually; they are warnings, not automatic exclusions. The script does not score postings or rewrite sheets.

## Tie-break and company sensitivity diagnostics

After freezing labels and the evaluation rules, add `--diagnostics` to the evaluator command. For example:

```bash
python3.12 -B evaluate.py --jobs demo_jobs.csv --labels demo_labels.csv --split calibration --diagnostics
```

- `production_order` is the primary analysis in this mode. It sorts by rounded fit score, referral count, and the production SHA-256 job hash (all descending). Identical hashes use ascending `job_id` as a deterministic fallback. This reproduces the ranking key, not production collection or deduplication.
- `job_id_order` uses the kit's usual ascending `job_id` as the final tiebreaker. In both reports, `boundary_ties` shows whether equal rounded fit and referral counts cross the top 5, top 10, or matched-volume cutoffs, with adjacent job IDs and the tied group size. The fixed 40% threshold includes every job with the same qualifying score regardless of rank.
- `company_sensitivity` reruns both scoring modes using production order after removing the company group with the most distinct postings eligible for at least one profile in that split. Equal company counts are resolved by ascending normalized group name. The baseline alert volume is recalculated on the reduced pool.
- Treat a change in the gate decision across runs or an `insufficient_data` decision as inconclusive. The diagnostic flags these cases with `inconclusive: true`. The standard output is unchanged when `--diagnostics` is omitted.

## Scoring checks and future rounds

For the specific synthetic résumé text `Senior Support Engineer troubleshooting customer workflows`, the job title `Senior Support Engineer` and requirement `Strong customer empathy and workflow documentation` give a baseline lexical score of about 0.5095 and a fit score of 39.8%. The demo's `support_sre` profile intentionally uses different text. When both Python and SQL requirements are met, the requirements component is 47.5%; fixing the lexical score at 0.40 gives a fit score of 45.2%. With the binary requirement cutoff, four years of Kubernetes for a five-year minimum, unspecified duration, and a missing skill all score zero on the requirements component.

Minimum scores, fallback scoring, partial credit, and historical inverse document frequency (IDF) are possible future experiments, not options in this evaluator. If testing IDF, freeze a reference collection from before the holdout period. Check whether identical inputs give stable results separately from changes caused by updating that collection. Do not present radar score percentiles as job market percentiles.

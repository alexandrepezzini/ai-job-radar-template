# Big Tech & WAF-Gated Career Portals — Hybrid Alert Setup

AI Job Radar prioritizes verified, unauthenticated public ATS JSON APIs and Schema.org `JobPosting` pages without bypassing CAPTCHAs, bot challenges, or Terms of Service. Because several major tech employers rely on client-side SPAs or aggressive WAF/rate limits (`403`/`429`), this project combines two complementary channels:

## 1. Direct Unauthenticated Public Feeds (Automatic Daily Batches)
These companies expose public, unauthenticated JSON or sitemap feeds included in `state/company_catalog.json` via `ats_adapters.py`:

| Provider / Company | Adapter | Feed / Endpoint Pattern |
| :--- | :--- | :--- |
| **Amazon** | `amazon_jobs` | `https://www.amazon.jobs/en/search.json` (scoped automatically to your `target_region`) |
| **Atlassian** | `atlassian_careers` | `https://www.atlassian.com/endpoint/careers/listings` |
| **CrowdStrike / Zendesk / Kyndryl / Palo Alto Networks** | `workday` | Scoped Workday CXS endpoints (`WORKDAY_HOSTS`) |
| **Cloudflare / Datadog / GitLab / Stripe / Grafana / Okta / Snowflake / Snyk / Vanta / Thoughtworks / Trustly** | `greenhouse` / `ashby` / `lever` | Structured ATS JSON APIs verified `HTTP 200 & jobs > 0` |
| **Deel / Sigma Software / IT Consulting & Outsourcing Firms** | `deel_careers` / `sigma_sitemap` / `smartrecruiters` / `workable` / `inhire` / `recruitee` | Verified live public feeds in `state/company_catalog.json` |

## 2. WAF / SPA Career Portals — Recommended LinkedIn Job Alerts
For employers whose own career sites gate automated requests behind authentication, strict TLS/WAF fingerprinting, or dynamic JavaScript apps (**Google**, **Meta**, **Apple**, **Microsoft**, **Netflix**), you can configure daily LinkedIn Job Alerts (`100% Remote` filter `f_WT=2`) pointing to your dedicated alert mailbox (see [SECURITY.md](../SECURITY.md)):

- **Google (Remote):**
  `https://www.linkedin.com/jobs/search/?keywords=(%22Support%20Engineer%22%20OR%20%22Solutions%20Consultant%22%20OR%20%22Security%20Engineer%22)%20AND%20Google&f_WT=2`
- **Meta (Remote):**
  `https://www.linkedin.com/jobs/search/?keywords=(%22Support%20Engineer%22%20OR%20%22Solutions%20Engineer%22%20OR%20%22Security%20Engineer%22)%20AND%20Meta&f_WT=2`
- **Apple (Remote):**
  `https://www.linkedin.com/jobs/search/?keywords=(%22Support%22%20OR%20%22Security%22%20OR%20%22Solutions%22)%20AND%20Apple&f_WT=2`
- **Microsoft (Remote):**
  `https://www.linkedin.com/jobs/search/?keywords=(%22Support%20Engineer%22%20OR%20%22Security%22%20OR%20%22Incident%20Response%22)%20AND%20Microsoft&f_WT=2`
- **Netflix (Remote):**
  `https://www.linkedin.com/jobs/search/?keywords=(%22Support%22%20OR%20%22Security%22%20OR%20%22Systems%22)%20AND%20Netflix&f_WT=2`

Replace or append `&location=<Your%20Country%20or%20Region>` (for example, `Brazil`, `United%20States`, `European%20Union`, `Latin%20America`) to match your configured `target_region`.

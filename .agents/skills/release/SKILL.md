---
name: release
description: Load when preparing, approving, tagging, publishing, or rolling back an AI Job Radar release.
---

# Release

## Prepare the candidate

- Choose a [SemVer](https://semver.org/) version against the latest published tag. Use a patch for compatible fixes, a minor for compatible features, and a major for incompatible changes. Document any migration or upgrade action.
- Review `CHANGELOG.md` against the release diff using [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) categories. Confirm the release notes, README, and SECURITY support status agree on the version, publication status, and UTC release date at publication.
- Verify SPDX identifiers and license notices. Project-authored material uses `MIT` for v3.1.0. Compare repository, manifest, and published notices and preserve upstream license and attribution terms for vendored assets.
- Verify documented Gemini model IDs, structured-output support, and fallback guidance against current official Google Gemini documentation. Record the verification date and preserve explicit consent requirements.
- Run the [repository gate](../../../AGENTS.md#working-commands) on the candidate. Review required GitHub check results. Manually exercise affected browser flows with synthetic data. Check keyboard order, visible and unobscured focus, 375 px reflow, language parity, and loading and error feedback. Record the actual coverage and remaining limitations.
- Verify the previous published tag and the rollback path. Identify how to revert the release changes through a PR or restore a last-known-good version in a private deployment. Check state-format compatibility, backups for necessary state, and how to verify recovery. Keep published tags immutable.

## G3 human publication gate

Present the proposed version, merged commit SHA, CI and manual verification, changelog and license review, model-doc check, and rollback plan to the release owner. Obtain explicit human approval for that version and SHA before tagging or publishing. Record the approval with the release evidence. A merged PR or passing CI does not grant publication approval.

## After merge and G3 approval

Fast-forward local `main`, confirm the approved SHA is on `origin/main`, and verify that the tag does not already exist locally or remotely. Tag the approved SHA explicitly:

```bash
git tag -a "v${version}" "$approved_sha" -m "Release v${version}"
git push origin "refs/tags/v${version}"
gh release create "v${version}" --verify-tag --title "v${version}" --notes-file "$release_notes"
```

Set `version` to the approved SemVer value without the `v` prefix. Set `approved_sha` to the approved merged commit and `release_notes` to the reviewed notes file. Verify the public tag, target SHA, notes, and release status. If publishing fails, reconcile the existing tag and release state before retrying. For a defect after publication, follow the rollback plan and publish a corrective release.

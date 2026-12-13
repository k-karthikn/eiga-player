# Build and Release Flow Hardening Plan (eiga-player)

> Saved from analysis on 2026-12-07. Use this as a reviewable checklist and rationale for stabilizing CI/build/release.
>
> **Implementation status (2026-12-07):** Option 2 (auto-bump on `main`) was
> chosen. The monolith is split into `ci.yml`, `verify.yml`,
> `build-binaries.yml` and `release.yml`. Version resolution moved to
> `scripts/next_version.py`; release assets are built with their final names and
> get a `SHA256SUMS` file; PyPI no longer uses `skip-existing`.
>
> **Update (2026-12-13):** the embedded webview was removed from eiga-player.
> Embed pages now go to the system browser and playback uses mpv/VLC/a generic
> player. The Linux bundle guard therefore *forbids* GTK/WebKitGTK instead of
> requiring it: the build fails if `gi_typelibs/`, `libwebkit2gtk` or
> `libgtk-3` show up in the archive.

## 1) Observed project state (from repo inspection)

### Repository / CI shape
- Python app packaged as a PyInstaller one-file binary on **Linux (`ubuntu-latest`)** and **Windows (`windows-latest`)**, plus Python wheel/sdist published to PyPI.
- Pre-change primary CI file: `.github/workflows/build.yml` (single workflow doing orchestration end-to-end; now split — see status above).
- Local build scripts: `build.sh`, `build.ps1`.
- PyInstaller spec: `eiga-player.spec`.
- Supporting scripts under `scripts/`: `set_version.py`, `check_bundle_modules.py`, `check_docs.py`, `check_vendored_sync.py`, `check_package_version.py`, `check_sdist.py`, `check_windows_bundle.py`.

### Recent commit themes (why failures were frequent)
Recent history shows repeated fixes around:
- Git tag/release reuse and orphan-tag cases
- Windows bundle check quoting/indentation and execution via `uv run`
- Artifact naming/rename and release asset handling
- Vendored sync path behavior on Windows
- PyInstaller archive viewer invocation differences
- General “fix release workflow action versions / tag reuse” churn

This pattern is consistent with a **complex, stateful pipeline** (especially version bump + tagging + pushing + building + releasing in one flow) plus **cross-OS sharp edges**.

---

## 2) Root causes of repeated build/release failures

### A. Monolithic workflow (`build.yml`) doing too much
`build.yml` currently combines:
- Version resolution from `pyproject.toml`
- Latest release lookup via `gh`, semver bump logic, retry loop to avoid existing tags/releases
- Optional `scripts/set_version.py` mutation
- Git identity setup, commit creation, tag creation, push tag to origin
- Matrix builds (Linux/Windows)
- Verification steps (tests, lint, compile, several checks)
- Binary verification (version, `--_yt-dlp`, bundle/TLS/libtorrent/typelib/UPX checks)
- Artifact upload/download/rename
- GitHub Release creation
- PyPI build + checks + publish

**Risk:** many independent failure modes in one workflow make root-cause debugging slow and re-runs risky.

### B. In-CI repository mutation (commit/tag/push) is fragile
On non-tag, non-PR pushes to main, the workflow may:
- compute a new version
- write files (`pyproject.toml`, `src/eiga_player/__init__.py`, `uv.lock` via `set_version.py`)
- commit and push a tag

Failure drivers include:
- branch protection rules / insufficient permissions in some contexts
- rejected pushes, race conditions, or remote tag state drift
- “tag exists but release missing” / orphaned tag situations
- tag pushes can trigger other runs in confusing ways

### C. Ref/checkout complexity
Downstream jobs check out `needs.prepare.outputs.ref` (can be a tag like `vX.Y.Z` or a commit SHA). This is reasonable but increases failure surface when tag creation/push steps behave unexpectedly.

### D. Cross-OS shell/tooling edge cases
- Steps mix PowerShell/Bash patterns; some Windows steps run in `shell: bash`, which has caused quoting/indentation issues historically.
- Bundle inspection uses `uv run pyi-archive_viewer ...` and custom scripts; sensitive to paths, newlines, CRLF, and tool output differences.

### E. Artifact handoff is brittle
Build uploads artifacts like `eiga-player-${VERSION}-${TARGET}`; release downloads by pattern, merges, then renames to fixed names:
- `dist/eiga-player-${VERSION}-linux-x86_64`
- `dist/eiga-player-${VERSION}-windows-x86_64.exe`

Any mismatch in upload paths/names or unexpected extra files causes release failures.

### F. Verification duplicated across matrix jobs
`Verify` runs on both Linux and Windows (tests, compileall, ruff, `check_bundle_modules.py`, `check_docs.py`, `check_vendored_sync.py`). These are often platform-independent; duplication increases time and multiplies failure points.

### G. Release/publish gating tied to fragile flags
`release_exists` and conditions like `needs.prepare.outputs.release_exists == 'false'` drive release/PyPI steps. Combined with tag/release reconciliation logic, pipelines can end in ambiguous states (“built but not published”, repeated attempts, manual cleanup needed).

### H. Heavy checks late in pipeline
Binary/package checks (bundle contents, TLS/libtorrent/typelib presence, Windows UPX constraint checks, version smoke checks, sdist install checks) run after long build steps. Good coverage, but failures appear late and are harder to attribute without staged separation.

---

## 3) Guiding principles for the new flow

1. **Separate responsibilities** into workflows/jobs with clear inputs/outputs.
2. **Prefer immutable, tag-driven releases** over mutating git history in CI on every main push.
3. **Compute once, build once, publish once** where possible (avoid redoing the same verification unnecessarily).
4. **Make artifact contracts explicit** (names, paths, checksums) between build and release.
5. **Fail fast with clear logs** and keep steps idempotent where safe.
6. **Keep scripts as the source of truth** for parsing/logic that is error-prone in shell.

---

## 4) Target workflow structure (recommended)

> Goal: split the large `build.yml` into focused workflow files.

### Suggested files
- `.github/workflows/ci.yml` (or `verify.yml`)
  - **Triggers:** `pull_request` (pushes to `main` are verified inside `release.yml` before tagging)
  - **Purpose:** fast, platform-independent verification
  - **Steps (typical):**
    - checkout
    - setup Python (`.python-version`) + `astral-sh/setup-uv`
    - `uv sync --locked`
    - `uv run python -m unittest discover -s tests -v`
    - `uv run python -m compileall -q src`
    - `uv run python -m ruff check src tests scripts`
    - `uv run python scripts/check_bundle_modules.py`
    - `uv run python scripts/check_docs.py`
    - `uv run python scripts/check_vendored_sync.py`
  - **No tagging, no releases, no PyPI publish.**

- `.github/workflows/build-binaries.yml` (reusable or directly triggered)
  - **Triggers:** `workflow_call` (preferred) and/or `workflow_dispatch`, and/or tag pushes via orchestrator
  - **Inputs (via `workflow_call`):** `ref` (commit SHA or tag), `version` (resolved), `upload_artifacts` (bool)
  - **Matrix:** `linux-x86_64`, `windows-x86_64`
  - **Steps (typical):**
    - checkout `ref`
    - setup Python + uv
    - Linux deps install (build tooling only; no WebKit/Gtk)
    - `uv sync --locked`
    - (Optional) minimal smoke verify if not already done in CI; prefer “verify in `ci.yml` for PR/main, build in release path”
    - `uv run pyinstaller --clean --noconfirm eiga-player.spec`
    - Binary checks:
      - `--version` equals expected
      - `--_yt-dlp --version` smoke
      - bundle/TLS/libtorrent/UPX checks (existing scripts/logic)
    - Upload artifacts with **stable names**:
      - `eiga-player-<VERSION>-linux-x86_64`
      - `eiga-player-<VERSION>-windows-x86_64.exe`

- `.github/workflows/release.yml`
  - **Triggers:** `push` tags matching `v*`, `push` to `main` (auto-bump), and `workflow_dispatch`
  - **Purpose:** verify, resolve/bump the version and tag it, then build, publish the GitHub Release and PyPI
  - **Jobs (conceptual):**
    1. Resolve `version` from tag (`vX.Y.Z` -> `X.Y.Z`)
    2. Call/build binaries for that `ref` (tag)
    3. Download artifacts, validate presence, (optional) generate checksums
    4. Create/update GitHub Release for `tag_name: v<version>` with assets
    5. Publish to PyPI (job depends on successful release)

- `.github/workflows/publish-pypi.yml` (optional split)
  - Can be a separate workflow triggered by `workflow_run` after `release.yml`, or simply a job in `release.yml`.
  - **Steps:** checkout tagged ref, build wheel/sdist (`uv build`), verify package version, `check_sdist.py`, upload dist artifacts, publish via OIDC.

### Alternative: manual release orchestrator
If you want controlled releases:
- `workflow_dispatch` input: `version` (or “bump type”)
- A job creates and pushes tag `v<version>` in a **single, controlled place** (with clear permissions/audit)
- Tag push triggers `release.yml`

This avoids in-CI mutation on normal pushes to `main`.

---

## 5) Versioning and tagging strategy (choose one)

### Option 1 (recommended): Tag-driven only
- Developers/publishers create/push tag `vX.Y.Z` (or use a manual dispatch workflow that only creates the tag).
- CI never commits/tags/pushes from build jobs on `main`.
- **Pros:** simplest, least race-prone, clearest audit trail.
- **Cons:** requires a deliberate release step.

### Option 2: Auto-bump on `main` (if you must keep it)
If retained, isolate into a dedicated workflow/job with:
- deterministic version computation (small Python script instead of fragile shell parsing where possible)
- idempotency checks (tag/release existence) with capped retries and clear failure messages
- no mixing with build matrix except by producing a tag/ref that a separate workflow consumes
- explicit handling of “tag exists but release missing” (policy: fail and require cleanup, or a controlled repair path)
- remove dead logic (e.g., `skip` output that is never used)

**Recommendation:** move to Option 1 unless there is a strong need for fully automatic publishing on every merge to `main`.

---

## 6) Build job hardening details

- **Checkout:** always checkout the exact `ref` intended for release (tag or approved SHA).
- **Dependencies:** keep `uv sync --locked`; fail fast if lock is out of date.
- **OS deps (Linux):** keep the explicit `apt-get` list; consider caching only if it meaningfully speeds up and doesn’t add flakiness.
- **PyInstaller:** `uv run pyinstaller --clean --noconfirm eiga-player.spec`
- **Binary verification (keep, but stage clearly):**
  - `./dist/eiga-player(--.exe) --version` == expected
  - `--_yt-dlp --version` smoke test
  - Linux: verify bundled libs via `pyi-archive_viewer` checks (require TLS/libssl/libcrypto and libtorrent; forbid GTK/WebKitGTK typelibs)
  - Windows: verify `python*.dll` not UPX-compressed via `scripts/check_windows_bundle.py`, plus key DLL presence checks
- **Artifacts:**
  - Upload the final release-ready filenames (or rename in one explicit step) to avoid fragile download+rename logic.
  - Consider generating `SHA256SUMS` for release assets.

---

## 7) Release job hardening details

- Validate artifacts exist in `dist/` before renaming/uploading.
- Use deterministic asset names:
  - `eiga-player-<VERSION>-linux-x86_64`
  - `eiga-player-<VERSION>-windows-x86_64.exe`
- `softprops/action-gh-release`:
  - `tag_name: v<VERSION>` (must exist on remote for tag-driven flow)
  - generate release notes (optional)
  - upload the two assets (plus checksums if added)
- Idempotency policy (document explicitly):
  - If release exists: either **fail fast** with guidance, or **update assets** in a controlled way. Avoid half-applied states.
- Permissions: `contents: write` only where needed.

---

## 8) PyPI publish hardening details

- Build from the exact tagged/ref commit.
- Keep checks:
  - `uv build`
  - `uv run python scripts/check_package_version.py` (with `EXPECTED_VERSION`)
  - `uv run python scripts/check_sdist.py`
- Prefer **no `skip-existing: true`** once flow is stable; fail if version already exists (prevents silent mistakes).
- Use OIDC trusted publishing with `environment: pypi`.
- Upload built distributions as workflow artifacts for traceability.

---

## 9) Suggested incremental migration plan (do step-by-step)

1. **Document & agree on strategy** (this file) — confirm Option 1 (tag-driven) vs Option 2 (auto-bump).
2. **Extract `ci.yml`**: move PR/main verification out of `build.yml` (fast feedback, no release side effects).
3. **Create `build-binaries.yml` (reusable)**: matrix build + binary checks + artifact upload with stable names.
4. **Switch to tag-driven releases**:
   - Add `release.yml` triggered by `v*` tags that calls the reusable build workflow (or runs build), then creates release + publishes PyPI.
   - Stop auto-commit/tag/push in the old workflow (or delete/disable that behavior).
5. **Simplify artifact flow**: produce final asset names directly in build artifacts to remove rename fragility.
6. **Harden release idempotency**: explicit behavior if release already exists; add checksums.
7. **Harden PyPI publish**: remove `skip-existing` once stable; keep strict version checks.
8. **(Optional) Add a manual release dispatcher**: one workflow to create/push the tag safely, then tag triggers `release.yml`.
9. **Clean up `build.yml`**: either remove it or reduce it to a thin orchestrator calling reusable workflows; avoid keeping a 300+ line monolith.
10. **Validate with a dry run**: test on a pre-release tag (e.g., `vX.Y.Z-rc1`) in a safe environment before relying on it.

---

## 10) Quick checklist (copy/paste)

- [x] Decide: tag-driven releases vs auto-bump-on-main (chose auto-bump on `main`)
- [x] Create `ci.yml` for PR verify only (main is verified by `release.yml`)
- [x] Create `build-binaries.yml` reusable workflow (matrix + binary checks + stable artifacts)
- [x] Create `release.yml` on `v*` tags (build → release → PyPI)
- [x] Remove or isolate in-CI commit/tag/push logic
- [x] Make artifact naming deterministic end-to-end
- [x] Add release asset checksums (optional but recommended)
- [x] Define release idempotency policy (fail vs update)
- [x] Remove PyPI `skip-existing` after confidence is high
- [x] Delete/split the old monolithic `build.yml`
- [ ] Test with a `-rc` tag and verify all artifacts + PyPI metadata

---

## 11) Notes specific to this repo (do not forget)

- Keep Windows rule: **do not UPX-compress `python*.dll`** (Wine breakage). Current spec/scripts enforce intent; keep checks in CI.
- Keep Linux bundled requirements explicit (TLS: `libssl/libcrypto`, `libtorrent`) and keep the inverse guard: no GTK/WebKitGTK typelibs. The current combined check step in `build-binaries.yml` encodes both.
- `scripts/set_version.py` updates `pyproject.toml`, `src/eiga_player/__init__.py`, `uv.lock`. Any automated versioning flow must keep all three consistent (and `check_docs.py`/version checks depend on this).
- `check_vendored_sync.py`, `check_docs.py`, `check_bundle_modules.py` are guardrails—keep them in `ci.yml` (and optionally re-run selectively in release builds only if necessary).

---

## 12) One-time repository settings to update

These are outside the repository files and must be checked before relying on the new pipeline:

- **PyPI trusted publisher:** change the workflow filename from `build.yml` to `release.yml` (environment `pypi`). OIDC publishing will fail until this matches.
- **GitHub environment `pypi`:** allow deployments from `main` (auto-bump path) and from `v*` tags (manual/tag releases).
- **Branch protection / rulesets:** replace old required-check names from the `Build` workflow with the new `CI` / `Release` job names.
- **Tag rulesets:** ensure `refs/tags/v*` pushes are allowed for `GITHUB_TOKEN`; otherwise the auto-bump step cannot publish its tag.
- The first push to `main` after merging will immediately release the next patch version. Use a non-`main` branch plus a manual `v*-rc` tag if a dry run is preferred.

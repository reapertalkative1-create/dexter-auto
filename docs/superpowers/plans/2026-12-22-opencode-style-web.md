# OpenCode-style web redesign — plan

Spec: `docs/superpowers/specs/2026-12-22-opencode-style-web-design.md`

1. Decode `cloudflare/dashboard.mjs` (PAGE, CSS) into working copies; keep
   INIT and UI byte-identical.
2. Rewrite the Worker CSS with OpenCode tokens, mono typography, 2-3px radii,
   compact sidebar/header/hero, dashed-free borders, u447 toggle kept.
3. Rewrite the Worker PAGE markup: compact hero (drop the `_`), overview
   (metrics, shortcuts, refresh strip; drop the duplicate panel), operations
   centre in `.support-row` pairs, settings grid, compact dialog markup.
   Keep every id, every tested fragment and every link.
4. Rewrite the panel `<style>` block in `login/control/DEXTER-SESSION.html`
   with the same tokens and densities; no markup or script changes.
5. Pack `dashboard.mjs`, then run:
   - `node --test cloudflare/worker.test.mjs cloudflare/settings.test.mjs cloudflare/invite.test.mjs`
   - `python -m unittest discover -s tests`
   - `tests/check_web.py`
   - `tests/check_layout.py`
   - `tests/check_browser.py`
   - throwaway Chrome screenshots of all six pages (dark + light) and review.
6. Commit, push, wait for the EXE workflow, deploy the Worker with wrangler,
   verify live `/` and `/app.js`, download/verify/install `DEXTER.exe`, restart
   `--background`, verify `/health` and a live panel load.

# Claude Code notes

- Always read `DESIGN.md` before creating or editing any UI.
- For UI work, use the project skills in `.claude/skills/`: `frontend-design` (plan the token system and critique it before writing CSS/JSX) and `no-slop-ui` (review against banned patterns before finishing).
- Check UI changes visually: run the backend and `npm run dev` in `frontend/`, then take Playwright screenshots at desktop (1440px) and iPad (1180px landscape, 820px portrait) widths and fix spacing, contrast and clipping before opening a PR.
- Market is NSE cash in INR. No live broker orders until the Kite adapter is wired behind the risk gate.

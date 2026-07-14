# Publish TradingProject to GitHub

Target repository:

```text
https://github.com/VickySeharawat/TradingProject.git
```

The ready-to-push package contains a newly initialized Git repository with a clean single-root history. It does not carry the earlier repository history that contained the old credential example.

## Push

Open a terminal in the extracted `TradingProject` folder and verify:

```bash
git status
git remote -v
git log --oneline -1
```

Then push:

```bash
git push -u origin main
```

GitHub will request authentication through your local Git credential manager or browser. Do not put passwords, access tokens, or broker credentials into files, terminal screenshots, or chat messages.

If the remote repository already contains an unwanted generated commit, inspect it before replacing anything. For an intentionally empty/new target that only contains a GitHub-generated README, publication may require reconciling or replacing that initial history. Never force-push without confirming that no work needs to be preserved.

## Clone after publication

```bash
git clone https://github.com/VickySeharawat/TradingProject.git
cd TradingProject
```

## Post-publication checks

- Confirm GitHub Actions passes.
- Enable branch protection for `main`.
- Enable secret scanning and push protection where available.
- Keep real credentials outside the repository.
- Keep live execution disabled.

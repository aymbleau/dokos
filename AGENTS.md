# Agent instructions for Dokos

Dokos is a fork of ERPNext. Dodock is a fork of Frappe. Both live on GitLab:

- Dokos: <https://gitlab.com/dokos/dokos> (fork of `frappe/erpnext`)
- Dodock: <https://gitlab.com/dokos/dodock> (fork of `frappe/frappe`)
- Other Dokos apps: <https://gitlab.com/dokos>

Dokos follows the upstream Frappe rules. Read them first:

- [frappe/frappe AGENTS.md](https://github.com/frappe/frappe/blob/develop/AGENTS.md): how to work on a change.
- [frappe/frappe code_review.md](https://github.com/frappe/frappe/blob/develop/code_review.md): what the reviewer checks.

This file adds the Dokos rules. When a rule here conflicts with the upstream files, this file wins. The upstream rules about GitHub, Mergify and the vouched-users list do not apply to Dokos.

## Why Dokos has extra rules

A bot ports upstream Frappe and ERPNext pull requests onto the forks every day. Its branches are called `ft-pr-<number>`. A port can silently overwrite a Dokos change. The rules below let the maintainers see and keep Dokos changes.

## Branches

1. Fork the project on GitLab.
2. Create your branch from the latest `develop` of the Dokos project, not from `frappe/erpnext` or `frappe/frappe`.
3. Target `develop` with the merge request. Never target `v5`: it is the release branch.
4. Keep only your own commits on the branch. Rebase on `develop`. Do not merge another branch into it.

To get the fix into a released version, write it in the description. Maintainers add the backport label:

- `backport-v5-fix`: a bug fix for the current stable version.
- `backport-v5-dev`: a change for the next minor version.

External contributors cannot set labels. Write the label you want in the description.

## Mark every change to inherited code

A file that also exists in `frappe/erpnext` or `frappe/frappe` is inherited code. This includes the `banking/` front end. Mark every line you add or change in such a file with `@dokos`:

- Python: `# @dokos` at the end of the line, or `# @dokos: <reason>` above a block.
- JavaScript and TypeScript: `// @dokos` or `// @dokos: <reason>`.
- JSX: `{/* @dokos: <reason> */}`.
- Vue templates and HTML: `<!-- @dokos: <reason> -->`.

Do not mark code in modules or apps that exist only in Dokos.

The marker is the one comment that may describe a change. The upstream rule against narrating comments applies to everything else.

## Commits and merge requests

- Use [Conventional Commits](https://www.conventionalcommits.org/) for the title and every commit: `fix(scope): ...`, `feat(scope): ...`, `refactor:`, `test:`, `perf:`, `chore:`.
- One fix or one feature per merge request.
- Write the description so a reviewer understands it in twenty seconds:

```
<one line: what was broken, as a user sees it>

- <what changed, as a user sees it>
- <how you tested it: steps or the test you ran, or "not run">
- Backport: <backport-v5-fix | backport-v5-dev | none>

Closes #<issue>
```

- Add a before and after screenshot for every UI change.
- Write the description in French or in English.

## Public repositories

All Dokos repositories are public. Never put customer data in a commit, a merge request, an issue, a code comment or a test:

- site names and domains,
- company, supplier and client names,
- people, addresses, SIREN, SIRET and VAT numbers,
- document IDs from a real site.

Use invented names in tests and examples. Write "a customer site" in descriptions.

## Version differences

- Production sites run the `v5` branch. `develop` is the next major version.
- `frappe.__version__` returns the Dodock version (5.x or 6.x), not the Frappe version (16 or 17). Use `frappe.utils.get_frappe_version()` to compare with Frappe versions.
- The `es-button` and `es-badge` classes, `frappe.ui.Dropdown` and `frappe.ui.button` exist only on `develop`. Do not use them in a fix that must go to `v5`.

## Before you open the merge request

1. Run `pre-commit run --files <changed files>`.
2. Run `bench --site <site> run-tests --module <module>` for the code you touched.
3. Run `git diff develop` and read every line. Remove debug code and unrelated files.
4. Run `git diff develop | grep '^+' | grep -c '@dokos'` and compare the count with your changes to inherited files.
5. Check the title, the commits and the description against this file.

## Documentation

A new feature (`feat:`) gets a documentation page on <https://doc.dokos.io>, in French. Maintainers add the `Autodoc` label to start the documentation. Say in the description if the feature needs a manual page.

The Dokos code conventions are also on doc.dokos.io: [Conventions de code](https://doc.dokos.io/dodock/contribuer/conventions-code).

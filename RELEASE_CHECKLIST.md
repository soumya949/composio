# Release Checklist

- Run `py -m ruff check .`
- Run `py -m pytest`
- Validate `.env` loading with local credentials.
- Run a real read-only Composio tool execution.
- Confirm OpenBox dashboard receives session, tool, and output events.
- Review `CHANGELOG.md`.
- Confirm `.env` and generated caches are not included in the package.
- Build package with `py -m build`.

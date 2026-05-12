# Skills (Markdown Dual-File Format)

Each skill is split into two Markdown files with frontmatter:

- `definitions/flows/<skill>.skill.flow.md`
- `definitions/tool_lists/<skill>.skill.tools.md`

## Why split

- Flow file defines task intent, recommended ReAct steps, validation rules, and termination conditions.
- Tool-list file defines static `allowlist` permissions and optional tool set.
- Frontmatter is machine-readable; Markdown body is human-readable documentation.

This keeps process logic separate from tool exposure and makes permission review easier.

## Current permission model

- Static allowlist only.
- No dynamic capability grant in current stage.

## Validation

From project root:

```powershell
python -m skills.validate_skills
```

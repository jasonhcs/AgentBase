# Meditate Audit & Review Checklist

Used by `meditate` (either in a read-only subagent or directly in the current session).

## Auditor Pass

Inputs: vault snapshot file(s) from `snapshot.sh`, plus current repository for verification.

1. Parse `=== path ===` headers to map all notes and `[[wikilinks]]`.
2. Verify referenced files, modules, flags, and commands against the actual codebase.
3. Categorize findings:
   - **Outdated**: References code, tools, or patterns that no longer exist or changed.
   - **Redundant**: Duplicates another note, `AGENTS.md`, or a `pstack/skills/principle-*` skill.
   - **Low-value**: Fails the test: *"Would an agent reliably get this wrong without this note, AND does it recur or cause real damage?"*
   - **Verbose**: Over ~50 lines or can be said in half the words.
   - **Orphaned**: Exists on disk but not linked from `index.md` or any other note.

## Reviewer Pass

1. **Connections**: Propose missing `[[wikilinks]]` between notes covering related subsystems.
2. **Promotion**: Identify lessons duplicated across `projects/Web` and `projects/CodingAgent` that belong in `shared/`.
3. **Contradictions**: Flag notes that conflict with each other or with project `AGENTS.md`.
4. **Structural Encoding**: Flag notes that should instead be a lint rule, test assertion, or helper script.

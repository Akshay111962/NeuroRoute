# Development workflow

Use this sequence for each numbered task.

**Inspect → Plan → Implement → Test → Debug → Retest → Review → Document → Commit → Push**

1. **Inspect** the existing tree, contracts, configuration, dependencies, and tests. Identify what can be reused.
2. **Plan** the smallest scoped change and list observable acceptance criteria.
3. **Implement** through the normal application and package entry points. Preserve existing behavior outside the task.
4. **Test** the affected behavior with isolated fixtures. Capture the command and outcome.
5. **Debug** each failure by locating its cause in the implementation, contract, test, or environment.
6. **Retest** failed cases, then run the complete backend suite. Record the actual counts and any failures or skipped work.
7. **Review** the changes, module dependencies, environment settings, secret handling, and scope against the request.
8. **Document** the outcome, verification evidence, limitations, and next proposed task. Update the prompt log and implementation status. Update the [public README](../README.md) when setup, configuration, routes, architecture, or feature status changes.
9. **Commit** only reviewed task files on the requested branch. Check staged paths, secrets, and private documents.
10. **Push** when authorized and verify the remote branch points to the local commit. Preserve history and leave merging to the maintainer.

Use **Planned** for scoped future work, **In progress** for active work, **Implemented but unverified** for code awaiting checks, **Verified** for behavior supported by executed checks, and **Blocked** when a named prerequisite prevents progress. Record that prerequisite and the work affected. Mark a task verified only against its own acceptance criteria.

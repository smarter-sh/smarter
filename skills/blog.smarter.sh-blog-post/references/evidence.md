# Gathering evidence for a post about Smarter

Research is for understanding the subject and for checking claims. Most of what
you find stays in your notes: `smarter-writing`, "Choose the details", decides
what reaches the page. Keep the notes in a scratchpad file, with each number
beside the command that produced it.

1. **Commit bodies.** `git log -1 --format='%H%n%an%n%ad%n%n%B' --date=iso <sha>`
   and `git show --shortstat --format= <sha>`. Smarter's commit bodies explain
   what was wrong, what changed, how it was tested and what was left undone.
   They are the raw material for the story.
2. **Timelines.** Commit times (`--date=iso`) put a story in order and bound
   how long the work took. When sessions overlap, the commits don't say how
   time was split between them. Say so if the post depends on it, and never invent a split.
3. **Growth over time.** To show a pattern spreading, count it at each release
   tag, not just today:

   ```bash
   for ref in $(git tag --sort=creatordate | grep -E '^v0\.[0-9]+\.0$') HEAD; do
     printf '%s %s %s\n' "$ref" "$(git log -1 --format=%ad --date=short "$ref")" \
       "$(git grep -c 'dict\[str, Any\]' "$ref" -- 'smarter/smarter/*.py' | awk -F: '{s+=$NF} END {print s+0}')"
   done
   ```

   `git log -S'<text>' --format='%h %ad %an %s' --date=short` finds the
   commits that added or removed it. `git grep -c` counts lines, not
   occurrences, so say "lines that contain".

4. **Attribution.** Agent commits appear as `Claude`, `Claude Code (...)` or
   `Claude Opus ...`, and some agent work was committed under the user's name.
   Treat author counts as a floor for the agent, and say so in the post.
5. **Code samples** come from the repository, trimmed, with their path. Never
   write one from memory.
6. **Links.** Docs pages
   (`https://docs.smarter.sh/<path>.html`, from the `.rst` under
   `docs/source/`), ADRs, skills and source files on GitHub
   (`https://github.com/smarter-sh/smarter/tree/main/...`), commits
   (`https://github.com/smarter-sh/smarter/commit/<sha>`), and external
   projects at first mention.
7. **The user's own experience.** Only the user knows what they knew, decided
   or forgot. Use what they told you, in their words, and don't add feelings
   or memories they didn't describe.

## Back-of-the-envelope arithmetic

When a post estimates productivity, show the inputs, the formula and the
result, and check it a second way. The baselines published in the example
post are:

| Measure                                            | Value                       |
| -------------------------------------------------- | --------------------------- |
| The author's long-run pace, all lines (code, docs) | about 4,000 lines a week    |
| The author's long-run pace, source code            | about 1,500 lines a week    |
| Claude Code's pace during the 8-day roadmap sprint | about 25 times the author's |
| A working week, for converting hours to weeks      | 40 hours                    |

- By time: agent hours × 25 = equivalent human hours; ÷ 40 = weeks.
- By lines: count insertions with `git show --numstat`, excluding generated
  files (JSON Schema, lockfiles, migrations), then divide by the weekly pace.
- When the two disagree, report both and explain why. Line counts undercount
  refactors, where each changed line is a decision.

// A line that names people or an issue and explains nothing, e.g. "Co-authored-by: ..." or "Fixes #12".
const TRAILER = /^(co-authored-by|signed-off-by|reviewed-by):/i;
const ISSUE_REFERENCE = /^(close[sd]?|fix(e[sd])?|resolve[sd]?|refs?):?\s+\S*#\d+\.?$/i;

/*
 * The rule body-required: the message explains the change, in at least one line below its header.
 *
 * It reads the message's own lines, because commitlint's parser counts everything from a line such as
 * "Fixes #12. The log showed the value." onwards as the footer, so that its rule body-empty rejects
 * messages that have a body.
 */
function bodyRequired(parsed) {
  const [, ...lines] = (parsed.raw || "").trim().split("\n");
  const explanation = lines
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"))
    .filter((line) => !TRAILER.test(line) && !ISSUE_REFERENCE.test(line));
  return [explanation.length > 0, "body must explain what changed and why, below a blank line"];
}

const Configuration = {
  /*
   * Resolve and load @commitlint/config-conventional from node_modules.
   * Referenced packages must be installed
   */
  extends: ["@commitlint/config-conventional", "@commitlint/config-angular"],
  /*
   * The parser of the conventional commits that semantic-release reads comes with
   * @commitlint/config-conventional. (conventional-changelog-atom, which this file
   * previously named, parses Atom's emoji commit headers, and is not installed.)
   */
  /*
   * Resolve and load @commitlint/format from node_modules.
   * Referenced package must be installed
   */
  formatter: "@commitlint/format",
  // Adds the rule body-required, above, to commitlint's own.
  plugins: [{ rules: { "body-required": bodyRequired } }],
  /*
   * Any rules defined here will override rules from @commitlint/config-conventional
   */
  rules: {
    // Every message names the part of Smarter that it changes, and explains the change. The history is
    // what people and AI coding agents read to learn why the code is the way it is.
    "scope-empty": [2, "never"],
    "body-required": [2, "always"],
    // Smarter's commit messages have one paragraph, or bullet list, per line (one git commit -m
    // per paragraph), so their body and footer lines are longer than config-conventional's 100.
    "body-max-line-length": [0, "always"],
    "footer-max-line-length": [0, "always"],
    // config-angular's types, plus chore, which Smarter uses for housekeeping and releases.
    "type-enum": [
      2,
      "always",
      ["build", "chore", "ci", "docs", "feat", "fix", "perf", "refactor", "revert", "style", "test"],
    ],
  },
  /*
   * Array of functions that return true if commitlint should ignore the given message.
   * Given array is merged with predefined functions, which consist of matchers like:
   *
   * - 'Merge pull request', 'Merge X into Y' or 'Merge branch X'
   * - 'Revert X'
   * - 'v1.2.3' (ie semver matcher)
   * - 'Automatic merge X' or 'Auto-merged X into Y'
   *
   * To see full list, check https://github.com/conventional-changelog/commitlint/blob/master/%40commitlint/is-ignored/src/defaults.ts.
   * To disable those ignores and run rules always, set `defaultIgnores: false` as shown below.
   */
  /*
  ignores: [(commit) => commit === ''],
   * Whether commitlint uses the default ignore rules, see the description above.
   */
  defaultIgnores: true,
  /*
   * Custom URL to show upon failure
   */
  helpUrl: "https://github.com/conventional-changelog/commitlint/#what-is-commitlint",
  /*
   * Custom prompt configs
   */
  prompt: {
    messages: {},
    questions: {
      type: {
        description: "please input type:",
      },
    },
  },
};

module.exports = Configuration;

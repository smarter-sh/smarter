// semantic-release, run by the release job of .github/workflows/build.yml.
//
// It reads the conventional commits since the last tag, tags the commit
// v<version>, and publishes a GitHub release. alpha and beta make prereleases,
// e.g. v1.0.23-alpha.1; main, next, next-major and the maintenance branches
// (1.x, 1.2.x) make releases. (The workflow passes its own list of branches,
// which overrides the one below.)
//
// Only a release branch commits release files. On main (and on next,
// next-major and the maintenance branches, which release on channels of their
// own) semantic-release updates changelogs/CHANGELOG.md and commits it, as
// chore(release): <version>, before it tags. A prerelease from alpha or beta
// commits nothing: it tags the pushed commit as it is. (The other assets below
// hold a 9999 placeholder; the image, the Helm chart and the deployment take
// the version from the tag, through git describe and
// scripts/bump_version.py --cicd.) If alpha also committed the release files,
// each release on main and each prerelease on alpha would change the same
// lines, and every pull request from alpha to main would conflict on them.
// After a release, the workflow merges main back into alpha and beta with a
// plain merge, which can't conflict on these files either, since they never
// change them.
const { execSync } = require("node:child_process");

const PRERELEASE_BRANCHES = ["beta", "alpha"];

/**
 * The branch being released: the workflow's ref, or the checkout's branch, e.g. for a local dry run.
 */
function currentBranch() {
  if (process.env.GITHUB_REF_NAME) {
    return process.env.GITHUB_REF_NAME;
  }
  return execSync("git rev-parse --abbrev-ref HEAD").toString().trim();
}

const commitsReleaseFiles = !PRERELEASE_BRANCHES.includes(currentBranch());

/**
 * Keeps only the first paragraph of each release note, e.g. of a BREAKING CHANGE footer.
 *
 * The commit parser makes a note of everything from its keyword to the end of the
 * commit message. In a squash merge, whose body holds every squashed commit's
 * message, one footer took in 330 KB, and the release failed: git commit got the
 * notes as one argument, over Linux's limit of 128 KiB, and a GitHub release body
 * holds at most 125,000 characters. A note's first paragraph is the note itself.
 */
function firstParagraphOfEachNote(context) {
  for (const group of context.noteGroups || []) {
    for (const note of group.notes) {
      note.text = note.text.split(/\n\s*\n/)[0].trim();
    }
  }
  return context;
}

const changelog = [
  "@semantic-release/changelog",
  {
    changelogFile: "changelogs/CHANGELOG.md",
    changelogTitle: `# Change Log\n\nAll notable changes to this project will be documented in this file.\n\nThe format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).\n\n`,
  },
];
const commit = [
  "@semantic-release/git",
  {
    assets: [
      "changelogs/CHANGELOG.md",
      ".github/actions/deploy/action.yml",
      "helm/charts/smarter/values.yaml",
      "helm/charts/smarter/Chart.yaml",
      "helm/charts/smarter/README.md",
      "smarter/smarter/__version__.py",
      "smarter/requirements/**/*",
      "pyproject.toml",
      "Dockerfile",
    ],
    // No CI skip tag: this commit can become the head of alpha (the merge-back
    // fast-forwards alpha when it has nothing new), and so of the pull request
    // from alpha to main, and GitHub would then start no Tests for it, so its
    // required checks would never report. Its own push starts Build again,
    // which finds nothing to release and builds nothing.
    message: "chore(release): ${nextRelease.version}\n\n${nextRelease.notes}",
  },
];

module.exports = {
  branches: ["main", "next", ...PRERELEASE_BRANCHES.map((name) => ({ name, prerelease: true }))],
  dryRun: false,
  plugins: [
    [
      "@semantic-release/commit-analyzer",
      {
        preset: "conventionalcommits",
        releaseRules: [
          // Smarter stays on version 1: a commit marked as a breaking change makes a minor release.
          { breaking: true, release: "minor" },
          { type: "docs", release: false },
          { type: "test", release: false },
          { type: "style", release: false },
          { type: "refactor", release: false },
        ],
        parserOpts: {
          noteKeywords: ["BREAKING CHANGE", "BREAKING CHANGES"],
        },
      },
    ],
    [
      "@semantic-release/release-notes-generator",
      {
        preset: "conventionalcommits",
        presetConfig: {
          types: [
            { type: "feat", section: "Features", hidden: false },
            { type: "fix", section: "Bug Fixes", hidden: false },
            { type: "refactor", section: "Refactoring", hidden: false },
            { type: "perf", section: "Performance", hidden: false },
          ],
        },
        writerOpts: {
          finalizeContext: firstParagraphOfEachNote,
        },
      },
    ],
    ...(commitsReleaseFiles ? [changelog] : []),
    "@semantic-release/github",
    ...(commitsReleaseFiles ? [commit] : []),
  ],
};

CI/CD
=====

The Smarter Project's pipeline tests every pull request, and releases Smarter when one is merged into
main. It runs on `GitHub Actions <https://docs.github.com/en/actions>`__, in four workflows in
`.github/workflows/ <https://github.com/smarter-sh/smarter/tree/main/.github/workflows/>`__, each starting
the next when it succeeds. It releases one Docker image and one Helm chart for every installation, and
deploys nothing: installing a release is each operator's job, described in
:doc:`/smarter-platform/system-administration/operations/automated-deployments`.

.. list-table::
   :header-rows: 1
   :widths: 20 25 55

   * - Workflow
     - When
     - What
   * - `Tests <https://github.com/smarter-sh/smarter/tree/main/.github/workflows/test.yml>`_
     - Every pull request to main, before the merge
     - The Python suite, as eight shards on eight runners, and the chart's and scripts' tests. These are
       main's required status checks.
   * - `Build <https://github.com/smarter-sh/smarter/tree/main/.github/workflows/build.yml>`_
     - Every merge into main
     - semantic-release (version, changelog, tag, GitHub release), then the release's Docker image, to
       Docker Hub, and its Helm chart, to GHCR, both signed with cosign. It then tells smarter-deploy
       about the release, and merges main back into the development branches, with a plain merge that
       fails on a conflict, for a person to resolve.
   * - `Publish <https://github.com/smarter-sh/smarter/tree/main/.github/workflows/publish.yml>`_
     - When Build succeeds on main
     - The release's documentation, to docs.smarter.sh.

A merge whose commits call for no release, such as one of only documentation or refactoring commits,
builds nothing. Every workflow can also be started by hand from the Actions tab, for a given tag. On the
development branches (alpha, beta, next), Build only makes prereleases.

Only main commits release files: its release commit, ``chore(release): <version>``, updates the
changelog. A prerelease from alpha or beta tags the pushed commit as it is, and commits nothing
(``release.config.js`` leaves out the changelog and git plugins there). So alpha never changes the
lines that main's release commits change, and neither the merge back into alpha nor the next pull
request from alpha to main can conflict on them. A conflict in either is a conflict in the code.

The repository also holds the deploy action, ``.github/actions/deploy``, that installs a release. It
runs nothing here: smarter-deploy checks out this repository at a release's tag and runs that
release's copy, because the action must match that release's Helm chart. A change to the chart's values
is a change to the action, in the same commit.

See :doc:`build` for the image, :doc:`test` for the test suite, :doc:`/smarter-framework/guides/semantic-versioning`
for how a commit becomes a version, and :doc:`ADR-014 </adr/014-ci-cd>` for why the pipeline is built
this way.

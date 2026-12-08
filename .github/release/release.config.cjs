// main publishes stable releases, alpha publishes X.Y.Z-alpha.N prereleases.
// The changelog is written on main only, so merging alpha does not conflict on it.
const stable = process.env.GITHUB_REF_NAME !== "alpha";

// Must match the top of CHANGELOG.md exactly, or the heading gets duplicated.
const changelogTitle =
  "# Changelog\n\nReleases follow [Semantic Versioning](https://semver.org/) and are generated from [Conventional Commits](https://www.conventionalcommits.org/).";

module.exports = {
  branches: ["main", { name: "alpha", prerelease: true }],
  tagFormat: "v${version}",
  plugins: [
    "@semantic-release/commit-analyzer",
    "@semantic-release/release-notes-generator",
    ...(stable ? [["@semantic-release/changelog", { changelogTitle }]] : []),
    // Claude Code only sees an update when plugin.json carries a new version.
    ["@semantic-release/exec", { prepareCmd: "python3 .github/release/set_version.py ${nextRelease.version}" }],
    [
      "@semantic-release/git",
      {
        assets: [".claude-plugin/plugin.json", "CHANGELOG.md"],
        message: "chore(release): ${nextRelease.version} [skip ci]\n\n${nextRelease.notes}",
      },
    ],
    // No comments or labels on issues, so the job needs no access to them.
    ["@semantic-release/github", { successCommentCondition: false, failCommentCondition: false, releasedLabels: false }],
  ],
};

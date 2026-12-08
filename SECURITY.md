# Security

Manifests select executable programs. Run only manifests and binaries you trust. Use a separate OS account or container for untrusted code. A temporary working directory does not confine a child process. Use synthetic fixtures for reports you intend to share.

The Python package has no runtime dependencies. Development tools are pinned in `uv.lock`. Review lockfile and GitHub Action updates, including upstream advisories, before adoption. CI uses read-only repository access. Report vulnerabilities through GitHub private vulnerability reporting when enabled. Keep sensitive reproductions out of public issues.

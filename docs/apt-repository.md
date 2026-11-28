# MintPower APT repository

Target platform is 64-bit Linux Mint 22.3 Cinnamon, using the Ubuntu Noble package base. GitHub Pages can host the static archive over HTTPS. Distribute the public key separately from the private signing key and reference it with the source's `Signed-By` field.

The archive should contain only packages distributed by MintPower. The Debian package declares dependencies separately so APT can resolve them from the distribution's configured repositories.

## Maintainer workflow

1. Keep a dedicated, passphrase-protected signing keyring locally. Keep a protected backup of the signing key and revocation certificate. Record the full public fingerprint in the installation instructions when publishing. The signing key stays out of Git and CI.
2. Check out the verified release tag and run `./packaging/build-deb`. To publish an existing release, use its verified GitHub release asset.
3. Run `GNUPGHOME=/path/to/private/keyring ./packaging/build-apt-repo NEW_DIRECTORY FULL_FINGERPRINT path/to/mintpower.deb`. Include verified older packages as additional arguments if those versions should remain available. The script writes signed `InRelease`, package indices, and the public key.
4. Inspect the staging tree before publishing. Publish the contents to a dedicated GitHub Pages branch, including `.nojekyll`. Confirm that the hosted `dists/noble/InRelease` verifies against the independently recorded public fingerprint and that APT can retrieve `mintpower` by name.
5. Rebuild and re-sign the archive at least every 90 days, even when the package version itself is unchanged. Never reuse a version for different package bytes. For rollback, republish the previously verified archive while its metadata is valid, or rebuild it with the previous package and fresh signatures. APT does not downgrade already installed packages automatically.

From a development checkout, run `./tests/check-apt-repo` to build a disposable archive, verify that APT downloads MintPower by package name, and check that an unrelated signing key is rejected. It uses a private temporary APT configuration and does not modify the system's package sources.

## References

- [Debian apt-secure manual](https://manpages.debian.org/unstable/apt/apt-secure.8.en.html)
- [GitHub Pages publishing source](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

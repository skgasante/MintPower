# Install MintPower from its APT repository

These commands target Linux Mint 22.3 Cinnamon on 64-bit Intel or AMD systems. The full global shortcut and capture integration uses X11. The archive is hosted on GitHub Pages and signed by the MintPower maintainer.

## Add the repository once

Install the tools used to fetch and inspect the public key if needed.

```sh
sudo apt install curl gnupg
```

Download the archive key and compare its full fingerprint before installing it. If the check fails, this command leaves the system keyring untouched.

```sh
(
  set -eu
  work=$(mktemp -d)
  trap 'find "$work" -depth -delete' EXIT
  key="$work/mintpower-archive-keyring.gpg"
  curl -fsSL https://skgasante.github.io/MintPower/mintpower-archive-keyring.gpg -o "$key"
  fingerprint=$(gpg --homedir "$work" --no-keyring --show-keys --with-colons "$key" | awk -F: '$1 == "fpr" {print $10}')
  if [ "$fingerprint" != '67F8ADEB47286EBDEBCBDC492326945AB861F60A' ]; then
    printf 'MintPower archive key fingerprint mismatch.\n' >&2
    exit 1
  fi
  sudo install -D -m 644 "$key" /etc/apt/keyrings/mintpower-archive-keyring.gpg
)
```

Create the source and restrict it to the MintPower package.

```sh
sudo tee /etc/apt/sources.list.d/mintpower.sources >/dev/null <<'EOF_SOURCE'
Types: deb
URIs: https://skgasante.github.io/MintPower/
Suites: noble
Components: main
Architectures: amd64
Signed-By: /etc/apt/keyrings/mintpower-archive-keyring.gpg
EOF_SOURCE

sudo tee /etc/apt/preferences.d/mintpower >/dev/null <<'EOF_PIN'
Package: mintpower
Pin: origin "skgasante.github.io"
Pin-Priority: 500

Package: *
Pin: origin "skgasante.github.io"
Pin-Priority: -1
EOF_PIN

sudo apt update
sudo apt install mintpower
apt-cache policy mintpower
```

Open **MintPower** from the Cinnamon menu. From version 0.5.5, available shortcuts are registered automatically on the first launch or next Cinnamon X11 sign-in. See the [keyboard profile guide](../README.md#keyboard-profile) for default bindings and undo instructions. Future releases are available through APT when they are published to this archive. Use `apt-cache policy mintpower` to check the version the archive currently offers. If GitHub has a newer version, follow the [direct package instructions](../README.md#option-1--install-the-latest-release).

## Remove the package and repository

Run `mintpower uninstall` as your regular user to restore MintPower's desktop integration, then remove the package and source files.

```sh
sudo apt remove mintpower
sudo rm /etc/apt/sources.list.d/mintpower.sources \
        /etc/apt/preferences.d/mintpower \
        /etc/apt/keyrings/mintpower-archive-keyring.gpg
sudo apt update
```

[Direct Debian package downloads](https://github.com/skgasante/MintPower/releases) are also available.

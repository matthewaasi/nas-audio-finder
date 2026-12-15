# Matt's Audio Scout v2.5.1

- The Unraid template now points to the versioned image on GitHub Container Registry.
- Audio quality scans report failed and incomplete decodes as analysis errors.
- Lossy bitrate tiers use audio packets, so embedded artwork and tags have no effect.
- Short, quiet or narrow-band recordings can receive an inconclusive spectral verdict.
- Rescans refresh older bit-depth metadata, and saved scan history displays legacy warnings with the correct colors.

## Install or upgrade on Unraid

For a new installation, import `unraid-template.xml`. To upgrade an existing
container, set **Repository** to `ghcr.io/matthewaasi/nas-audio-finder:2.5.1`
and apply the change with the existing music and appdata mappings.

To install from the archive, download `nas-audio-finder-v2.5.1-amd64.tar` and load it:

```sh
docker load -i /mnt/user/appdata/nas-audio-finder-v2.5.1-amd64.tar
```

Set **Repository** to the local tag `nas-audio-finder:2.5.1` for an archive
installation. After upgrading, run a scan with **Analyze audio quality verdicts**
enabled to refresh cached verdicts.

# Matt's Audio Scout v2.5.2

- Damaged embedded artwork no longer causes image decoder errors to fail audio checks.
- Health and quality checks compare decoded audio with the declared stream duration
  to catch truncated tracks, including MP3s that end on a complete frame.
- Lossy tiers use the same rounded kbps value shown in the verdict.
- Inconclusive spectral results retain available bit depth, crest factor, clipping
  and stereo correlation measurements in the web UI and CSV.

## Install or upgrade on Unraid

For a new installation, import `unraid-template.xml`. To upgrade an existing
container, set **Repository** to `ghcr.io/matthewaasi/nas-audio-finder:2.5.2`
and apply the change with the existing music and appdata mappings.

For an archive installation, download `nas-audio-finder-v2.5.2-amd64.tar` and load it.

```sh
docker load -i /mnt/user/appdata/nas-audio-finder-v2.5.2-amd64.tar
```

Set **Repository** to the local tag `nas-audio-finder:2.5.2` for an archive
installation. After upgrading, run a scan with **Analyze audio quality verdicts**
enabled to refresh cached verdicts.

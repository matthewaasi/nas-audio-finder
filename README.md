# Matt's Audio Scout

<img src="docs/assets/icon.png" alt="Matt's Audio Scout icon" width="160">

Self-hosted audio metadata search and library cleanup for **Unraid and Docker**.
Scan files directly on the NAS, inspect matches in a web GUI, and quarantine
unwanted files with a restore option. No cloud service and no audio playback.

## M4A to FLAC

Open **M4A to FLAC** to recursively find M4A files containing a single FLAC
stream. Review and select ready files, then confirm extraction. `Track.m4a`
becomes `Track.flac` in the same directory, without re-encoding. Full decoded
SHA256 audio verification must succeed before the M4A original is deleted.
AAC/ALAC, multiple audio streams, symlinks, quarantine, config, changed sources,
and existing FLAC destinations are skipped or refused. Originals survive failures.
Text metadata, file mode and modification time are preserved; artwork is not copied.
The filesystem must support same-directory hard links for exclusive publication.
Extraction has separate results and cancellation and does not use search filters,
presets or schedules. Library operations wait while it runs. Rescan after restart;
extraction results are held in memory and interrupted jobs never resume automatically.
Scanning and extraction use four workers by default. Results show 100 files per
page, and **Select all ready files** selects across all pages.
See [the extraction guide](docs/OPERATIONS.md#m4a-to-flac-extraction).

## v2.0.0: library management

| Feature | Behavior |
| --- | --- |
| Quarantine and restore | Move selected files out of the library; restore to the original path without overwriting existing files |
| Optional retention cleanup | Automatically purge expired quarantine items only after you explicitly enable and acknowledge the policy |
| Saved presets | Save date, duration, format, metadata, health and duplicate-analysis settings |
| Persistent results and history | Reopen previous results, restore partial checkpoints after a restart, retain the most recent 30 scans by default |
| Scheduled scans | One daily UTC scan using a saved preset; never automatically deletes or quarantines scan results |
| Audio health | Identify unreadable/no-audio files, zero duration, optional low lossy bitrate and optional full-decode errors |
| Metadata filters | Artist, album, codec, bitrate, sample rate and file size |
| Duplicates | SHA256 exact-file groups and optional perceptual acoustic candidates across formats |

Existing recursive searches, format checkboxes, date and duration filters,
adjustable readers, cancellation, sorting, pagination, CSV export, and confirmed
permanent deletion remain available. Supported extensions: M4A, MP3, FLAC, WAV,
AAC, OGG, Opus, AIFF/AIF, WMA, and APE. Default filter: seven days, 25–35 seconds.

## v2.5.0: audio quality verdicts

The optional **Analyze audio quality verdicts** scan decodes every sample of
matching files and measures the frequency spectrum, cutoff cliffs, dynamic
range, clipping and stereo correlation. Each file receives a quality verdict —
True High-Resolution, Standard Quality (CD), or one of four lossy bitrate tiers
judged by true average bitrate — or a warning verdict (Upsampled/Transcoded,
Lossy Transcode, Hi-Res Not Confirmed) when the container may promise more than
the audio delivers. Bit depth and clipping are verified; evidence appears in
the web UI and CSV, with caching, presets, and scan-history support. This is
heuristic screening and cannot prove the original source.
See [the operations guide](docs/OPERATIONS.md#audio-quality-analysis).

## v2.2.0: folder context for authenticity warnings

Flagged tracks now call out how many other matching files in the same folder
completed spectral screening with no suspicious cutoff. An isolated warning
notes that a false positive is more plausible, especially for a shared source.
Mixed folders are identified separately. Peer results remain inconclusive, not
verified lossless. Context appears after a completed, error-free scan and in CSV.
Rescan after upgrading: v2.1.0 history is preserved but has no folder context.

## v2.1.0: lossless authenticity screening

The optional **Check lossless authenticity** scan flags recognized lossy codecs,
suspected lossy-to-lossless transcodes, and possible upsampling. Results include
evidence in the web UI and CSV, with caching, presets, and scan-history support.
This is heuristic screening and cannot prove the original source was lossless.
See [the operations guide](docs/OPERATIONS.md#audio-quality-analysis).
Download the v2.5.0 release assets below, or build from source. Existing v2.0.0 images do not include this feature.

## Download and install on Unraid

[Download v2.5.0](https://github.com/matthewaasi/nas-audio-finder/releases/tag/v2.5.0)
and get **`nas-audio-finder-v2.5.0-amd64.tar`** plus **`unraid-template.xml`**.
The prebuilt image targets Linux x86-64. No local image build is required.

1. Copy both files to your Unraid appdata share.
2. In the Unraid terminal:

   ```sh
   docker load -i /mnt/user/appdata/nas-audio-finder-v2.5.0-amd64.tar
   mkdir -p /boot/config/plugins/dockerMan/templates-user
   cp /mnt/user/appdata/unraid-template.xml /boot/config/plugins/dockerMan/templates-user/my-nas-audio-finder.xml
   ```

3. Open **Docker → Add Container**, select **nas-audio-finder**, and verify:

   | Setting | Host example | Container |
   | --- | --- | --- |
   | Repository | `matthewaasi/nas-audio-finder:2.5.0`, Registry URL `https://ghcr.io` | Pulled from GitHub Container Registry |
   | Web port | `8099` | `8080/TCP` |
   | Music library | `/mnt/user/media/Music` — change to your actual local folder | `/music`, read/write for file actions |
   | Appdata | `/mnt/user/appdata/nas-audio-finder` | `/config`, read/write |
   | Permissions | PUID `99`, PGID `100` by default | Change if your library uses different permissions |

4. Apply and open `http://YOUR-UNRAID-IP:8099`.

Use local Unraid folders, not an SMB mount back to the NAS. Release images are
published to the GitHub Container Registry at
`ghcr.io/matthewaasi/nas-audio-finder`, so Unraid can pull them directly.

### Upgrade from earlier versions

Stop the container and back up its `/config` directory. Pull the new version
tag from GHCR (or load the release archive), set the existing template's
Repository to the new version tag, and recreate the container with the same
music/appdata mappings. A restart alone does not
replace the image. SQLite tables are added without removing the v1 duration
cache; the first v2 scan rereads metadata to populate richer fields. Library
files are not changed by upgrading or scanning.

Quarantine defaults to `/music/.nas-audio-finder-quarantine` and is excluded
from scanning. No new volume mapping is necessary. Keep both `/config` and the
quarantine files to preserve restore information. For a separate quarantine
volume, map a dedicated writable folder and set `QUARANTINE_ROOT` to that mount;
do not change the root while it contains quarantined files.

## Safety and analysis scope

- Quarantine is the primary action. Restore never overwrites an existing path.
- Permanent delete and quarantine purge require confirmation. **They cannot be undone.**
  Container-local deletion may bypass SMB recycle-bin plugins.
- Automatic quarantine cleanup is **disabled by default** and requires explicit
  acknowledgement. Once enabled, it also applies to already quarantined files.
- Schedules only scan. They never act on matches. Retention cleanup is a separate,
  explicitly enabled policy for files you already quarantined.
- Size, timestamp, device and inode checks refuse changed files. Symlinks are
  skipped. Avoid other applications moving/replacing files during file actions;
  path-based checks cannot eliminate every filesystem race.
- SHA256 means identical file bytes, including tags. Acoustic grouping is
  approximate, uses up to the first 120 seconds, skips silence/featureless
  signatures, and compares bounded near-duration candidates. False positives
  and missed matches are possible. Review every candidate; nothing is deleted
  automatically because it is marked a duplicate.
- Hashing/full decoding read entire files; acoustic analysis decodes up to 120
  seconds. All are opt-in and can increase CPU, disk traffic and scan time.
- Duplicate groups cover the **matching results of that scan**. Use all dates,
  broad durations and chosen formats to check a wider library.

## Usage

See [Operations guide](docs/OPERATIONS.md) for presets, history, UTC scheduling,
quarantine management, health statuses, persistence, permissions, and tuning.
[CHANGELOG.md](CHANGELOG.md) covers every release.

| Release | Description |
| --- | --- |
| [v2.2.0](https://github.com/matthewaasi/nas-audio-finder/releases/tag/v2.2.0) | Folder context for authenticity warnings, peer counts and false-positive guidance |
| [v2.1.0](https://github.com/matthewaasi/nas-audio-finder/releases/tag/v2.1.0) | Lossless authenticity screening, evidence and cached results |
| [v2.0.0](https://github.com/matthewaasi/nas-audio-finder/releases/tag/v2.0.0) | Library management, quarantine, schedules, health checks, richer filters, duplicates |
| [v1.1.0](https://github.com/matthewaasi/nas-audio-finder/releases/tag/v1.1.0) | Original metadata-only version |
| [v1.0.0](https://github.com/matthewaasi/nas-audio-finder/releases/tag/v1.0.0) | Original version with browser playback |

## Development and validation

Python's standard library supplies HTTP, SQLite, queues, hashing and persistence.
FFprobe reads metadata. FFmpeg supplies FLAC extraction, verification, optional decoding and
acoustic analysis, not for browser playback. Application source is MIT licensed;
bundled tools retain their upstream licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).

```sh
python -m unittest discover -s tests -v
node --check static/app.js
docker build -t nas-audio-finder:dev .
```

48 tests completed successfully (47 passed; one Windows symlink test skipped). Tests include real
WAV, FLAC, MP3 and fragmented M4A files, full decoding, cross-format acoustic
matching, cross-volume moves, overwrite/tampering protections, persistence,
scheduling and API confirmation flows. Browser QA verified a scan and metadata
results. Image configuration, source contents and layer SHA256s are verified.
The build host has no Docker/Linux runtime, so Linux container startup and
performance on Unraid remain unverified in this environment.

Use on a trusted LAN. Set `APP_PASSWORD` for Basic Auth (username `admin`) and
use HTTPS through a reverse proxy for access outside that LAN. Multiple tabs
share one scanner, current result view, presets and configuration.

# Matt's Audio Scout v2.5.0

- Replace excerpt-based authenticity screening with whole-file audio quality
  analysis: spectral cutoff cliffs, dynamic range, clipping percentage and
  stereo correlation, plus bit-depth and true-average-bitrate verification.
- Every analyzed file now receives a verdict — True High-Resolution, Standard
  Quality (CD), or one of four lossy bitrate tiers — or a warning (Upsampled /
  Transcoded, Lossy Transcode, Hi-Res Not Confirmed) when the container
  promises more than the audio delivers. Verdicts are colour-coded in the web
  UI and included in CSV exports.
- Publish the release Docker image to the GitHub Container Registry with
  version and `latest` tags; the Unraid template pulls from GHCR.

## Install or upgrade on Unraid

Download `nas-audio-finder-v2.5.0-amd64.tar` and `unraid-template.xml`. Load the image with:

```sh
docker load -i /mnt/user/appdata/nas-audio-finder-v2.5.0-amd64.tar
```

For an existing installation, edit the container and set **Repository** to
`nas-audio-finder:2.5.0`. Keep the existing music and config mappings and apply
the changes. Your audio files are never modified by scans; rescan after
upgrading so cached analysis results are recomputed with the new verdicts.
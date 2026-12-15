# NAS Audio Finder v2 operations

## Searches and presets

Choose formats in the checkbox dropdown. Dates are file modification timestamps
in a rolling window; **0 days** means all dates. Future timestamps are excluded.
Duration bounds are inclusive. Leave Subfolder empty to scan the mounted root.
Expand metadata filters for artist/album/codec substring filters, bitrate in
kbps, sample rate in Hz and size in MiB. Empty numeric fields mean unrestricted.
Save the current filters under a preset name; select and Load to reuse them.
Saved presets survive restarts and include health/duplicate options.

## Health checks

Metadata statuses: `metadata-ok`, `zero-duration`, `unreadable`, and optional
`low-bitrate`. The low-bitrate threshold applies only to known lossy codecs,
not FLAC/ALAC/APE/WavPack/PCM. Full decode is opt-in and produces `decode-ok` or
`decode-error`. Hover the health column for diagnostic detail. FFprobe failures
also appear in the error log. A metadata check alone does not prove that the
entire file decodes correctly.

Full decode and quality analysis compare the decoded sample count with the
first audio stream's duration. The check allows 100 ms for lossy encoder delay
and padding, and 1 ms for lossless timestamp rounding. Missing durations and
durations estimated from bitrate cannot establish whether a file ends early.
Both checks ignore diagnostics from embedded image decoders.

The default health view includes matching files plus unreadable candidates
whose metadata cannot be trusted. These may not satisfy duration/tag filters.
The Health issues view deliberately ignores duration bounds for problematic
files (zero duration could otherwise never match a 25–35-second filter).
Healthy-only excludes all flagged files. Other metadata filters still apply
when the relevant metadata is available.

## Exact and acoustic duplicates

Select SHA256, acoustic, both, or off before scanning. SHA256 reads the whole
file and groups identical bytes. Different tags or containers change this hash.
Acoustic analysis decodes mono 8 kHz PCM from up to the first 120 seconds,
builds time-varying spectral band signatures and compares near-duration
candidates. Comparisons allow small alignment differences. A bounded index
limits candidate comparisons to protect large-library performance; results
are approximate and not exhaustive. Silence and featureless tone signatures
do not produce acoustic matches. Full songs with matching introductions can
still be different recordings. Review candidates before acting.

Only matching scan results are grouped. Use 0 days and a broad duration range
for a library-wide duplicate search. Duplicate groups persist with history;
they do not automatically select a copy to keep or remove. Use the Duplicate
groups only checkbox to narrow the results table/export.

## Persistent results and history

Results, errors, settings, presets, schedules and quarantine records live in
SQLite under `/config/durations.sqlite3`. The last viewed scan reopens after a
restart. Running scans are checkpointed about every 30 seconds; committed
partial results are restored as interrupted and do not automatically resume.
Loading a history changes the result view for all connected browsers. File
actions still verify that each historical file matches its saved signature.

History retains the latest 30 scans by default; `HISTORY_LIMIT` accepts 1–1000.
Older scan results are removed after a new scan completes. Quarantine manifests
are independent and are not removed by scan-history pruning. The UI lists up
to 100 recent scans. Cached metadata is invalidated when size/timestamp changes;
deep health validation is rerun when requested. Only one container may use an
appdata database at a time. Back up appdata while the container is stopped.

## Scheduling

Save a preset, choose it in Scheduled scans, set HH:MM in **UTC**, enable and
save. There is one daily schedule. It runs once per UTC day after that time,
waiting if the scanner is busy. If the container starts after the scheduled
time, it can perform that day's pending scan. It does not run while stopped
and does not replay every missed day. Removing its preset prevents future
runs until a valid preset is selected. Scheduled scans never modify library
files or quarantine their results.

## Quarantine, restore and cleanup

Select results and choose Quarantine. Review the complete path list and confirm.
Files move to `/music/.nas-audio-finder-quarantine` by default, named with unique
IDs. This location is always excluded from scanning. Moves on one filesystem
use a hard-link/unlink operation; cross-volume moves use an exclusive copy,
flush, metadata preservation and source-signature check before unlinking.
The manifest is written before moving. Interrupted moves are reconciled on
startup or marked needs-review without automatically deleting either copy.

Use the Quarantine table to restore selected files or permanently purge them.
Restore refuses existing destinations and file-change mismatches. A failed
cross-volume move can leave a partial file in quarantine; inspect needs-review
entries and the log manually. Never remove or rearrange manifest/data files
outside the app while operations are running.

Automatic cleanup is off. To enable it, expand its settings, choose retention
days, check Enable, save and acknowledge permanent cleanup. Existing items are
also subject to the policy. Cleanup runs when idle and refuses modified items.
It permanently deletes only previously quarantined files older than the policy.
Disabling the policy stops future cleanup, not a file action already underway.

Permanent delete from results remains available separately. Purge and delete
cannot be undone and can bypass SMB recycle plugins. Confirmation tokens expire
after two minutes. Errors and per-action counts remain visible. Avoid concurrent
file replacements: filesystem checks do not eliminate every path race.

## Permissions and tuning

Map music locally to `/music`, cache to `/config`; default PUID/PGID are 99/100.
File actions require write access to parent directories. Startup changes ownership
only on appdata and known SQLite files, never on the music tree. A read-only music
mount supports scanning/export; file actions will report permission failures.

Use 4 readers initially; compare 8/16 according to CPU and storage. Full decoding
and acoustic analysis use CPU; hashing uses full-file disk I/O. Progress reports
cumulative analysis worker-seconds, which can exceed wall time. Original v1
duration cache is retained but richer v2 metadata requires one fresh probe.

Use `docker logs nas-audio-finder` for startup errors. The UI shows the latest 100
stored errors; the downloadable log retains up to 2,000 per operation. Use generic
host paths in shared support reports, and never publish your password or appdata.

## Audio quality analysis

Enable **Analyze audio quality verdicts** in the advanced scan options. To cover a
library, set modified days to 0, use a broad duration range, and select all desired
formats. Analysis runs only on matching files. The option is off by default and
is included in saved presets and scheduled scans.

The Authenticity column and CSV export include the verdict and evidence:

Quality verdicts (what the file genuinely is):

- `true-high-resolution`: lossless at 88.2 kHz or higher, with proof that content
  really exists above 22 kHz (hiss carrying on at its below-20 kHz level, or
  energy louder than a 16-bit conversion could add).
- `standard-quality`: lossless at 44.1 or 48 kHz (CD / near-CD quality). Bit-depth
  padding is reported, e.g. "16-bit content in a 24-bit file".
- `high-bitrate-lossy` / `medium-bitrate-lossy` / `low-bitrate-lossy` /
  `very-low-bitrate`: lossy encodings tiered by true average bitrate at the
  256 / 192 / 96 kbps cut-offs. The average uses the encoded packets in the
  first audio stream and excludes cover art and tags. The tier and display
  both use the average rounded to the nearest whole kbps.

Warning verdicts (the container may promise more than the audio delivers):

- `upsampled-transcoded`: a hi-res lossless file whose spectrum shows a >= 20 dB
  cliff with near-silence above it — the pattern a lower-rate or lossy file
  leaves when converted up.
- `lossy-transcode`: a lossless file at 48 kHz or below whose spectrum drops
  >= 20 dB within about 3 kHz between 11 and 21.5 kHz, the cut an MP3 or AAC
  encoder makes.
- `hi-res-not-confirmed`: a neutral "can't tell" verdict — no sign of
  upsampling, but the content above 22 kHz is too faint to prove genuine hi-res.
- `inconclusive`: silent, quiet or narrow-band material supplies insufficient
  evidence for a spectral verdict. The UI and CSV still include available
  measurements of bit depth, crest factor, clipping and stereo correlation.
- `analysis-error`: a decode failed, decoded audio was incomplete, or another
  analysis error occurred. The audio health check reports its own result.

The whole file is decoded (native sample rate and channels). Hann-windowed
4096-sample FFTs, spread across the track, estimate the spectrum. Cutoff cliffs
require broadband material and a sustained >= 20 dB drop with near-silence
above. Dynamic range is measured as crest factor (peak vs RMS, with 14 dB or
more indicating natural dynamics). Clipping is measured as the percentage of
samples at the ceiling. Stereo correlation uses the first two channels.
Quantisation is checked for padded bit depth. Naturally
band-limited recordings, filtering, and mastering can trigger the same patterns;
quiet music may evade cliff detection. No accuracy percentage is claimed.

Successful results are cached with the existing file-size/modification-time
metadata cache and an analysis version, and persist in scan history. Changing the
file invalidates the cache; analysis errors are retried. Like the metadata cache,
a replacement preserving both size and timestamp can evade invalidation. The
scan adds CPU and disk work, supports cancellation, and never acts on files.

Build the updated source with `docker build -t nas-audio-finder:2.5.2 .`.

### Folder context (v2.2.0)

After a completed, error-free analysis scan, the Upsampled/Transcoded and
Lossy Transcode warnings show how many other matching files directly in the
same folder completed quality screening without a suspicious cutoff (quality
verdicts and Hi-Res Not Confirmed count as clear; no-audio and unreadable files
do not). These peer results remain **inconclusive**, not verified lossless. The
underlying flagged status is never cleared or downgraded.

If no other matching file has an authenticity flag, the note explains that a
false positive is more plausible, especially if the files share a source. If
other files are flagged, the note instead calls out mixed folder evidence. This
is qualitative context, not an accuracy estimate.

Context compares only matching results in this scan, using the immediate folder
rather than album tags or nested folders. Date, duration, format and metadata
filters may exclude other album tracks. Use a broad scan to assess an album.
Cancelled, failed, or error-containing scans do not receive reassuring context.
The note appears alongside evidence in the web UI and in a separate
**Authenticity folder context** CSV column. It is saved with scan history but
recomputed for each new scan, never cached as a file property.

v2.1.0 scan history remains unchanged. Rescan after upgrading to get folder
context; the analysis cache version changes so eligible evidence is recomputed
once for existing files. No database reset or changes to audio files are needed.

## M4A to FLAC extraction

The separate **M4A to FLAC** tab scans a relative subfolder recursively, with no
search date, duration or metadata filters. Scanning only reads files. Select ready
files and review the confirmation before extracting and deleting originals.
Only M4A files with exactly one FLAC audio stream qualify. AAC and ALAC are not
transcoded. Multiple audio streams are refused to avoid discarding audio.

The output has the same base filename and location, with a `.flac` extension.
FFmpeg copies the compressed FLAC stream and text metadata; embedded artwork is
not copied. The tool fully decodes both files and compares SHA256 PCM hashes,
then flushes the temporary output and publishes it without overwriting any existing
path. Source signatures are checked again before deletion. File permissions and
modification time are preserved. Temporary files are in the source directory;
allow disk space for both files until verification completes. Same-directory hard
links must be supported by the music filesystem; unsupported filesystems fail
safely with the M4A retained. Use local NAS paths as recommended for the library.

Cancellation retains the current original and removes its temporary output; files
already completed remain extracted. A deletion failure leaves both the verified
FLAC and original M4A with an error to review. A hard crash may leave a hidden
`.nas-flac-*.tmp` file or both final files; review those manually. Results are held
in memory and jobs do not resume on restart. Normal search results/history stay
unchanged; rescan the library to refresh paths after extraction. Scheduled scans
wait for extraction to finish and never start extraction themselves. Avoid other
programs modifying the same folders during file actions; path checks cannot
eliminate every filesystem race. Permanent removal of M4A originals cannot be undone.

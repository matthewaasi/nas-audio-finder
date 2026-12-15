"""Whole-file audio quality analysis modelled on browser spectral analyzers.

Decodes every sample, measures the spectrum, cutoff cliffs, dynamic range,
clipping and stereo correlation, then issues a quality verdict (True High-
Resolution down to Very Low Bitrate) or a warning verdict (Upsampled/
Transcoded, Lossy Transcode, Hi-Res Not Confirmed). Heuristic screening,
never a provenance certificate.
"""
import array
import cmath
import json
import math
import os
import re
import sys

ANALYSIS_VERSION = 5
LOSSLESS = {'flac', 'alac', 'ape', 'tta', 'truehd', 'mlp', 'shorten',
            'wmalossless', 'wav', 'wavpack'}
LOSSY = {'mp3', 'mp2', 'mp1', 'aac', 'vorbis', 'opus', 'ac3', 'eac3',
         'wmav1', 'wmav2', 'wmapro'}

QUALITY_VERDICTS = ('true-high-resolution', 'standard-quality',
                    'high-bitrate-lossy', 'medium-bitrate-lossy',
                    'low-bitrate-lossy', 'very-low-bitrate')
WARNING_VERDICTS = ('upsampled-transcoded', 'lossy-transcode',
                    'hi-res-not-confirmed')
# Folder context: only the orange mismatch warnings count as flags; quality
# tiers and the neutral Hi-Res Not Confirmed count as completed screening.
FLAGGED = ('upsampled-transcoded', 'lossy-transcode')
CLEAR = QUALITY_VERDICTS + ('hi-res-not-confirmed',)

FFT_SIZE = 4096
MAX_SPECTRUM_FRAMES = 512
CLIP_THRESHOLD = 0.99          # samples treated as "at the ceiling"
CLIFF_DROP = 0.01              # >= 20 dB sustained drop (power ratio)
NEAR_SILENCE = 1e-7            # band power above a cliff must stay under this
SILENT_FLOOR = 1e-10           # bands below this carry no usable material
# Pure 16-bit dither (uniform +/- 1 LSB) measures ~1.5e-13 as a band average
# in this normalisation; the threshold sits ~8 dB above it so noise-level
# fluctuations of an upsampled file cannot "prove" genuine hi-res content,
# while air from roughly -85 dBFS upward still confirms.
NOISE_FLOOR_16BIT = 1e-12


def spectrum(samples):
    """Hann-windowed radix-2 FFT, using only the standard library."""
    n = len(samples)
    values = [complex(x * (.5 - .5 * math.cos(2 * math.pi * i / (n - 1)))) for i, x in enumerate(samples)]
    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j ^= bit
        if i < j:
            values[i], values[j] = values[j], values[i]
    width = 2
    while width <= n:
        step = cmath.exp(-2j * math.pi / width)
        for start in range(0, n, width):
            factor = 1
            for k in range(width // 2):
                a = values[start + k]
                b = factor * values[start + k + width // 2]
                values[start + k], values[start + k + width // 2] = a + b, a - b
                factor *= step
        width *= 2
    # Normalised so a full-scale sine in one bin measures about 0.25 (-6 dBFS).
    scale = (n / 2) ** 2
    return [abs(x) ** 2 / scale for x in values[:n // 2]]


def cutoff(data, rate, channels, cancel, evidence=None):
    """Screen whole decoded PCM: accumulate the spectrum and find the sharpest
    sustained cliff (>= 20 dB within ~3 kHz, near-silence above) — the mark a
    lossy encoder or sample-rate conversion leaves behind. Channels are kept
    separate to avoid phase cancellation in a mono downmix."""
    from app import Cancelled
    pcm = array.array('f')
    pcm.frombytes(data[:len(data) // 4 * 4])
    if sys.byteorder != 'little':
        pcm.byteswap()
    n = FFT_SIZE
    powers = [0.] * (n // 2)
    frames = len(pcm) // channels
    hop = max(n, frames // MAX_SPECTRUM_FRAMES)
    starts = list(range(0, frames - n + 1, hop))
    if len(starts) > MAX_SPECTRUM_FRAMES:
        stride = len(starts) // MAX_SPECTRUM_FRAMES
        starts = starts[::stride][:MAX_SPECTRUM_FRAMES]
    active_frames = 0
    for channel in range(min(channels, 2)):
        for start in starts:
            if cancel.is_set():
                raise Cancelled()
            block = pcm[start * channels + channel:(start + n) * channels:channels]
            if any(not math.isfinite(x) for x in block):
                continue
            if sum(x * x for x in block) / n < 1e-8:
                continue
            active_frames += 1
            for i, power in enumerate(spectrum(block)):
                powers[i] += power
    if active_frames:
        # Average across frames so absolute band levels are independent of
        # file length: the website reports one spectrum density per file.
        powers = [power / active_frames for power in powers]
    if evidence is not None:
        evidence['spectrum_frames'] = active_frames
        evidence['active_bins'] = sum(1 for power in powers if power > 0)
    nyquist = rate / 2

    def band(lo, hi):
        values = powers[max(1, int(lo * n / rate)):min(len(powers), int(hi * n / rate))]
        return sum(values) / max(1, len(values))

    baseline = band(2000, 8000)
    broadband = baseline > SILENT_FLOOR and all(
        band(hz, hz + 1000) >= baseline * .01 for hz in range(2000, 8000, 1000))
    if evidence is not None:
        evidence['broadband_spectrum'] = broadband
    if not broadband:
        return None, powers

    best = None
    for hz in range(11000, int(nyquist) - 500, 250):
        below = band(hz - 1500, hz - 500)
        above = band(hz + 500, min(nyquist, hz + 4000))
        if below <= SILENT_FLOOR or above >= below * CLIFF_DROP or above > NEAR_SILENCE:
            continue
        drop = math.log10(below / max(above, 1e-12))
        if best is None or drop > best[1]:
            best = (hz, drop)
    return (best[0] if best else None), powers


def check_audio_errors(stderr):
    """Image decoders can log broken cover art while probing the input."""
    errors = []
    for line in stderr.decode(errors='replace').splitlines():
        if re.match(r'^\[(?:mjpeg|png|webp|bmp|gif|tiff) @ [^\]]+\]', line):
            continue
        if line.strip():
            errors.append(line)
    if errors:
        raise ValueError('\n'.join(errors)[-1500:])


def check_decoded_duration(info, decoded_duration):
    """Compare decoded samples with the declared length of the selected stream."""
    if decoded_duration <= 0:
        raise ValueError('Decoder returned no audio')
    expected = info.get('audio_duration', 0)
    if not expected or info.get('duration_estimated'):
        return
    # Timestamp rounding for lossless files, plus encoder delay and padding for lossy audio.
    codec = info.get('codec', '')
    tolerance = .001 if codec in LOSSLESS or codec.startswith('pcm_') else .1
    if decoded_duration + tolerance < expected:
        raise ValueError(f'Decoded {decoded_duration:.3f} of {expected:.3f} seconds')


def average_bitrate(path, decoded_duration, cancel, command, timeout):
    """Measure the first audio stream using encoded packet sizes and durations."""
    output, error = command([os.getenv('FFPROBE', 'ffprobe'), '-v', 'error',
        '-protocol_whitelist', 'file,pipe', '-select_streams', 'a:0', '-show_packets',
        '-show_entries', 'packet=size,duration_time', '-of', 'json', str(path)], cancel, timeout)
    check_audio_errors(error)
    packets = json.loads(output).get('packets', [])
    size = sum(int(packet['size']) for packet in packets)
    duration = 0.
    for packet in packets:
        value = packet.get('duration_time')
        packet_duration = float(value) if value and value != 'N/A' else 0.
        if not math.isfinite(packet_duration) or packet_duration <= 0:
            duration = decoded_duration
            break
        duration += packet_duration
    if size <= 0 or duration <= 0:
        raise ValueError('Could not measure the encoded audio bitrate')
    return round(size * 8 / duration)


def analyze(path, info, cancel, command):
    from app import Cancelled
    codec = info.get('codec', '') or 'unknown'
    rate = int(info.get('sample_rate') or 0)
    duration = float(info.get('duration') or 0)
    channels = int(info.get('channels') or 0)
    lossless = codec in LOSSLESS or codec.startswith('pcm_')
    lossy = codec in LOSSY

    def result(status, detail, **extra):
        return dict(version=ANALYSIS_VERSION, status=status, detail=detail, **extra)

    if rate <= 0 or channels <= 0:
        raise ValueError('Audio sample rate or channel count is unknown')

    # Decode the whole file (the website decodes every sample): native sample
    # rate and channels, first audio stream only.
    timeout = max(120, 300 + int(duration))
    data, error = command([os.getenv('FFMPEG', 'ffmpeg'), '-v', 'error', '-xerror', '-nostdin',
        '-protocol_whitelist', 'file,pipe', '-i', str(path), '-map', '0:a:0',
        '-vn', '-f', 'f32le', 'pipe:1'], cancel, timeout)
    check_audio_errors(error)
    frame_size = 4 * channels
    if not data or len(data) % frame_size:
        raise ValueError('Decoder returned no audio or an incomplete PCM frame')
    decoded_duration = len(data) / (frame_size * rate)
    check_decoded_duration(info, decoded_duration)
    bitrate = average_bitrate(path, decoded_duration, cancel, command, timeout) if lossy else 0
    pcm = array.array('f')
    pcm.frombytes(data[:len(data) // 4 * 4])
    if sys.byteorder != 'little':
        pcm.byteswap()
    evidence = {}
    edge, powers = cutoff(data, rate, channels, cancel, evidence)

    # Whole-sample dynamics, clipping and quantisation measurements.
    peak, sumsq, clipped = 0., 0., 0
    for i, x in enumerate(pcm):
        if not math.isfinite(x):
            continue
        if (i & 0xFFFF) == 0 and cancel.is_set():
            raise Cancelled()
        ax = -x if x < 0 else x
        if ax > peak:
            peak = ax
        sumsq += x * x
        if ax >= CLIP_THRESHOLD:
            clipped += 1
    total = max(1, len(pcm))
    crest = 20 * math.log10(peak / math.sqrt(sumsq / total)) if peak > 0 and sumsq > 0 else 0.
    clipping = 100. * clipped / total
    correlation = None
    if channels >= 2 and len(pcm) >= 2:
        slr = sl2 = sr2 = 0.
        for n, i in enumerate(range(0, len(pcm) - channels + 1, channels)):
            l, r = pcm[i], pcm[i + 1]
            if not (math.isfinite(l) and math.isfinite(r)):
                continue
            if (n & 0xFFFF) == 0 and cancel.is_set():
                raise Cancelled()
            slr += l * r
            sl2 += l * l
            sr2 += r * r
        if sl2 > 0 and sr2 > 0:
            correlation = slr / math.sqrt(sl2 * sr2)
    # Effective bit depth: the coarsest power-of-two grid the samples land on.
    # Decoded integer PCM is an exact multiple of its step, so a near-exact
    # fit identifies the grid; anything dithered or float fits no grid.
    effective_bits = None
    if peak > 0:
        step = max(1, len(pcm) // 8192)
        subset = [x for x in pcm[::step][:8192] if math.isfinite(x)]
        if subset:
            for k in range(1, 25):
                q = 2.0 ** -k
                if all(abs(v / q - round(v / q)) < 1e-6 for v in subset):
                    effective_bits = k + 1
                    break
            else:
                effective_bits = 'full'  # every bit in use (dithered or float masters)

    def band(lo, hi):
        n = len(powers) * 2
        values = powers[max(1, int(lo * n / rate)):min(len(powers), int(hi * n / rate))]
        return sum(values) / max(1, len(values))

    metrics = dict(cutoff_hz=edge, crest_factor_db=round(crest, 1),
                   clipping_percent=round(clipping, 2))
    metrics.update(evidence)
    if correlation is not None:
        metrics['stereo_correlation'] = round(correlation, 2)
    if effective_bits is not None:
        metrics['effective_bit_depth'] = effective_bits
    if not lossless and not lossy:
        metrics['codec'] = codec

    dynamics = ('natural dynamics' if crest >= 14 else
                'heavily compressed master' if crest < 8 else 'moderate dynamics')
    if lossy:
        kbps = round(bitrate / 1000)
        metrics['average_bitrate_kbps'] = kbps
        if kbps >= 256:
            tier = ('high-bitrate-lossy', 'High-Bitrate Lossy',
                    f'{codec} at ~{kbps} kbps true average. Most listeners cannot distinguish this from lossless.')
        elif kbps >= 192:
            tier = ('medium-bitrate-lossy', 'Medium-Bitrate Lossy',
                    f'{codec} at ~{kbps} kbps true average. A balanced compromise, perfectly enjoyable for most listeners.')
        elif kbps >= 96:
            tier = ('low-bitrate-lossy', 'Low-Bitrate Lossy',
                    f'{codec} at ~{kbps} kbps true average. Comparable to FM radio; high frequencies are noticeably reduced.')
        else:
            tier = ('very-low-bitrate', 'Very Low Bitrate',
                    f'{codec} at ~{kbps} kbps true average. Similar to AM radio; typically voice-only content.')
        return result(tier[0], f'{tier[1]} — {tier[2]} Crest factor {crest:.1f} dB ({dynamics}); '
                      f'{clipping:.1f}% clipped samples.', **metrics)
    if not lossless and evidence['broadband_spectrum']:
        # Unknown codecs can only be assessed from their spectrum.
        if rate >= 88200:
            return result('hi-res-not-confirmed',
                          f'{codec} at {rate} Hz; bitrate unknown, content above 22 kHz too faint to prove genuine hi-res.', **metrics)
        if edge and 11000 <= edge <= 21500:
            return result('lossy-transcode',
                          f'Lossy Transcode — spectrum drops off near {edge / 1000:.1f} kHz, the cut an MP3 or AAC encoder makes, but the bitrate could not be measured.', **metrics)
        return result('standard-quality',
                      f'Standard Quality (CD / Near-CD) — {codec} at {rate} Hz; bitrate could not be measured.', **metrics)

    # Lossless verdicts.
    if evidence['broadband_spectrum'] and rate >= 88200:
        # The website flags cliffs at conventional sample-rate bandwidth
        # limits: around 22/24 kHz (or 44/48 kHz in a 176.4/192 kHz file),
        # plus an MP3/AAC-style cut below the CD band — typically 11-19.5 kHz,
        # though noisy sources can encode with a cut as high as ~20 kHz.
        zones = [(11000, 25000)]
        if rate >= 160000:
            zones.append((43000, 49000))
        if edge is not None and any(lo <= edge <= hi for lo, hi in zones):
            return result('upsampled-transcoded',
                          f'Upsampled / Transcoded — spectrum shows a >= 20 dB cliff near {edge / 1000:.1f} kHz with near-silence above: the pattern a lower-rate or lossy file leaves when converted up. You are storing a much larger file than necessary.', **metrics)
        above = band(22000, rate * 0.48)
        reference = band(14000, 20000)
        if reference > 0 and above >= reference * 10 ** (-6 / 10):
            proof = 'background hiss carries on above 22 kHz at about the level it has below 20 kHz'
        elif above > NOISE_FLOOR_16BIT:
            proof = 'content above 22 kHz is louder than any 16-bit conversion could add'
        else:
            proof = None
        if proof:
            return result('true-high-resolution',
                          f'True High-Resolution Audio — lossless at {rate} Hz; {proof}.', **metrics)
        return result('hi-res-not-confirmed',
                      f'Hi-Res Not Confirmed — lossless at {rate} Hz with no sign of upsampling, but content above 22 kHz is too faint to prove it was recorded there. The file may be genuine hi-res; check the source if it matters.', **metrics)
    if edge is not None and 11000 <= edge <= 21500:
        bits = f', {effective_bits}-bit content verified' if effective_bits and effective_bits != 'full' else ''
        return result('lossy-transcode',
                      f'Lossy Transcode — a lossless file at {rate} Hz whose spectrum drops >= 20 dB near {edge / 1000:.1f} kHz (the cut an MP3 or AAC encoder makes), with near-silence above: lossless storage with lossy quality{bits}.', **metrics)
    if evidence['broadband_spectrum']:
        status = 'standard-quality'
        detail = f'Standard Quality (CD / Near-CD) — lossless at {rate} Hz'
    else:
        status = 'inconclusive'
        detail = f'Insufficient broadband audio for a reliable spectral verdict. {codec} at {rate} Hz'
    if lossless and effective_bits == 'full':
        detail += ', full bit depth in use (verified)'
    elif lossless and effective_bits:
        nominal = int(info.get('bit_depth') or 0)
        if nominal and effective_bits >= nominal:
            detail += f', {effective_bits}-bit depth verified'
        elif nominal:
            detail += f', {effective_bits}-bit content in a {nominal}-bit file (padded)'
        else:
            detail += f', ~{effective_bits}-bit content'
    if peak > 0:
        detail += f'. Crest factor {crest:.1f} dB'
        if evidence['broadband_spectrum']:
            detail += f' ({dynamics})'
    detail += f'. {clipping:.1f}% clipped samples.'
    if correlation is not None:
        detail += f' Stereo correlation {correlation:.2f}.'
    return result(status, detail, **metrics)


def folder_context(rows):
    """Derive context from this completed scan, never from cached folder summaries."""
    groups = {}
    for row in rows:
        group = groups.setdefault(str(os.path.dirname(row['path'])), {'total': 0, 'clear': 0, 'flags': 0})
        group['total'] += 1
        if (row.get('health') in ('metadata-ok', 'decode-ok')
                and row.get('authenticity') in CLEAR):
            group['clear'] += 1
        if row.get('authenticity') in FLAGGED:
            group['flags'] += 1
    result = []
    for original in rows:
        row = dict(original)
        row.pop('authenticity_folder_detail', None)
        row.pop('authenticity_folder_counts', None)
        group = groups[str(os.path.dirname(row['path']))]
        if row.get('authenticity') in FLAGGED and group['clear']:
            peers = group['total'] - 1
            other_flags = group['flags'] - 1
            explanation = ('A false positive is more plausible, especially if these tracks share a source.'
                if not other_flags else
                f'{other_flags} other file(s) also have authenticity flags; folder evidence is mixed.')
            row['authenticity_folder_detail'] = (
                f'Folder context: {group["clear"]} of {peers} other matching file(s) in this folder '
                f'completed quality screening with no suspicious cutoff. {explanation} '
                'These results remain inconclusive, not verified lossless. '
                'Only matching files in this completed scan were compared.')
            row['authenticity_folder_counts'] = dict(no_suspicious_cutoff=group['clear'],
                other_matching_files=peers, other_flags=other_flags)
        result.append(row)
    return result

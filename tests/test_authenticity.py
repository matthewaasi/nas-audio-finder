import array
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from app import Cancelled
from authenticity import analyze, check_decoded_duration, cutoff, ANALYSIS_VERSION
from library import command, decode_health, LibraryFinder, metadata
import test_library


class SpectralTests(unittest.TestCase):
    def setUp(self):
        self.cancel = threading.Event()

    def pcm(self, samples):
        pcm = array.array('f', samples)
        if sys.byteorder != 'little':
            pcm.byteswap()
        return pcm.tobytes()

    def broadband_cutoff(self, edge):
        def measured_cutoff(data, rate, channels, cancel, evidence):
            evidence['broadband_spectrum'] = True
            return edge, [0.] * 2048
        return patch('authenticity.cutoff', side_effect=measured_cutoff)

    def test_silence_tone_and_broadband_have_no_cliff(self):
        for samples in ([0.]*32768, [math.sin(i*.2)*.2 for i in range(32768)],
                        [random.Random(i).uniform(-.3,.3) for i in range(32768)]):
            edge, powers = cutoff(self.pcm(samples), 44100, 1, self.cancel)
            self.assertIsNone(edge)

    def test_sharp_band_edge_and_antiphase_channels(self):
        rng = random.Random(7)
        frequencies = list(range(100, 1480, 8)) # FFT bins, extending to 15.9 kHz
        phases = [rng.random()*2*math.pi for _ in frequencies]
        block = [sum(math.sin(2*math.pi*f*i/4096+p) for f,p in zip(frequencies, phases))*.002 for i in range(4096)]
        samples = block*8
        edge, powers = cutoff(self.pcm(samples), 44100, 1, self.cancel)
        self.assertIsNotNone(edge)
        self.assertTrue(15000 <= edge <= 16500, edge)
        stereo = [v for x in samples for v in (x, -x)]
        self.assertEqual(cutoff(self.pcm(stereo), 44100, 2, self.cancel)[0], edge)

    def test_cancel(self):
        self.cancel.set()
        with self.assertRaises(Cancelled):
            cutoff(self.pcm([.1]*32768), 44100, 1, self.cancel)

    def test_codec_classification_and_verdicts(self):
        info = dict(codec='flac', sample_rate=44100, duration=60, channels=2)
        def decode(args, cancel, timeout):
            return self.pcm([.1] * 1000), b''
        for bitrate, tier in [(320000,'high-bitrate-lossy'),(224000,'medium-bitrate-lossy'),
                              (128000,'low-bitrate-lossy'),(64000,'very-low-bitrate')]:
            def audio_command(args, cancel, timeout):
                if '-show_packets' in args:
                    packet = dict(size=bitrate // 8, duration_time='1.0')
                    return json.dumps(dict(packets=[packet])).encode(), b''
                return decode(args, cancel, timeout)
            result = analyze('x', dict(info, codec='mp3'), self.cancel, audio_command)
            self.assertEqual(result['status'], tier)
            self.assertEqual(result['average_bitrate_kbps'], bitrate // 1000)
        with self.broadband_cutoff(16000):
            self.assertEqual(analyze('x',info,self.cancel,decode)['status'],'lossy-transcode')
        with self.broadband_cutoff(None):
            self.assertEqual(analyze('x',dict(info,sample_rate=96000),self.cancel,decode)['status'],'hi-res-not-confirmed')
        for edge in (22500, 16000):
            with self.broadband_cutoff(edge):
                self.assertEqual(analyze('x',dict(info,sample_rate=96000),self.cancel,decode)['status'],'upsampled-transcoded')
        with self.broadband_cutoff(None):
            self.assertEqual(analyze('x',info,self.cancel,decode)['status'],'standard-quality')

    def test_short_file_and_off_zone_cliff(self):
        info = dict(codec='flac', sample_rate=44100, duration=60, channels=2)
        def decode(args, cancel, timeout):
            return self.pcm([.1]*1000), b''   # shorter than one FFT frame
        result = analyze('short.flac',info,self.cancel,decode)
        self.assertEqual(result['status'],'inconclusive')
        with self.broadband_cutoff(30000):
            # 30 kHz is not a conventional SRC bandwidth limit: no warning verdict.
            self.assertEqual(analyze('x',dict(info,sample_rate=96000),self.cancel,decode)['status'],'hi-res-not-confirmed')

    def test_cancel_during_whole_sample_measurement(self):
        info = dict(codec='flac', sample_rate=44100, duration=60, channels=2)
        def decode(args, cancel, timeout):
            return self.pcm([.1]*70000), b''
        self.cancel.set()
        with self.broadband_cutoff(None):
            with self.assertRaises(Cancelled):
                analyze('x',info,self.cancel,decode)

    def test_rejects_empty_partial_and_errored_decodes(self):
        info = dict(codec='flac', sample_rate=44100, audio_duration=1, channels=2)
        for data, error, message in [(b'', b'', 'no audio'),
                                     (b'\0' * 4, b'', 'incomplete PCM frame'),
                                     (b'\0' * 8000, b'', 'of 1.000 seconds'),
                                     (b'\0' * 8000, b'[mjpeg @ 123] Bad JPEG\n[flac @ 456] Decoding error', 'Decoding error')]:
            with self.subTest(message=message):
                def decode(args, cancel, timeout):
                    self.assertIn('-xerror', args)
                    return data, error
                with self.assertRaisesRegex(ValueError, message):
                    analyze('x', info, self.cancel, decode)

    def test_duration_validation_respects_estimates_and_encoder_padding(self):
        info = dict(codec='mp3', audio_duration=4)
        check_decoded_duration(info, 3.95)
        check_decoded_duration(dict(info, duration_estimated=True), 3)
        with self.assertRaises(ValueError):
            check_decoded_duration(info, 3)
        with self.assertRaises(ValueError):
            check_decoded_duration(dict(info, codec='flac'), 3.99)

    def test_tier_matches_rounded_bitrate_at_boundaries(self):
        info = dict(codec='mp3', sample_rate=44100, channels=1)
        def decode(args, cancel, timeout):
            return self.pcm([.1] * 1000), b''
        for kbps, tier in [(96, 'low-bitrate-lossy'), (192, 'medium-bitrate-lossy'),
                           (256, 'high-bitrate-lossy'), (191, 'low-bitrate-lossy')]:
            with self.subTest(kbps=kbps), patch('authenticity.average_bitrate', return_value=kbps * 1000 - 1):
                result = analyze('short.mp3', info, self.cancel, decode)
                self.assertEqual(result['status'], tier)
                self.assertEqual(result['average_bitrate_kbps'], kbps)
                self.assertIn(f'~{kbps} kbps', result['detail'])


class AuthenticityCacheTests(unittest.TestCase):
    setUp = test_library.LibraryTests.setUp
    tearDown = test_library.LibraryTests.tearDown
    make_app = test_library.LibraryTests.make_app
    reader = test_library.LibraryTests.reader
    deep = test_library.LibraryTests.deep
    file = test_library.LibraryTests.file
    settings = test_library.LibraryTests.settings
    scan = test_library.LibraryTests.scan
    wait = test_library.LibraryTests.wait

    def test_legacy_metadata_refreshes_before_recomputing_the_verdict(self):
        self.file('a.flac')
        self.scan()
        with self.app.db_lock:
            info = json.loads(self.app.db.execute('SELECT data FROM audio_metadata').fetchone()[0])
            del info['bit_depth'], info['audio_duration']
            info.update(sha256='previous hash', authenticity_analysis=dict(version=3, status='lossy-transcode'))
            self.app.db.execute('UPDATE audio_metadata SET data=?', (json.dumps(info),))
        verdict = dict(version=ANALYSIS_VERSION, status='standard-quality', detail='New verdict')
        with patch('library.analyze', return_value=verdict) as reader:
            self.scan(authenticity_check=True)
            self.assertEqual(self.calls, 2)
            self.assertEqual(reader.call_args.args[1]['bit_depth'], 0)
            self.assertEqual(reader.call_args.args[1]['audio_duration'], 30)
            self.scan(authenticity_check=True)
            reader.assert_called_once()
            self.assertEqual(self.calls, 2)
        with self.app.db_lock:
            info = json.loads(self.app.db.execute('SELECT data FROM audio_metadata').fetchone()[0])
        self.assertEqual(info['sha256'], 'previous hash')
        self.assertEqual(info['authenticity_analysis'], verdict)

    def test_authenticity_opt_in_cache_invalidation_and_retry(self):
        path = self.file('a.flac')
        answer = dict(version=ANALYSIS_VERSION,status='standard-quality',detail='Test evidence')
        with patch('library.analyze',return_value=answer) as reader:
            self.scan()
            reader.assert_not_called()
            self.assertEqual(next(iter(self.app.results.values()))['authenticity'],'not-scanned')
            self.scan(authenticity_check=True)
            self.scan(authenticity_check=True)
            self.assertEqual(reader.call_count,1)
            self.assertEqual(next(iter(self.app.results.values()))['authenticity_detail'],'Test evidence')
            self.scan()
            self.assertEqual(next(iter(self.app.results.values()))['authenticity'],'not-scanned')
            path.write_bytes(b'changed fixture')
            self.scan(authenticity_check=True)
            self.assertEqual(reader.call_count,2)
        path.write_bytes(b'changed again')
        with patch('library.analyze',side_effect=ValueError('Decoder failed')) as reader:
            self.scan(authenticity_check=True)
            self.scan(authenticity_check=True)
            self.assertEqual(reader.call_count,2)
            self.assertEqual(next(iter(self.app.results.values()))['authenticity'],'analysis-error')
            self.assertEqual(next(iter(self.app.results.values()))['health'],'metadata-ok')


@unittest.skipUnless((os.getenv('FFMPEG') or shutil.which('ffmpeg')) and
                     (os.getenv('FFPROBE') or shutil.which('ffprobe')), 'FFmpeg and FFprobe required')
class RealAudioTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ffmpeg = os.getenv('FFMPEG') or shutil.which('ffmpeg')
        self.cancel = threading.Event()

    def encode(self, *args):
        subprocess.run([self.ffmpeg, '-v', 'error', '-y', *map(str, args)], check=True, capture_output=True)

    def verdict(self, path):
        return analyze(path, metadata(path, self.cancel), self.cancel, command)

    def test_mp3_transcode_and_lossless_noise(self):
        original = self.root/'original.flac'
        mp3 = self.root/'lossy.mp3'
        transcode = self.root/'transcoded.flac'
        self.encode('-f','lavfi','-i','anoisesrc=color=white:amplitude=0.3:sample_rate=44100:duration=16:seed=42',original)
        self.encode('-i',original,'-c:a','libmp3lame','-b:a','128k',mp3)
        self.encode('-i',mp3,transcode)
        original_result = self.verdict(original)
        self.assertEqual(original_result['status'],'standard-quality')
        self.assertIsNone(original_result['cutoff_hz'])
        self.assertIn('crest_factor_db',original_result)
        self.assertIn('clipping_percent',original_result)
        self.assertEqual(self.verdict(mp3)['status'],'low-bitrate-lossy')
        result = self.verdict(transcode)
        self.assertEqual(result['status'],'lossy-transcode',result)

    def test_cover_art_does_not_affect_vbr_tier(self):
        original = self.root / 'original.mp3'
        tagged = self.root / 'tagged.mp3'
        cover = self.root / 'cover.ppm'
        cover.write_bytes(b'P6\n320 320\n255\n' + random.Random(42).randbytes(320 * 320 * 3))
        self.encode('-f', 'lavfi', '-i', 'sine=frequency=440:duration=4',
                    '-c:a', 'libmp3lame', '-q:a', '8', original)
        self.encode('-i', original, '-i', cover, '-map', '0:a:0', '-map', '1:v:0',
                    '-c:a', 'copy', '-c:v', 'png', '-disposition:v', 'attached_pic', tagged)
        self.assertGreater(tagged.stat().st_size * 8 / 4, 256000)
        self.assertEqual(self.verdict(original)['status'], 'very-low-bitrate')
        self.assertEqual(self.verdict(tagged), self.verdict(original))

    def test_lossless_tone_is_inconclusive(self):
        tone = self.root / 'tone.flac'
        self.encode('-f', 'lavfi', '-i', 'sine=frequency=16000:sample_rate=44100:duration=1', tone)
        verdict = self.verdict(tone)
        self.assertEqual(verdict['status'], 'inconclusive')
        self.assertIsNone(verdict['cutoff_hz'])

    def test_inconclusive_tone_retains_independent_measurements(self):
        padded = self.root / 'padded.wav'
        self.encode('-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
                    '-af', 'pan=stereo|c0=c0|c1=c0', '-c:a', 'pcm_s24le', padded)
        verdict = self.verdict(padded)
        self.assertEqual(verdict['status'], 'inconclusive')
        for evidence in ('16-bit content in a 24-bit file (padded)', 'Crest factor',
                         'clipped samples', 'Stereo correlation 1.00'):
            self.assertIn(evidence, verdict['detail'])

    def test_broken_cover_does_not_fail_audio_checks(self):
        cover = self.root / 'cover.jpg'
        self.encode('-f', 'lavfi', '-i', 'color=c=red:s=32x32', '-frames:v', '1', cover)
        jpeg = cover.read_bytes()
        for ext in ('mp3', 'flac'):
            with self.subTest(ext=ext):
                path = self.root / f'tagged.{ext}'
                self.encode('-f', 'lavfi', '-i', 'anoisesrc=sample_rate=44100:duration=1:seed=42',
                            '-i', cover, '-map', '0:a:0', '-map', '1:v:0', '-c:v', 'copy',
                            '-disposition:v', 'attached_pic', path)
                original = self.verdict(path)
                data = path.read_bytes()
                self.assertIn(jpeg, data)
                path.write_bytes(data.replace(jpeg, b'X' * len(jpeg)))
                decode_health(path, self.cancel)
                self.assertEqual(self.verdict(path), original)

    def test_frame_truncated_mp3_fails_health_and_is_never_cached(self):
        media = self.root / 'music'
        media.mkdir()
        path = media / 'half.mp3'
        self.encode('-f', 'lavfi', '-i', 'sine=frequency=440:duration=4',
                    '-c:a', 'libmp3lame', '-b:a', '192k', path)
        packets = json.loads(subprocess.check_output([
            os.getenv('FFPROBE', 'ffprobe'), '-v', 'error', '-select_streams', 'a:0',
            '-show_entries', 'packet=pos', '-of', 'json', str(path)]))['packets']
        path.write_bytes(path.read_bytes()[:int(packets[len(packets) // 2]['pos'])])
        app = LibraryFinder(media, self.root / 'config', scheduler=False)
        self.addCleanup(app.shutdown)
        for attempt in range(2):
            app.start(dict(folder='', days=0, minimum=0, maximum=60, workers=1,
                           formats=['mp3'], deep_check=True, authenticity_check=True))
            app.thread.join(30)
            self.assertFalse(app.thread.is_alive())
            row, = app.results.values()
            self.assertEqual(row['health'], 'decode-error')
            self.assertEqual(row['authenticity'], 'analysis-error')
            cached = json.loads(app.db.execute('SELECT data FROM audio_metadata').fetchone()[0])
            self.assertNotIn('authenticity_analysis', cached)

    def test_pcm_nominal_bit_depth_identifies_padding(self):
        original = self.root / 'original.wav'
        padded = self.root / 'padded.wav'
        self.encode('-f', 'lavfi', '-i',
                    'anoisesrc=color=white:sample_rate=44100:duration=1:seed=42',
                    '-c:a', 'pcm_s16le', original)
        self.encode('-i', original, '-c:a', 'pcm_s24le', padded)
        self.assertEqual(metadata(padded, self.cancel)['bit_depth'], 24)
        self.assertIn('16-bit content in a 24-bit file (padded)', self.verdict(padded)['detail'])

    def test_truncated_flac_is_rejected(self):
        original = self.root / 'original.flac'
        truncated = self.root / 'truncated.flac'
        self.encode('-f', 'lavfi', '-i',
                    'anoisesrc=color=white:sample_rate=44100:duration=4:seed=42', original)
        data = original.read_bytes()
        truncated.write_bytes(data[:len(data) // 2])
        with self.assertRaises(ValueError):
            self.verdict(truncated)

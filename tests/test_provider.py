from __future__ import annotations

import base64
import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from pathlib import Path
from unittest import mock


try:
    from agent.tts_provider import TTSProvider as _HermesTTSProvider
except ModuleNotFoundError:
    agent_module = types.ModuleType("agent")
    tts_provider_module = types.ModuleType("agent.tts_provider")

    class _HermesTTSProvider:
        pass

    tts_provider_module.TTSProvider = _HermesTTSProvider
    agent_module.tts_provider = tts_provider_module
    sys.modules["agent"] = agent_module
    sys.modules["agent.tts_provider"] = tts_provider_module


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("xiaomi_mimo_tts", ROOT / "plugin" / "__init__.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, audio: bytes = b"", *, body: bytes | None = None):
        self.body = body or json.dumps(
            {
                "choices": [
                    {
                        "message": {
                            "audio": {"data": base64.b64encode(audio).decode("ascii")}
                        }
                    }
                ]
            }
        ).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(
            os.environ,
            {
                "MIMO_TTS_API_KEY": "test-key",
                "MIMO_TTS_BASE_URL": "https://example.invalid/v1",
            },
            clear=False,
        )
        self.env.start()

    def tearDown(self):
        self.env.stop()

    def test_registration_and_catalog(self):
        provider = MODULE.XiaomiMiMoTTSProvider()
        self.assertIsInstance(provider, _HermesTTSProvider)
        self.assertEqual(provider.name, "xiaomi-mimo")
        self.assertTrue(provider.voice_compatible)
        self.assertEqual(provider.default_model(), "mimo-v2.5-tts")
        self.assertGreaterEqual(len(provider.list_voices()), 8)

    @mock.patch.object(MODULE.urllib.request, "urlopen")
    def test_native_mp3(self, urlopen):
        urlopen.return_value = FakeResponse(b"ID3-test-audio")
        provider = MODULE.XiaomiMiMoTTSProvider()
        with tempfile.TemporaryDirectory() as directory:
            result = Path(
                provider.synthesize(
                    "hello",
                    str(Path(directory) / "voice.tmp"),
                    voice="Chloe",
                    format="mp3",
                )
            )
            self.assertEqual(result.suffix, ".mp3")
            self.assertEqual(result.read_bytes(), b"ID3-test-audio")
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "mimo-v2.5-tts")
        self.assertEqual(payload["audio"], {"format": "mp3", "voice": "Chloe"})
        self.assertEqual(payload["messages"][-1]["role"], "assistant")

    @mock.patch.object(MODULE, "_convert_audio")
    @mock.patch.object(MODULE.urllib.request, "urlopen")
    def test_ogg_conversion(self, urlopen, convert_audio):
        urlopen.return_value = FakeResponse(b"ID3-source")

        def convert(source, target, output_format):
            self.assertEqual(output_format, "ogg")
            self.assertEqual(source.read_bytes(), b"ID3-source")
            target.write_bytes(b"OggS-opus")
            return True

        convert_audio.side_effect = convert
        provider = MODULE.XiaomiMiMoTTSProvider()
        with tempfile.TemporaryDirectory() as directory:
            result = Path(
                provider.synthesize(
                    "hello",
                    str(Path(directory) / "voice.mp3"),
                    format="ogg",
                )
            )
            self.assertEqual(result.suffix, ".ogg")
            self.assertEqual(result.read_bytes(), b"OggS-opus")
            self.assertFalse((Path(directory) / "voice.mimo-source.mp3").exists())

    @mock.patch.object(MODULE, "_convert_audio", return_value=False)
    @mock.patch.object(MODULE.urllib.request, "urlopen")
    def test_missing_ffmpeg_falls_back_to_real_mp3(self, urlopen, _convert_audio):
        urlopen.return_value = FakeResponse(b"ID3-fallback")
        provider = MODULE.XiaomiMiMoTTSProvider()
        with tempfile.TemporaryDirectory() as directory:
            result = Path(
                provider.synthesize(
                    "hello",
                    str(Path(directory) / "voice.mp3"),
                    format="ogg",
                )
            )
            self.assertEqual(result.suffix, ".mp3")
            self.assertEqual(result.read_bytes(), b"ID3-fallback")

    def test_rejects_unsupported_model(self):
        provider = MODULE.XiaomiMiMoTTSProvider()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "not supported"):
                provider.synthesize(
                    "hello",
                    str(Path(directory) / "voice.mp3"),
                    model="mimo-v2.5-tts-voicedesign",
                )

    @mock.patch.object(MODULE.urllib.request, "urlopen")
    def test_rejects_malformed_audio_response(self, urlopen):
        urlopen.return_value = FakeResponse(body=b'{"choices": [{"message": {}}]}')
        provider = MODULE.XiaomiMiMoTTSProvider()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "valid audio data"):
                provider.synthesize(
                    "hello",
                    str(Path(directory) / "voice.mp3"),
                    format="mp3",
                )

    @mock.patch.object(MODULE.urllib.request, "urlopen")
    def test_http_error_does_not_expose_key(self, urlopen):
        error_body = io.BytesIO(
            b'{"error": {"code": "402", "message": "Insufficient account balance"}}'
        )
        urlopen.side_effect = urllib.error.HTTPError(
            "https://example.invalid/v1/chat/completions",
            402,
            "Payment Required",
            hdrs=None,
            fp=error_body,
        )
        provider = MODULE.XiaomiMiMoTTSProvider()
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(RuntimeError, "Insufficient account balance") as raised:
                provider.synthesize(
                    "hello",
                    str(Path(directory) / "voice.mp3"),
                    format="mp3",
                )
        self.assertNotIn("test-key", str(raised.exception))


if __name__ == "__main__":
    unittest.main()

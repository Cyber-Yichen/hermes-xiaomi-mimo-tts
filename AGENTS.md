# Agent Guide: Hermes Xiaomi MiMo TTS

Read this file before changing the project. `README.md` is the human-facing installation and operations guide. This document defines the implementation contracts agents must preserve.

## Purpose

The plugin registers a Hermes Python TTS provider named `xiaomi-mimo`. It calls Xiaomi MiMo V2.5 TTS through the Chat Completions endpoint and converts native MiMo audio into a real OGG/Opus file for native Feishu/Lark voice-message delivery.

The project replaces a machine-specific command-provider prototype. Do not reintroduce hardcoded `D:\env` paths, OpenAI SDK dependencies, or extension-only fake conversion.

## Supported Runtime

- Hermes Agent 0.15.0 or newer.
- Python runtime supplied by Hermes.
- Python standard library only.
- ffmpeg with `libopus` is optional but required for voice bubbles.
- Windows is the supported installer platform; provider code is cross-platform.

## File Map

| Path | Responsibility |
| --- | --- |
| `plugin/__init__.py` | Credentials, MiMo API request, audio decoding, ffmpeg conversion, TTSProvider registration |
| `plugin/plugin.yaml` | Hermes plugin manifest and plugin version |
| `install.ps1` | Backup, installation, optional managed ffmpeg copy, Hermes config, gateway restart |
| `tests/test_provider.py` | Offline unit coverage for provider behavior |
| `docs/origin-and-migration.md` | Sanitized reconstruction of the prototype and migration rationale |
| `.env.example` | Placeholder-only credential and override reference |
| `README.md` | Human guide |
| `LICENSE` | MIT license |

## Provider Contract

The class must inherit `agent.tts_provider.TTSProvider`.

Stable identifiers:

- Plugin manifest name: `xiaomi-mimo-tts`
- Provider name: `xiaomi-mimo`
- Default model: `mimo-v2.5-tts`
- Default voice: `Chloe`

`register(ctx)` must call:

```python
ctx.register_tts_provider(XiaomiMiMoTTSProvider())
```

Do not rename the provider without a migration path because `tts.provider` persists in the user's Hermes config.

## Credential Resolution

Credential pairs are resolved atomically in this order:

1. `MIMO_TTS_API_KEY` with `MIMO_TTS_BASE_URL`
2. `XIAOMI_TOKEN_PLAN_API_KEY` with `XIAOMI_TOKEN_PLAN_BASE_URL`
3. `XIAOMI_API_KEY` with `XIAOMI_BASE_URL`

Do not mix a key from one pair with the base URL from another pair.

The plugin may read `HERMES_HOME/.env` as a fallback and must use `os.environ.setdefault` so process-level variables remain authoritative.

Never log, return, serialize, test-fixture, or commit a real credential.

## MiMo Request Contract

Endpoint:

```text
POST <base_url>/chat/completions
```

Payload invariants:

- The synthesis text is the final `assistant` message.
- `MIMO_TTS_STYLE`, when present, is a preceding `user` message.
- The stable release model is `mimo-v2.5-tts`.
- `audio.voice` contains the selected voice.
- `audio.format` sent to MiMo is one of `mp3`, `wav`, `pcm`, or `pcm16`.

Response audio is:

```text
choices[0].message.audio.data
```

It is Base64 and must be decoded with validation.

Do not send `ogg`, `opus`, or `flac` to MiMo. Those are local output requests, not API-native formats.

## Audio Format Invariants

File extension and file contents must agree.

- Native `mp3` requests produce `.mp3`.
- Native `wav` requests produce `.wav`.
- Requested `ogg` or `opus` first produces a temporary MP3, then ffmpeg writes `.ogg` with `libopus`.
- Requested `flac` first produces a temporary WAV, then ffmpeg writes `.flac`.
- If ffmpeg is unavailable or conversion fails, return a real MP3/WAV path. Never rename source bytes to a false extension.

For OGG voice delivery, ffmpeg arguments must continue to produce:

- OGG container;
- Opus audio codec;
- mono audio;
- 24 kHz sample rate.

`voice_compatible` remains `True`. Hermes can make one additional conversion attempt when the provider returns a non-OGG fallback.

## ffmpeg Resolution

Resolution order:

1. `MIMO_TTS_FFMPEG`
2. `shutil.which("ffmpeg")`
3. `HERMES_HOME/bin/ffmpeg.exe` on Windows, or `HERMES_HOME/bin/ffmpeg` elsewhere

The installer may copy a user-supplied ffmpeg binary into the managed Hermes bin directory. Do not download or redistribute ffmpeg binaries in this repository without a separate licensing and supply-chain review.

## Model Scope

Version 1.0 supports only `mimo-v2.5-tts`.

Do not add `mimo-v2.5-tts-voicedesign` or `mimo-v2.5-tts-voiceclone` to `list_models()` until their distinct payload and artifact flows have dedicated tests. The base model sends `audio.voice`; Voice Design rejects that field.

## Installation Invariants

`install.ps1` must:

1. Resolve Hermes CLI without assuming a global PATH entry.
2. Back up `config.yaml`.
3. Back up an installed plugin before replacement.
4. Copy only `plugin/` into `HERMES_HOME/plugins/xiaomi-mimo-tts`.
5. Enable the plugin through Hermes CLI.
6. Set:
   - `tts.provider = xiaomi-mimo`
   - `tts.voice`
   - `tts.model = mimo-v2.5-tts`
   - `tts.output_format = ogg`
7. Restart Gateway unless `-NoRestart` is used.

The installer must never print an API key.

## Tests

Run with Hermes Python so `agent.tts_provider` is importable:

```powershell
$python = Join-Path $env:HERMES_HOME 'hermes-agent\venv\Scripts\python.exe'
& $python -B -m unittest discover -s tests -v
```

Required offline cases:

- registration metadata and voice catalog;
- native MP3 request and write;
- OGG conversion path;
- missing-ffmpeg fallback retains real MP3 contents and extension;
- unsupported model rejection;
- malformed API response;
- safe HTTP error handling without credentials.

Live API tests are opt-in because they consume quota. Keep live test text short and never print request headers.

Before release:

1. Parse every Python file.
2. Parse `install.ps1` with the PowerShell parser.
3. Run unit tests.
4. Run an ffmpeg container/codec check.
5. Install into an isolated Hermes home or the user's approved live home.
6. Confirm `hermes plugins list` and `hermes config get tts`.
7. Generate one short live sample.
8. Verify the result reports OGG and Opus.
9. Restart Gateway and confirm it is running.
10. Scan all tracked files for credentials, chat IDs, tokens, logs, and generated audio.

## Security

- Error messages may include HTTP status and provider error text, but never Authorization headers.
- Limit provider error bodies before returning them.
- Do not publish local session transcripts verbatim.
- Do not publish user names, Feishu IDs, chat IDs, OAuth codes, API keys, or local generated speech content.
- `.env.example` contains placeholders only.

## Release

Update both:

- `plugin/plugin.yaml` version
- README version references, if any

Keep `docs/origin-and-migration.md` sanitized. It documents design provenance, not private conversation content.

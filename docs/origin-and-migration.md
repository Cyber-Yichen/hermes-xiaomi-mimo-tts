# Origin and Migration Notes

This document reconstructs how the original local MiMo TTS integration was developed and explains why the published plugin differs from that prototype.

No credentials, Feishu identifiers, OAuth codes, private names, or private message contents are included.

## Evidence Reviewed

The reconstruction used local artifacts from June 29-30, 2026:

- Hermes message history in `HERMES_HOME/state.db`;
- `HERMES_HOME/documents/mimo-tts-hermes-tutorial.md`;
- `HERMES_HOME/scripts/mimo-tts-provider.py`;
- `HERMES_HOME/scripts/mimo-tts.cmd`;
- the active TTS section in `HERMES_HOME/config.yaml`;
- Hermes `TTSProvider`, TTS dispatch, and Feishu media-routing source.

## Development Timeline

### 1. The first request used Edge TTS

Hermes initially called its built-in `text_to_speech` tool and produced an MP3 through Edge TTS. The assistant incorrectly concluded that Xiaomi MiMo did not provide TTS.

The user pointed it back to MiMo V2.5 TTS documentation.

### 2. The API surface was discovered

The working MiMo integration was not `/v1/audio/speech`.

It used:

```text
POST /v1/chat/completions
```

The synthesis text had to be placed in an `assistant` message. MiMo returned Base64 audio under:

```text
choices[0].message.audio.data
```

### 3. A Hermes command provider was created

The prototype added:

- `mimo-tts-provider.py`
- `mimo-tts.cmd`
- a `tts.providers.mimo` command-provider block

The command used Hermes placeholders:

```text
{text_path} {output_path} {voice}
```

Hermes writes the requested text to a temporary UTF-8 file, so the script read `text_path` rather than expecting the full text as a command-line argument.

### 4. Feishu delivery required OGG/Opus

WAV and MP3 were delivered as ordinary files. A native Feishu voice bubble required:

- an `.ogg` or `.opus` extension;
- an OGG container;
- Opus audio;
- Hermes Feishu media routing to upload as `file_type=opus` and send `msg_type=audio`.

Hermes command-provider configuration accepted `ogg`, but not a standalone `opus` output format. The prototype therefore selected `ogg` and used ffmpeg with `libopus`.

### 5. The first stable demonstration succeeded

After switching from `opus` to `ogg`, restarting Gateway, and producing an actual OGG/Opus file, a Feishu voice bubble was received successfully.

The working conceptual pipeline was:

```text
MiMo API -> WAV -> ffmpeg -> OGG/Opus -> Hermes MEDIA -> Feishu audio message
```

### 6. Token Plan and SDK failures appeared later

A later request exposed two additional problems:

1. The standard API account returned HTTP 402, while the Token Plan endpoint succeeded.
2. The OpenAI SDK failed to import `pydantic_core` inside the Hermes runtime.

The prototype was changed to:

- prefer `XIAOMI_TOKEN_PLAN_API_KEY` and `XIAOMI_TOKEN_PLAN_BASE_URL`;
- call the HTTP endpoint with `requests`;
- remove the OpenAI SDK dependency.

### 7. The final local wrapper introduced a format bug

The later batch wrapper requested MP3 when Hermes asked for `.ogg`, but wrote those MP3 bytes directly to the `.ogg` destination.

That produced:

```text
filename: voice.ogg
contents: MP3
```

The extension was sufficient to trigger Feishu's Opus upload route, but the file was not valid OGG/Opus. This is not safe to publish.

## Published Plugin Design

The published plugin keeps the successful findings and removes the fragile parts:

| Prototype | Published plugin |
| --- | --- |
| Command provider and `.cmd` wrapper | Native Hermes Python `TTSProvider` |
| OpenAI SDK, later `requests` | Python standard-library `urllib` |
| Hardcoded `D:\env\hermes` | `HERMES_HOME` and portable paths |
| Environment parsing in a child process | Same-process provider with `.env` fallback |
| Standard API only, then ad hoc Token Plan | Deterministic credential-pair priority |
| Possible MP3 bytes under `.ogg` | ffmpeg-verified OGG/Opus or honest MP3 fallback |
| Machine-specific script logs | No synthesis text or credential logging |
| Provider name `mimo` | Provider name `xiaomi-mimo` to avoid old config collision |

## Why the Feishu Adapter Is Not Patched

The reviewed Hermes version already routes `.ogg` and `.opus` through:

```text
file_type=opus
msg_type=audio
```

The MiMo plugin only needs to return a valid OGG/Opus file and a normal Hermes media result. It does not need direct Feishu credentials or a source patch.

## Deliberate Scope

The historical conversation also tested `mimo-v2.5-tts-voicedesign`. That model rejects the base model's `audio.voice` field and uses a different request contract.

Version 1.0 publishes only the proven base model:

```text
mimo-v2.5-tts
```

Voice Design and Voice Clone should be added only after their payloads, output artifacts, and Hermes configuration surfaces have separate tests.

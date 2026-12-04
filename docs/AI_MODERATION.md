# PULSE-GUARD AI moderation

## AI engine

PULSE-GUARD uses OpenAI's dedicated `omni-moderation-latest` model for text safety checks. For messages containing URLs, it also uses the configured `PULSE_AI_MODEL` classifier to assess clear spam, scams, phishing, and malware links. The URL classifier defaults to `gpt-4o-mini`.

## Enable the real AI classifier

Add this variable in Railway → the PULSE-GUARD service → Variables:

- `OPENAI_API_KEY`: an API key from an OpenAI API project.

Optional variables:

- `PULSE_AI_MODEL`: defaults to `gpt-4o-mini` for URL-risk classification.
- `PULSE_AI_TIMEOUT_SECONDS`: defaults to `7`.

Do not paste the API key into Telegram or GitHub source code. Add it only as a Railway variable. The moderation endpoint is free to use according to OpenAI's current documentation; URL-risk classification uses model tokens and may incur API charges.

The security panel includes an AI moderation toggle. If the key is missing, the panel shows that the AI provider is not configured and the AI toggle cannot be enabled. Existing local anti-spam and anti-flood checks continue to work without the key.

## What the AI does

When enabled and configured, the dedicated moderation model analyzes each text message or caption that reaches the moderation stage. For messages containing URLs, a second cautious classifier checks for clear unsolicited spam, scams, phishing, and malware. High-confidence matches are deleted; the AI does not automatically ban or mute a person based on a model guess.

The AI receives message text only; it is not sent Telegram user IDs, phone numbers, profile photos, or other account identifiers. This implementation does not currently inspect images, video, audio, or account bios.

## Telegram account limits

Telegram's Bot API exposes whether an account is a Telegram bot through the `is_bot` field. The security panel's bot-removal option defaults to enabled and removes newly joined non-admin Telegram bot accounts. Bot accounts that are group administrators are protected. The manual ban and kick commands can target non-admin bot accounts too.

Telegram does not expose a reliable field that tells a bot whether a human account uses an unofficial client, is fake, was created with a virtual number, or when it was created. A normal user account cannot be labelled fake with certainty from its name, username, bio, or lack of a profile photo. The AI therefore does not pretend to verify those things or automatically remove human accounts based on weak profile signals.

## Permissions and privacy

The bot needs permission to delete messages and restrict/ban members for the corresponding actions. Only message text is sent to the AI provider for moderation. Do not enable external AI analysis for a group unless the group owner/admins are comfortable with that data processing. OpenAI's moderation endpoint documentation states it supports text and images; this bot currently sends text only.

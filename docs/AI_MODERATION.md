# PULSE-GUARD AI moderation

## Enable the real AI classifier

Add this variable in Railway → the PULSE-GUARD service → Variables:

- `OPENAI_API_KEY`: an API key from an OpenAI API project.

Optional variables:

- `PULSE_AI_MODEL`: defaults to `gpt-4o-mini`.
- `PULSE_AI_TIMEOUT_SECONDS`: defaults to `7`.

Do not paste the API key into Telegram or GitHub source code. Add it only as a Railway variable.

The security panel includes an AI moderation toggle. If the key is missing, the panel shows that the AI provider is not configured and the AI toggle cannot be enabled. Existing local anti-spam and anti-flood checks continue to work without the key.

## What the AI does

When enabled and configured, the AI analyzes each text message or caption that reaches the moderation stage. It classifies content as normal, spam, scam, phishing, malware, harassment, threat, sexual content, or other. Only high-confidence results (at least 0.94) are automatically deleted. The AI does not automatically ban or mute a person based on a model guess.

The AI receives the message text only; it is not sent Telegram user IDs, phone numbers, profile photos, or other account identifiers.

## Telegram account limits

Telegram's Bot API exposes whether an account is a Telegram bot through the `is_bot` field. The security panel's bot-removal option defaults to enabled and removes newly joined non-admin Telegram bot accounts. Bot accounts that are group administrators are protected. The manual ban and kick commands can now target non-admin bot accounts too.

Telegram does not expose a reliable field that tells a bot whether a human account uses an unofficial Telegram client, is fake, was created with a virtual number, or when it was created. A normal user account cannot be labelled fake with certainty from its name, username, bio, or lack of a profile photo. The AI therefore does not pretend to verify those things or automatically remove human accounts based on weak profile signals.

## Permissions and cost

The bot needs permission to delete messages and restrict/ban members for the corresponding actions. AI classification makes an external API request for each eligible text message while enabled; usage may incur API charges and depends on the configured API project's quota and billing.

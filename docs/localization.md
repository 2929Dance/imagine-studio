# Localization

The interface includes English, German, Spanish, French, Hindi, Indonesian, Japanese, Korean, Brazilian Portuguese, Russian, Simplified Chinese and Traditional Chinese.

## Adding a locale

1. Create `frontend/src/i18n/<locale>.ts`.
2. Use `en.ts` as the key reference.
3. Export a catalog satisfying `Record<MessageKey, Message>`.
4. Register the locale and native-language label in `frontend/src/i18n/messages.ts`.
5. Preserve named placeholders such as `{name}` and `{count}`.
6. Run `npm --prefix frontend run test:i18n` and `npm --prefix frontend run build`.

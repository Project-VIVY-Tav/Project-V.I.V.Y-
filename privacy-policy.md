---
permalink: /privacy-policy/
---
# Privacy Policy — Project V.I.V.Y

**Last Updated:** January 3, 2027  
**Project Owner:** R_a_y / Project V.I.V.Y (TavMedia)  
**Contact:** tavernmedia.hq@gmail.com  
**Support Server:** https://discord.gg/Cb4DSjU5q6

Project V.I.V.Y ("V.I.V.Y", "the Bot", "we", "us") is an independent, non-commercial free beta Discord bot project operated under the pseudonym R_a_y / Project V.I.V.Y (TavMedia). This Privacy Policy explains what information V.I.V.Y processes, why it is processed, and how it is handled when you interact with the Bot on Discord.

By using V.I.V.Y, you agree to this Privacy Policy.

## 1. Information We Process

### a) Discord User IDs and Daily Quota Records
To enforce daily usage limits and generate aggregate telemetry, we store the following in a local SQLite database (`vivy.db`):
- Your Discord **User ID**
- The **UTC date** of usage (`day_utc`)
- The **number of queries** used on that date (`count`)

We do **not** store your Discord username, display name, email address, IP address, or profile metadata in our database.

### b) Message Content
V.I.V.Y processes message content only when:
- You invoke the `/ask` slash command; or
- You mention V.I.V.Y (or the server-assigned V.I.V.Y role); or
- You reply to a message authored by V.I.V.Y.

When one of these triggers occurs:
- Your prompt text is sent to the AI model to generate a reply.
- If you are replying to a message, up to 500 characters of the referenced message (with any quota footer and bot mention tags removed) may be included transiently as context for that single request.
- The Bot may add a 🪻 reaction when a message contains the word "vivy". No message content is saved to our database for this feature.
- Message content is processed **transiently** to generate a response and is **not permanently stored** in our database.

### c) Server Context and Custom Emojis
While V.I.V.Y is running in a server, Discord provides live server information such as:
- Server member count (for `/stats`)
- The server's bot role / mentions (to detect when V.I.V.Y is pinged)
- Usable custom emoji names and IDs (to personalize replies)

This information is read from Discord in real time and is **not saved** to our database, except that `/stats` displays aggregate server counts, aggregate member reach, and total logged query counts.

### d) Technical and Error Logs
If an error occurs during a request or command, the Bot may write technical log entries (such as exception type, diagnostic traceback, and timestamps) to standard system logs for debugging and reliability monitoring. We do not keep permanent conversation transcripts.

## 2. How We Use Information
We use the information described above solely to:
- Enforce per-user and global daily quota limits
- Refund a quota credit automatically if a request fails before delivery
- Generate and deliver AI responses via `/ask` and mention/reply interactions
- Display aggregate usage telemetry through the `/stats` command
- Maintain service reliability, prevent abuse, and debug errors

We do **not** sell, rent, trade, or share your data for advertising purposes.

## 3. Third-Party Services
V.I.V.Y relies on third-party platforms and APIs:
- **Discord** — for authentication, servers, messages, commands, mentions, and replies. Discord's Terms of Service and Privacy Policy apply to your use of Discord.
- **Google Gemini API** — user prompts and relevant reply context are sent to Google's Gemini API (`google-genai`) to generate responses. Google's API terms and privacy policy apply to that processing.

Do not send passwords, financial data, government IDs, medical information, or other sensitive personal data to V.I.V.Y.

## 4. Data Retention and Deletion
Daily quota records (`user_id`, `day_utc`, `count`) are retained for quota enforcement and aggregate `/stats` statistics. If you request deletion of your stored quota record(s), contact us at **tavernmedia.hq@gmail.com** or open a request in our support server **https://discord.gg/Cb4DSjU5q6**. We will make reasonable efforts to delete or anonymize your stored record, though non-identifying aggregate totals may remain.

## 5. Children's Privacy
V.I.V.Y is available only to users who meet Discord's minimum age requirements in their jurisdiction. We do not knowingly collect data from users below Discord's permitted age threshold.

## 6. Security
We use reasonable technical measures to protect stored data and restrict access to the hosting environment. However, V.I.V.Y is a free beta service provided without guarantees of absolute security. Please avoid sharing sensitive personal information in prompts.

## 7. International Processing
Because Discord and Google Gemini API operate globally, prompts and Discord data may be processed on servers located outside your country.

## 8. Changes to This Policy
We may update this Privacy Policy as V.I.V.Y evolves. Changes will be reflected by updating the "Last Updated" date above. Continued use of the Bot after changes means you accept the updated policy.

## 9. Contact
Project Owner: R_a_y / Project V.I.V.Y (TavMedia)  
Email: tavernmedia.hq@gmail.com  
Support Server: https://discord.gg/Cb4DSjU5q6

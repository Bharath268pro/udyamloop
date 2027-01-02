# Deploying the UdyamiSaathi demo

Status: **proposed, not yet deployed.** The `Dockerfile` has not been built on the team's machines yet.

The demo should be open only to the team and the judges' link, not to the public.

## Settings

| Variable | Value | Why |
|---|---|---|
| `UDYAMLOOP_INVITE_CODE` | a code shared only with the team | Sign-up needs it, so strangers cannot create accounts |
| `UDYAMLOOP_SECURE_COOKIES` | `1` (set in the image) | Sign-in cookie sent only over HTTPS |
| `DATABASE_URL` | `sqlite:////data/udyamloop.db` (set in the image) | Keep `/data` on a persistent disk, or accounts vanish on restart |
| `ANTHROPIC_API_KEY` | from the host's secret settings, never in the repository | Lets Claude reword lesson examples; without it the fixed wording is shown |
| `UDYAMLOOP_LIVE_MARKET` | `1` (default) or `0` | With `1`, the server reads Agmarknet and frankfurter.dev for the market page; nothing about owners is sent |

## Steps (any host that runs a Dockerfile, such as AWS Lightsail containers, Render, Railway or Fly.io)

1. Create a web service from this repository; the host builds the `Dockerfile`.
2. Attach a persistent disk at `/data`.
3. Set the variables above in the host's settings. Put the API key in its secret store.
4. Open the site over HTTPS, sign up with the invite code, and tick the sample stall.
5. Walk the loop on a phone: quick check, lesson, test, today's card, enter a day.

## Limits to say in the deck

- One small server and SQLite: fine for a demo, not for many owners.
- On a host without a persistent disk (such as Lightsail container services), accounts reset when the app is redeployed or restarted.
- No password reset by email, no limit on sign-in attempts.
- Lessons and questions are AI drafts awaiting the team's review; Hindi lessons are not written.

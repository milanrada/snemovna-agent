# Testing with invited people

The chat runs on your computer, and a tunnel gives it a public address. A tunnel is a program that connects your computer to a server on the internet, and that server passes the requests on. Nothing has to be opened in your router.

## Before

1. Install the tunnel, `cloudflared` (on a Mac: `brew install cloudflared`). A temporary address needs no account.
2. Put a key into `.env`, so the link stays the same if you restart the chat: `ACCESS_KEY=` and at least 16 characters: letters without accents, digits, `-` or `_`. `openssl rand -hex 16` makes one.
3. Get the newest data: `uv run -m snemovna.update`.

## During

1. Keep the computer awake: plug in a laptop and leave its lid open.
2. In one terminal: `uv run -m snemovna.server`
3. In another one: `cloudflared tunnel --url http://127.0.0.1:8000`. It prints an address that ends with `trycloudflare.com`.
4. Try the link yourself first, on a phone without Wi-Fi: the address, then `/#` and the key.
5. Send the link to the testers. Everybody who has it can ask, up to the daily limit (`DAILY_LIMIT_DOLLARS`).

The address is new each time the tunnel starts. Cloudflare passes the traffic on, so it could technically read it.

## After

1. Stop both programs with Ctrl+C. Then nobody can get in.
2. `uv run -m snemovna.report web` shows the number of questions, the cost, the speed and what the checks found.
3. Read every answer and compare it with its sources. Serious mistakes get fixed: a wrong fact, an invented person or a verdict of our own.

## What to tell the testers

> Zkoušíme chat, který odpovídá na otázky o Poslanecké sněmovně z oficiálních záznamů. Zeptejte se prosím na 5 až 10 věcí, které vás opravdu zajímají. Pokud je odpověď špatně nebo vám nepomohla, napište mi otázku a co na ní bylo špatně. Odpovědi píše umělá inteligence a otázky se ukládají, proto do nich nepište osobní údaje. Odkaz prosím neposílejte dál.

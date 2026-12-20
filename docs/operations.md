# Operating the product container

For `TABBY_MODE=product` (decisions 177-185). The showcase container needs none of this:
it resets itself every night.

## Run it

```
docker run -d --name tabby -p 8000:8000 -v tabby-data:/app/data \
  -e FIREBASE_PROJECT_ID=... -e FIREBASE_API_KEY=... -e FIREBASE_AUTH_DOMAIN=... tabby
```

Product data (the app database, the payment service's database, every settle-up's run
database) lives in `/app/data`; the volume keeps it across restarts and new images. Use
a named volume (it copies the image's ownership of the folder). A bind mount has to be
writable by uid 10001.

`TABBY_MODE=product` is the default. Without the three Firebase variables the container
exits at once and its log names them.

## Backups

Every night at `BACKUP_HOUR_UTC` (default 10), `serve.py` stops the app cleanly, copies
the data, and starts it again: about 10 seconds. The copy goes to
`data/backups/<UTC timestamp>/` with `app.db`, `service.db` and `runs/`. The newest
`BACKUP_KEEP` (default 7) are kept. These are on the same volume as the data: copy them
somewhere else too (the host's volume snapshots, or `docker cp`).

Why stop the app first: the three kinds of database change independently, so a copy
taken while the app runs could mix moments. Stopped, nothing writes, and all of them are
copied at one instant.

## Restore

1. Stop the container: `docker stop tabby`.
2. Pick a folder in `data/backups/`. Copy its `app.db`, `service.db` and `runs/` over the
   same names in `data/` (delete the current `runs/` first so no newer run database
   remains). Leave the `backups/` folder alone.
3. Start it: `docker start tabby`.

Why this is safe for settle-ups: `service.db` and the run databases in one backup come
from the same instant. If a settle-up was mid-send then, the start-up auto-resume
(`AUTO-RESUME: settle-up N` in the log) restarts its runner, which retries the
interrupted payment with the token it saved. The service answers from its saved copy of
that token, so nobody is asked twice.

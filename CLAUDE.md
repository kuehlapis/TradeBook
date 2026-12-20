# Rules for Claude

## Never read `.env`
- Never open, print, search, copy or edit `.env` or any `.env.*` file, with any tool, shell command or script. The only exception is `.env.example`, which has no secrets.
- Don't run commands that print these values, such as `docker compose config` or dumping environment variables.
- Don't run commands that rewrite `.env`, such as `neon env pull` or `neon init`. Ask the user to run them.
- To learn which settings exist, read `.env.example`. If a value needs adding or changing, tell the user which line to edit.
- Never ask the user to paste a secret into chat.

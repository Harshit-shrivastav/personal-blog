# Personal blog

A small personal blog: Flask, Postgres, markdown rendered on the server, and a plain
old-web interface. Posts are written and edited in a browser at `/admin`, stored in
Postgres, and served as HTML. No build step, no JavaScript needed to read anything.

Live: https://blog.iamharshit.serv00.net/

## Writing a post

1. Open `/admin` and sign in.
2. Press **New post**.
3. Fill in the title, leave the slug empty unless you want a specific URL, write the
   post in markdown, and press **Preview** to see it rendered next to the editor.
4. **Save draft** keeps it private. **Publish** makes it live at `/posts/<slug>/`.

The description field is what search engines and the home page list show. Leave it
empty and the first line of the post is used instead.

## Routes

| Route | What it is |
| --- | --- |
| `/` | Home page: published posts, newest first |
| `/posts/<slug>/` | A single post |
| `/feed.xml` | RSS feed of published posts |
| `/sitemap.xml` | Sitemap, generated from the published posts |
| `/robots.txt` | Points crawlers at the sitemap, keeps them out of `/admin` |
| `/admin` | Sign in, list posts, create, edit, delete |
| anything else | 404 page |

Every page carries its own title, meta description, canonical URL, Open Graph and
Twitter tags, and posts carry JSON-LD `BlogPosting` (the home page carries `WebSite`).

## Layout

```
app.py             Flask app: routes, admin, auth, markdown rendering
schema.sql         Postgres schema (posts, login_attempts, images)
migrate_sqlite.py  One-off import of the old SQLite database and its image files
templates/         Jinja templates (public pages in templates/, admin in templates/admin/)
static/            style.css and favicon.svg
requirements.txt   Flask, Werkzeug, Markdown, psycopg, gunicorn, pinned
```

Post images are stored in the `images` table and served from `/media/<name>`,
because the host gives the app a read-only filesystem. An upload therefore
survives a restart and a redeploy.

## Running it locally

Needs a Postgres database. Locally that can be any instance, for example
`createdb blog`.

```
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
export DATABASE_URL=postgresql://localhost/blog
export BLOG_SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_urlsafe(48))")
export BLOG_ADMIN_USER=admin
export BLOG_ADMIN_PASSWORD_HASH=$(./.venv/bin/python -c "from werkzeug.security import generate_password_hash as g;print(g('change-me'))")
export BLOG_COOKIE_SECURE=0
./.venv/bin/python -c "from app import app; app.run(port=8000)"
```

The tables are created on first start from `schema.sql`.

## Settings

Everything secret comes from the environment, and on the server it lives in
`.env` next to `app.py` (not in git):

| Variable | Meaning |
| --- | --- |
| `BLOG_SECRET_KEY` | Session signing key |
| `BLOG_ADMIN_USER` | Admin username |
| `BLOG_ADMIN_PASSWORD_HASH` | Werkzeug hash of the admin password |
| `BLOG_BASE_URL` | Public base URL used for canonical links, feed and sitemap |
| `BLOG_COOKIE_SECURE` | `1` when served over HTTPS, `0` for local HTTP |
| `DATABASE_URL` | Postgres connection string (`BLOG_DATABASE_URL` also works) |

## Deploying (Leapcell)

The site runs as a Leapcell service built from this repository, with a Leapcell
Postgres database attached.

| Setting | Value |
| --- | --- |
| Runtime | Python |
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn -w 2 -b :8080 app:app` |
| Port | `8080` |

Environment: `DATABASE_URL`, `BLOG_SECRET_KEY`, `BLOG_ADMIN_USER`,
`BLOG_ADMIN_PASSWORD_HASH`, `BLOG_BASE_URL`, `BLOG_COOKIE_SECURE=1`.

Every push to the deployed branch rebuilds and redeploys. The filesystem is
read-only apart from `/tmp`, so nothing is written to disk: posts and images
live in Postgres.

Moving the old SQLite data in (once):

```
DATABASE_URL=... python3 migrate_sqlite.py /path/to/blog.db /path/to/media
```

## Notes

- One admin user. The password is a Werkzeug hash in the environment, the session
  cookie is signed with `BLOG_SECRET_KEY` and is HTTP-only, SameSite=Lax, and Secure
  in production.
- `/kaithhealth` answers `ok` so the host can tell the app is listening.
- Login is rate limited: five wrong attempts from one address blocks that address for
  15 minutes.
- Every admin form carries a CSRF token tied to the session.
- Post bodies are stored as markdown and rendered with `python-markdown`
  (fenced code, tables, lists, heading anchors). The post title is the page's only
  `h1`; a `#` heading inside a post renders as an `h2`.

# Personal blog

A small personal blog: Flask, SQLite, markdown rendered on the server, and a plain
old-web interface. Posts are written and edited in a browser at `/admin`, stored in
SQLite, and served as HTML. No build step, no JavaScript needed to read anything.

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
app.py            Flask app: routes, admin, auth, markdown rendering
passenger_wsgi.py Passenger entry point; loads .env then imports app
schema.sql        SQLite schema (posts, login_attempts)
templates/        Jinja templates (public pages in templates/, admin in templates/admin/)
static/           style.css and favicon.svg
requirements.txt  Flask, Werkzeug, Markdown, pinned
```

## Running it locally

```
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
export BLOG_SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_urlsafe(48))")
export BLOG_ADMIN_USER=admin
export BLOG_ADMIN_PASSWORD_HASH=$(./.venv/bin/python -c "from werkzeug.security import generate_password_hash as g;print(g('change-me'))")
export BLOG_COOKIE_SECURE=0
./.venv/bin/python -c "from app import app; app.run(port=8000)"
```

The database is created on first start at `data/blog.db` unless `BLOG_DB` points
somewhere else.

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
| `BLOG_DB` | Path to the SQLite file |

## Deploying (Serv00)

The site runs as a Python (Passenger) website on Serv00, so the app lives in
`public_python/` inside the domain directory:

```
/usr/home/Iamharshit/domains/blog.iamharshit.serv00.net/public_python/
    app.py, passenger_wsgi.py, schema.sql, templates/, public/static/, .env, data/blog.db
```

To ship a change: copy the files over, then restart the app.

```
devil www restart blog.iamharshit.serv00.net
```

The virtualenv is at `/usr/home/Iamharshit/.virtualenvs/blog`; after changing
`requirements.txt`, install with `~/.virtualenvs/blog/bin/pip install -r requirements.txt`.

## Notes

- One admin user. The password is a Werkzeug hash in the environment, the session
  cookie is signed with `BLOG_SECRET_KEY` and is HTTP-only, SameSite=Lax, and Secure
  in production.
- Login is rate limited: five wrong attempts from one address blocks that address for
  15 minutes.
- Every admin form carries a CSRF token tied to the session.
- Post bodies are stored as markdown and rendered with `python-markdown`
  (fenced code, tables, lists, heading anchors). The post title is the page's only
  `h1`; a `#` heading inside a post renders as an `h2`.

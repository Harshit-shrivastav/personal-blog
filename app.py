"""Personal blog. Flask, SQLite, markdown rendered on the server."""
import datetime
import html
import json
import os
import re
import secrets
import sqlite3
import time
import unicodedata

import markdown as md_lib
from flask import (Flask, Response, abort, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

SITE = {
    'title': 'Harshit Shrivastav',
    'tagline': 'Notes on things I build and study.',
    'description': ('Personal blog of Harshit Shrivastav: notes on machine '
                    'learning, small apps, and what I am learning.'),
    'author': 'Harshit Shrivastav',
    'language': 'en',
    'github': 'https://github.com/Harshit-shrivastav',
}

FEED_LIMIT = 20
POSTS_PER_PAGE = 20
LOGIN_WINDOW = 900
LOGIN_MAX_FAILS = 5


# ---------------------------------------------------------------- helpers

def now_ist():
    return datetime.datetime.now(IST)


def today_iso():
    return now_ist().date().isoformat()


def now_iso():
    return now_ist().replace(microsecond=0).isoformat()


def db_path():
    return os.environ.get('BLOG_DB') or os.path.join(BASE_DIR, 'data', 'blog.db')


def get_db():
    if 'db' not in g:
        directory = os.path.dirname(db_path())
        if directory:
            os.makedirs(directory, exist_ok=True)
        conn = sqlite3.connect(db_path(), timeout=5)
        conn.row_factory = sqlite3.Row
        g.db = conn
    return g.db


def close_db(exc=None):
    conn = g.pop('db', None)
    if conn is not None:
        conn.close()


def init_db():
    directory = os.path.dirname(db_path())
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(db_path(), timeout=15)
    with open(os.path.join(BASE_DIR, 'schema.sql'), encoding='utf-8') as handle:
        conn.executescript(handle.read())
    conn.execute('PRAGMA journal_mode = WAL')
    conn.commit()
    conn.close()


def slugify(value):
    value = unicodedata.normalize('NFKD', str(value)).encode('ascii', 'ignore').decode('ascii')
    value = value.lower()
    value = re.sub(r'[^a-z0-9]+', '-', value).strip('-')
    value = re.sub(r'-{2,}', '-', value)
    return value[:80].strip('-')


def unique_slug(db, slug, post_id=None):
    candidate = slug
    n = 2
    while True:
        row = db.execute('SELECT id FROM posts WHERE slug = ?', (candidate,)).fetchone()
        if row is None or (post_id is not None and row['id'] == post_id):
            return candidate
        candidate = '%s-%d' % (slug, n)
        n += 1


def strip_markdown(text, limit=160):
    text = re.sub(r'```.*?```', ' ', text or '', flags=re.S)
    text = re.sub(r'`([^`]*)`', r'\1', text)
    text = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', text)
    text = re.sub(r'\[([^\]]*)\]\([^)]*\)', r'\1', text)
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.M)
    text = re.sub(r'[*_>#-]+', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(' ', 1)[0]
    return cut.rstrip(',.;:') + '...'


def render_markdown(text):
    md = md_lib.Markdown(extensions=['fenced_code', 'tables'], output_format='html5')
    html_out = md.convert(text or '')
    # The post title is the page's only h1, so a '#' heading in the body becomes an h2.
    html_out = re.sub(r'<h1(\s[^>]*)?>(.*?)</h1>', r'<h2\1>\2</h2>', html_out, flags=re.S)
    # Tables scroll inside their own box instead of stretching the page on a phone.
    html_out = html_out.replace('<table>', '<div class="table-wrap"><table>')
    html_out = html_out.replace('</table>', '</table></div>')
    return html_out


def pretty_date(iso):
    try:
        parsed = datetime.date.fromisoformat(iso)
    except (TypeError, ValueError):
        return iso or ''
    return '%s %d, %d' % (parsed.strftime('%B'), parsed.day, parsed.year)


def jsonld(data):
    return json.dumps(data, ensure_ascii=False, indent=None).replace('<', '\\u003c')


def site_url():
    configured = os.environ.get('BLOG_BASE_URL', '').rstrip('/')
    if configured:
        return configured
    return request.url_root.rstrip('/')


def absolute(path):
    return site_url() + path


def admin_user():
    return os.environ.get('BLOG_ADMIN_USER', 'admin')


def admin_hash():
    value = os.environ.get('BLOG_ADMIN_PASSWORD_HASH', '')
    if not value:
        raise RuntimeError('BLOG_ADMIN_PASSWORD_HASH is not set')
    return value


def csrf_token():
    token = session.get('csrf')
    if not token:
        token = secrets.token_urlsafe(32)
        session['csrf'] = token
    return token


def check_csrf():
    sent = request.form.get('csrf', '')
    expected = session.get('csrf', '')
    if not expected or not sent or not secrets.compare_digest(sent, expected):
        abort(400)


def client_ip():
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.remote_addr or 'unknown'


def too_many_failures(ip):
    since = int(time.time()) - LOGIN_WINDOW
    row = get_db().execute(
        'SELECT COUNT(*) AS c FROM login_attempts WHERE ip = ? AND ok = 0 AND ts > ?',
        (ip, since)).fetchone()
    return row['c'] >= LOGIN_MAX_FAILS


def login_required(view):
    from functools import wraps

    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('admin'):
            return redirect(url_for('admin_login', next=request.path))
        return view(*args, **kwargs)
    return wrapped


# ------------------------------------------------------------------- app

def create_app():
    app = Flask(__name__, static_folder='public/static', static_url_path='/static')
    secret = os.environ.get('BLOG_SECRET_KEY', '')
    if not secret:
        raise RuntimeError('BLOG_SECRET_KEY is not set')
    app.config.update(
        SECRET_KEY=secret,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.environ.get('BLOG_COOKIE_SECURE', '1') == '1',
        PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=12),
        MAX_CONTENT_LENGTH=512 * 1024,
    )
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.teardown_appcontext(close_db)
    init_db()

    @app.context_processor
    def inject():
        return {'site': SITE, 'base_url': site_url(), 'csrf_token': csrf_token,
                'pretty_date': pretty_date, 'current_year': now_ist().year}

    @app.after_request
    def headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        response.headers.setdefault('X-Frame-Options', 'SAMEORIGIN')
        return response

    # ------------------------------------------------------------ public

    @app.get('/')
    @app.get('/page/<int:page>/')
    def index(page=1):
        if page < 1:
            abort(404)
        cursor = get_db().execute(
            "SELECT slug, title, description, published_at FROM posts "
            "WHERE status = 'published' ORDER BY published_at DESC, id DESC "
            "LIMIT ? OFFSET ?", (POSTS_PER_PAGE + 1, (page - 1) * POSTS_PER_PAGE))
        posts = []
        for row in cursor.fetchmany(POSTS_PER_PAGE):
            posts.append({
                'slug': row['slug'],
                'title': row['title'],
                'date': row['published_at'],
                'excerpt': row['description'],
            })
        has_more = cursor.fetchone() is not None
        data = {
            '@context': 'https://schema.org',
            '@type': 'WebSite',
            'name': SITE['title'],
            'url': absolute('/'),
            'description': SITE['description'],
            'inLanguage': SITE['language'],
            'author': {'@type': 'Person', 'name': SITE['author']},
        }
        if page == 1:
            page_title = SITE['title']
            canonical = absolute('/')
        else:
            page_title = '%s - page %d' % (SITE['title'], page)
            canonical = absolute('/page/%d/' % page)
        return render_template('index.html', posts=posts, page=page, has_more=has_more,
                               page_title=page_title,
                               page_description=SITE['description'],
                               canonical=canonical,
                               og_type='website',
                               jsonld=jsonld(data))

    @app.get('/posts/<slug>/')
    def post_page(slug):
        row = get_db().execute(
            "SELECT * FROM posts WHERE slug = ? AND status = 'published'", (slug,)).fetchone()
        if row is None:
            abort(404)
        url = absolute('/posts/%s/' % row['slug'])
        description = row['description'] or strip_markdown(row['body'])
        data = {
            '@context': 'https://schema.org',
            '@type': 'BlogPosting',
            'headline': row['title'],
            'description': description,
            'datePublished': row['published_at'],
            'dateModified': (row['updated_at'] or row['published_at'] or '')[:10],
            'inLanguage': SITE['language'],
            'url': url,
            'mainEntityOfPage': {'@type': 'WebPage', '@id': url},
            'author': {'@type': 'Person', 'name': SITE['author'], 'url': absolute('/')},
        }
        return render_template('post.html', post=row, body_html=render_markdown(row['body']),
                               page_title='%s - %s' % (row['title'], SITE['title']),
                               page_description=description,
                               canonical=url,
                               og_type='article',
                               published_at=row['published_at'],
                               jsonld=jsonld(data))

    @app.get('/feed.xml')
    def feed():
        cursor = get_db().execute(
            "SELECT slug, title, description, published_at FROM posts "
            "WHERE status = 'published' ORDER BY published_at DESC, id DESC LIMIT ?",
            (FEED_LIMIT,))
        items = []
        for row in cursor.fetchmany(FEED_LIMIT):
            link = absolute('/posts/%s/' % row['slug'])
            items.append(
                '    <item>\n'
                '      <title>%s</title>\n'
                '      <link>%s</link>\n'
                '      <guid isPermaLink="true">%s</guid>\n'
                '      <pubDate>%s</pubDate>\n'
                '      <description>%s</description>\n'
                '    </item>' % (
                    html.escape(row['title']),
                    link,
                    link,
                    _rfc822(row['published_at']),
                    html.escape(row['description'])))
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
                '  <channel>\n'
                '    <title>%s</title>\n'
                '    <link>%s</link>\n'
                '    <description>%s</description>\n'
                '    <language>%s</language>\n'
                '    <atom:link href="%s" rel="self" type="application/rss+xml"/>\n'
                '%s\n'
                '  </channel>\n'
                '</rss>\n') % (
            html.escape(SITE['title']), absolute('/'), html.escape(SITE['description']),
            SITE['language'], absolute('/feed.xml'), '\n'.join(items))
        return Response(body, mimetype='application/rss+xml')

    @app.get('/sitemap.xml')
    def sitemap():
        cursor = get_db().execute(
            "SELECT slug, published_at, updated_at FROM posts "
            "WHERE status = 'published' ORDER BY published_at DESC")
        urls = ['  <url>\n    <loc>%s</loc>\n    <changefreq>daily</changefreq>\n  </url>' % absolute('/')]
        for row in cursor.fetchmany(1000):
            lastmod = (row['updated_at'] or row['published_at'] or '')[:10]
            entry = '  <url>\n    <loc>%s</loc>' % absolute('/posts/%s/' % row['slug'])
            if lastmod:
                entry += '\n    <lastmod>%s</lastmod>' % lastmod
            entry += '\n  </url>'
            urls.append(entry)
        body = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                '%s\n</urlset>\n') % '\n'.join(urls)
        return Response(body, mimetype='application/xml')

    @app.get('/robots.txt')
    def robots():
        body = ('User-agent: *\n'
                'Disallow: /admin\n'
                'Disallow: /admin/\n'
                'Allow: /\n'
                '\n'
                'Sitemap: %s\n') % absolute('/sitemap.xml')
        return Response(body, mimetype='text/plain')

    # ------------------------------------------------------------- admin

    @app.route('/admin/login', methods=['GET', 'POST'])
    def admin_login():
        ip = client_ip()
        error = None
        status = 200
        if request.method == 'POST':
            check_csrf()
            if too_many_failures(ip):
                error = 'Too many failed attempts. Wait 15 minutes and try again.'
                status = 429
            else:
                user = request.form.get('username', '').strip()
                password = request.form.get('password', '')
                ok = bool(password) and user == admin_user() and \
                    check_password_hash(admin_hash(), password)
                db = get_db()
                db.execute('INSERT INTO login_attempts (ip, ts, ok) VALUES (?, ?, ?)',
                           (ip, int(time.time()), 1 if ok else 0))
                db.commit()
                if ok:
                    session.clear()
                    session['admin'] = True
                    session.permanent = True
                    session['csrf'] = secrets.token_urlsafe(32)
                    return redirect(url_for('admin_list'))
                error = 'Wrong username or password.'
                status = 401
        return render_template('admin/login.html', error=error,
                               page_title='Sign in - %s' % SITE['title']), status

    @app.post('/admin/logout')
    @login_required
    def admin_logout():
        check_csrf()
        session.clear()
        return redirect(url_for('index'))

    @app.get('/admin')
    @login_required
    def admin_list():
        rows = get_db().execute(
            "SELECT id, slug, title, status, published_at, updated_at FROM posts "
            "ORDER BY COALESCE(published_at, updated_at) DESC, id DESC").fetchall()
        return render_template('admin/list.html', posts=rows,
                               page_title='Posts - admin')

    def form_from_request():
        return {
            'title': request.form.get('title', ''),
            'slug': request.form.get('slug', ''),
            'description': request.form.get('description', ''),
            'date': request.form.get('date', ''),
            'body': request.form.get('body', ''),
        }

    def form_from_row(row):
        return {
            'title': row['title'],
            'slug': row['slug'],
            'description': row['description'],
            'date': row['published_at'] or today_iso(),
            'body': row['body'],
        }

    @app.route('/admin/new', methods=['GET', 'POST'])
    @login_required
    def admin_new():
        return handle_edit(None)

    @app.route('/admin/edit/<int:post_id>', methods=['GET', 'POST'])
    @login_required
    def admin_edit(post_id):
        return handle_edit(post_id)

    def handle_edit(post_id):
        db = get_db()
        row = None
        if post_id is not None:
            row = db.execute('SELECT * FROM posts WHERE id = ?', (post_id,)).fetchone()
            if row is None:
                abort(404)
        if request.method == 'POST':
            check_csrf()
            form = form_from_request()
            action = request.form.get('action', 'preview')
            if action == 'preview':
                return render_template(
                    'admin/edit.html', form=form, post_id=post_id,
                    preview=render_markdown(form['body']), errors=[],
                    status_of=(row['status'] if row else 'draft'),
                    page_title='Preview - admin')
            errors = []
            title = form['title'].strip()
            if not title:
                errors.append('Title is required.')
            date = (form['date'] or '').strip() or today_iso()
            try:
                datetime.date.fromisoformat(date)
            except ValueError:
                errors.append('Date must look like 2026-12-11.')
            slug = slugify(form['slug'].strip() or title)
            if not slug:
                errors.append('Slug is empty. Enter one by hand.')
            if errors:
                return render_template(
                    'admin/edit.html', form=dict(form, date=date, slug=slug),
                    post_id=post_id, preview=render_markdown(form['body']),
                    errors=errors, status_of=(row['status'] if row else 'draft'),
                    page_title='Fix the errors - admin'), 400
            slug = unique_slug(db, slug, post_id)
            status = 'published' if action == 'publish' else 'draft'
            description = form['description'].strip()
            if not description:
                description = strip_markdown(form['body'])
            stamp = now_iso()
            if post_id is None:
                cursor = db.execute(
                    'INSERT INTO posts (slug, title, description, body, status, published_at, '
                    'created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                    (slug, title, description, form['body'], status, date, stamp, stamp))
                post_id = cursor.lastrowid
            else:
                db.execute(
                    'UPDATE posts SET slug = ?, title = ?, description = ?, body = ?, '
                    'status = ?, published_at = ?, updated_at = ? WHERE id = ?',
                    (slug, title, description, form['body'], status, date, stamp, post_id))
            db.commit()
            return redirect(url_for('admin_list'))
        if row is None:
            form = {'title': '', 'slug': '', 'description': '', 'date': today_iso(), 'body': ''}
            status_of = 'draft'
        else:
            form = form_from_row(row)
            status_of = row['status']
        return render_template('admin/edit.html', form=form, post_id=post_id,
                               preview=None, errors=[], status_of=status_of,
                               page_title=('Edit post - admin' if post_id else 'New post - admin'))

    @app.get('/admin/delete/<int:post_id>')
    @login_required
    def admin_delete_confirm(post_id):
        row = get_db().execute('SELECT * FROM posts WHERE id = ?', (post_id,)).fetchone()
        if row is None:
            abort(404)
        return render_template('admin/delete.html', post=row,
                               page_title='Delete post - admin')

    @app.post('/admin/delete/<int:post_id>')
    @login_required
    def admin_delete(post_id):
        check_csrf()
        db = get_db()
        db.execute('DELETE FROM posts WHERE id = ?', (post_id,))
        db.commit()
        return redirect(url_for('admin_list'))

    # ------------------------------------------------------------ errors

    @app.errorhandler(404)
    def not_found(error):
        return render_template('404.html',
                               page_title='Page not found - %s' % SITE['title'],
                               page_description='That page does not exist.',
                               canonical=absolute(request.path)), 404

    @app.errorhandler(400)
    def bad_request(error):
        return render_template('404.html',
                               page_title='Bad request - %s' % SITE['title'],
                               page_description='The form could not be verified.',
                               canonical=absolute('/')), 400

    return app


def _rfc822(iso):
    try:
        parsed = datetime.datetime.strptime(iso, '%Y-%m-%d').replace(
            tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        parsed = datetime.datetime.now(datetime.timezone.utc)
    return parsed.strftime('%a, %d %b %Y %H:%M:%S +0000')


app = create_app()

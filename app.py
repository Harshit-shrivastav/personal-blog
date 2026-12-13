"""Personal blog. Flask, SQLite, markdown rendered on the server."""
import datetime
import html
import json
import os
import re
import secrets
import sys
import time
import unicodedata

import markdown as md_lib
import psycopg
from psycopg.rows import dict_row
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

MARKDOWN_EXTENSIONS = ['extra', 'sane_lists', 'toc', 'codehilite']
MARKDOWN_CONFIGS = {
    # Language tags colour the code; no guessing when a block has none.
    'codehilite': {'css_class': 'codehilite', 'guess_lang': False, 'linenums': False},
    # toc gives every heading an id, so a section can be linked to directly.
    'toc': {'permalink': False},
}

FEED_LIMIT = 20
POSTS_PER_PAGE = 20
IMAGE_MAX_BYTES = 400 * 1024
LOGIN_WINDOW = 900
LOGIN_MAX_FAILS = 5
SCHEMA_READY = False


# ---------------------------------------------------------------- helpers

def now_ist():
    return datetime.datetime.now(IST)


def today_iso():
    return now_ist().date().isoformat()


def now_iso():
    return now_ist().replace(microsecond=0).isoformat()


def database_url():
    url = os.environ.get('DATABASE_URL') or os.environ.get('BLOG_DATABASE_URL') or ''
    if not url:
        raise RuntimeError('DATABASE_URL is not set')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    # Hosted Postgres (Leapcell included) refuses a plain connection; a local
    # socket URL carries host= and needs no TLS.
    if 'sslmode=' not in url and 'host=' not in url:
        url += ('&' if '?' in url else '?') + 'sslmode=require'
    return url


def get_db():
    if 'db' not in g:
        ensure_schema()
        g.db = psycopg.connect(database_url(), row_factory=dict_row, connect_timeout=10)
    return g.db


def close_db(exc=None):
    conn = g.pop('db', None)
    if conn is not None:
        conn.close()


def ensure_schema():
    """Create the tables once per process, on the first request or at start-up."""
    global SCHEMA_READY
    if SCHEMA_READY:
        return
    with open(os.path.join(BASE_DIR, 'schema.sql'), encoding='utf-8') as handle:
        script = handle.read()
    with psycopg.connect(database_url(), connect_timeout=10) as conn:
        # One worker creates the tables; the others wait here instead of racing it.
        conn.execute('SELECT pg_advisory_xact_lock(911001)')
        conn.execute(script)
    SCHEMA_READY = True


def image_size(data):
    """Width, height and extension for a PNG, JPEG or GIF, or None."""
    if data[:8] == b'\x89PNG\r\n\x1a\n' and len(data) > 24:
        return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big'), 'png'
    if data[:6] in (b'GIF87a', b'GIF89a') and len(data) > 10:
        return int.from_bytes(data[6:8], 'little'), int.from_bytes(data[8:10], 'little'), 'gif'
    if data[:2] == b'\xff\xd8':
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = int.from_bytes(data[i + 2:i + 4], 'big')
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                          0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                return (int.from_bytes(data[i + 7:i + 9], 'big'),
                        int.from_bytes(data[i + 5:i + 7], 'big'), 'jpg')
            i += 2 + length
    return None


def save_image(upload, post_id):
    data = upload.read(IMAGE_MAX_BYTES + 1)
    if len(data) > IMAGE_MAX_BYTES:
        return None, 'The image is larger than %d KB.' % (IMAGE_MAX_BYTES // 1024)
    info = image_size(data)
    if not info:
        return None, 'That file is not a PNG, JPEG or GIF image.'
    width, height, extension = info
    name = 'p%d-%s.%s' % (post_id, secrets.token_hex(6), extension)
    mime = {'png': 'image/png', 'jpg': 'image/jpeg', 'gif': 'image/gif'}[extension]
    get_db().execute(
        'INSERT INTO images (name, mime, width, height, bytes, created_at) '
        'VALUES (%s, %s, %s, %s, %s, %s)',
        (name, mime, width, height, psycopg.Binary(data), now_iso()))
    return {'name': name, 'width': width, 'height': height}, None


def delete_image(name):
    if not name:
        return
    get_db().execute('DELETE FROM images WHERE name = %s', (os.path.basename(name),))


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
        row = db.execute('SELECT id FROM posts WHERE slug = %s', (candidate,)).fetchone()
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
    md = md_lib.Markdown(extensions=MARKDOWN_EXTENSIONS,
                         extension_configs=MARKDOWN_CONFIGS, output_format='html5')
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
        'SELECT COUNT(*) AS c FROM login_attempts WHERE ip = %s AND ok = 0 AND ts > %s',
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
    app = Flask(__name__, static_folder='static', static_url_path='/static')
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
    try:
        ensure_schema()
    except Exception as error:  # the service still starts; the first request retries
        print('schema init deferred: %s' % error, file=sys.stderr)

    @app.get('/kaithhealth')
    def health():
        return Response('ok', mimetype='text/plain')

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
            "LIMIT %s OFFSET %s", (POSTS_PER_PAGE + 1, (page - 1) * POSTS_PER_PAGE))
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
            "SELECT * FROM posts WHERE slug = %s AND status = 'published'", (slug,)).fetchone()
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
        post_image = None
        if row['image']:
            post_image = {'url': absolute('/media/%s' % row['image']),
                          'width': row['image_w'], 'height': row['image_h'],
                          'alt': row['title']}
            data['image'] = {'@type': 'ImageObject', 'url': post_image['url'],
                             'width': row['image_w'], 'height': row['image_h']}
        return render_template('post.html', post=row, body_html=render_markdown(row['body']),
                               post_image=post_image,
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
            "WHERE status = 'published' ORDER BY published_at DESC, id DESC LIMIT %s",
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
        newest = get_db().execute(
            "SELECT MAX(COALESCE(updated_at, published_at)) AS newest FROM posts "
            "WHERE status = 'published'").fetchone()['newest']
        newest = (newest or '')[:10] or today_iso()
        urls = ['  <url>\n    <loc>%s</loc>\n    <lastmod>%s</lastmod>\n'
                '    <changefreq>daily</changefreq>\n  </url>' % (absolute('/'), newest)]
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
                db.execute('INSERT INTO login_attempts (ip, ts, ok) VALUES (%s, %s, %s)',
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
            'image': None, 'image_w': None, 'image_h': None,
        }

    def form_from_row(row):
        return {
            'title': row['title'],
            'slug': row['slug'],
            'description': row['description'],
            'date': row['published_at'] or today_iso(),
            'body': row['body'],
            'image': row['image'], 'image_w': row['image_w'], 'image_h': row['image_h'],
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
            row = db.execute('SELECT * FROM posts WHERE id = %s', (post_id,)).fetchone()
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
                inserted = db.execute(
                    'INSERT INTO posts (slug, title, description, body, status, published_at, '
                    'created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id',
                    (slug, title, description, form['body'], status, date, stamp, stamp)).fetchone()
                post_id = inserted['id']
            else:
                db.execute(
                    'UPDATE posts SET slug = %s, title = %s, description = %s, body = %s, '
                    'status = %s, published_at = %s, updated_at = %s WHERE id = %s',
                    (slug, title, description, form['body'], status, date, stamp, post_id))
            db.commit()
            upload = request.files.get('image')
            wants_removal = request.form.get('remove_image') == '1'
            image_name = row['image'] if row else None
            image_w = row['image_w'] if row else None
            image_h = row['image_h'] if row else None
            image_error = None
            if upload is not None and upload.filename:
                saved, image_error = save_image(upload, post_id)
                if saved:
                    delete_image(image_name)
                    image_name = saved['name']
                    image_w = saved['width']
                    image_h = saved['height']
            elif wants_removal and image_name:
                delete_image(image_name)
                image_name = image_w = image_h = None
            if image_error:
                form['image'] = image_name
                form['image_w'] = image_w
                form['image_h'] = image_h
                return render_template(
                    'admin/edit.html', form=form, post_id=post_id, preview=None,
                    errors=[image_error], status_of=status,
                    page_title='Fix the image - admin'), 400
            db.execute('UPDATE posts SET image = %s, image_w = %s, image_h = %s WHERE id = %s',
                       (image_name, image_w, image_h, post_id))
            db.commit()
            return redirect(url_for('admin_list'))
        if row is None:
            form = {'title': '', 'slug': '', 'description': '', 'date': today_iso(),
                    'body': '', 'image': None, 'image_w': None, 'image_h': None}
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
        row = get_db().execute('SELECT * FROM posts WHERE id = %s', (post_id,)).fetchone()
        if row is None:
            abort(404)
        return render_template('admin/delete.html', post=row,
                               page_title='Delete post - admin')

    @app.post('/admin/delete/<int:post_id>')
    @login_required
    def admin_delete(post_id):
        check_csrf()
        db = get_db()
        db.execute('DELETE FROM posts WHERE id = %s', (post_id,))
        db.commit()
        return redirect(url_for('admin_list'))

    @app.get('/media/<name>')
    def media(name):
        if not re.fullmatch(r'[A-Za-z0-9._-]{1,80}', name):
            abort(404)
        row = get_db().execute(
            'SELECT mime, bytes FROM images WHERE name = %s', (name,)).fetchone()
        if row is None:
            abort(404)
        response = Response(bytes(row['bytes']), mimetype=row['mime'])
        response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
        return response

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

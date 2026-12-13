"""Export the blog out of Postgres into plain files: markdown posts and images.

    DATABASE_URL=... python3 export_blog.py /path/to/outdir

Writes:
    posts/<slug>.md   front matter (title, slug, date, status, description,
                      image, created, updated) then the markdown body
    images/<name>     every stored image, byte for byte
    posts.json        the same rows as JSON, for anything that wants structure

Take a database dump alongside it for a full restore:

    pg_dump "$DATABASE_URL" -Fc -f outdir/blog.dump
"""
import json
import os
import sys

import psycopg
from psycopg.rows import dict_row


def database_url():
    url = os.environ.get('DATABASE_URL') or os.environ.get('BLOG_DATABASE_URL') or ''
    if not url:
        raise SystemExit('DATABASE_URL is not set')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url


def front_matter(row):
    fields = [
        ('title', row['title']),
        ('slug', row['slug']),
        ('date', row['published_at'] or ''),
        ('status', row['status']),
        ('description', row['description'] or ''),
        ('image', row['image'] or ''),
        ('created', row['created_at'] or ''),
        ('updated', row['updated_at'] or ''),
    ]
    lines = ['---']
    for key, value in fields:
        text = str(value).replace('\n', ' ')
        if '"' in text:
            text = text.replace('"', "'")
        lines.append('%s: "%s"' % (key, text))
    lines.append('---')
    lines.append('')
    return '\n'.join(lines)


def main(outdir):
    os.makedirs(os.path.join(outdir, 'posts'), exist_ok=True)
    os.makedirs(os.path.join(outdir, 'images'), exist_ok=True)
    with psycopg.connect(database_url(), row_factory=dict_row) as conn:
        posts = conn.execute('SELECT * FROM posts ORDER BY id').fetchall()
        images = conn.execute('SELECT name, mime, bytes FROM images ORDER BY name').fetchall()

    rows = []
    for row in posts:
        record = {key: row[key] for key in row}
        rows.append(record)
        path = os.path.join(outdir, 'posts', '%s.md' % row['slug'])
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(front_matter(row))
            handle.write(row['body'] or '')
            if not (row['body'] or '').endswith('\n'):
                handle.write('\n')

    for row in images:
        with open(os.path.join(outdir, 'images', row['name']), 'wb') as handle:
            handle.write(bytes(row['bytes']))

    with open(os.path.join(outdir, 'posts.json'), 'w', encoding='utf-8') as handle:
        json.dump(rows, handle, indent=2, default=str)

    print('posts written: %d' % len(posts))
    print('images written: %d' % len(images))
    for row in posts:
        print('  %s  (%s, %s)' % (row['slug'], row['status'], row['published_at']))
    return 0


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1]))

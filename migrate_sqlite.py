"""Copy the old SQLite database into Postgres, and any images on disk with it.

    DATABASE_URL=postgresql://... python3 migrate_sqlite.py /path/to/blog.db [/path/to/media]

Post ids and timestamps are kept as they were, the id sequence is moved past
the highest copied id, and image files are stored in the images table so the
app can serve them without a writable filesystem. Safe to run more than once:
posts are upserted by id, images are skipped when they are already there.
"""
import datetime
import os
import sqlite3
import sys

import psycopg

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MIME = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg', 'gif': 'image/gif'}


def database_url():
    url = os.environ.get('DATABASE_URL') or os.environ.get('BLOG_DATABASE_URL') or ''
    if not url:
        raise SystemExit('DATABASE_URL is not set')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    sqlite_path = sys.argv[1]
    media_dir = sys.argv[2] if len(sys.argv) > 2 else os.path.join(BASE_DIR, 'media')

    with open(os.path.join(BASE_DIR, 'schema.sql'), encoding='utf-8') as handle:
        schema = handle.read()

    source = sqlite3.connect(sqlite_path)
    source.row_factory = sqlite3.Row
    posts = source.execute('SELECT * FROM posts ORDER BY id').fetchall()

    with psycopg.connect(database_url()) as target:
        target.execute(schema)

        for row in posts:
            target.execute(
                'INSERT INTO posts (id, slug, title, description, body, status, published_at, '
                'created_at, updated_at, image, image_w, image_h) '
                'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) '
                'ON CONFLICT (id) DO UPDATE SET slug = EXCLUDED.slug, title = EXCLUDED.title, '
                'description = EXCLUDED.description, body = EXCLUDED.body, '
                'status = EXCLUDED.status, published_at = EXCLUDED.published_at, '
                'created_at = EXCLUDED.created_at, updated_at = EXCLUDED.updated_at, '
                'image = EXCLUDED.image, image_w = EXCLUDED.image_w, image_h = EXCLUDED.image_h',
                (row['id'], row['slug'], row['title'], row['description'], row['body'],
                 row['status'], row['published_at'], row['created_at'], row['updated_at'],
                 row['image'], row['image_w'], row['image_h']))
        target.execute(
            "SELECT setval(pg_get_serial_sequence('posts', 'id'), "
            "GREATEST((SELECT COALESCE(MAX(id), 1) FROM posts), 1))")

        image_rows = 0
        if os.path.isdir(media_dir):
            sizes = {row['image']: (row['image_w'], row['image_h'])
                     for row in posts if row['image']}
            for name in sorted(os.listdir(media_dir)):
                path = os.path.join(media_dir, name)
                extension = name.rsplit('.', 1)[-1].lower()
                if not os.path.isfile(path) or extension not in MIME:
                    continue
                with open(path, 'rb') as handle:
                    data = handle.read()
                width, height = sizes.get(name, (None, None))
                target.execute(
                    'INSERT INTO images (name, mime, width, height, bytes, created_at) '
                    'VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (name) DO NOTHING',
                    (name, MIME[extension], width, height, psycopg.Binary(data),
                     stamp()))
                image_rows += 1

        target.commit()
        copied = target.execute('SELECT COUNT(*) AS c FROM posts').fetchone()[0]
        stored = target.execute('SELECT COUNT(*) AS c FROM images').fetchone()[0]

    print('posts in postgres: %d (copied %d)' % (copied, len(posts)))
    print('images in postgres: %d (files seen %d)' % (stored, image_rows))


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


if __name__ == '__main__':
    main()

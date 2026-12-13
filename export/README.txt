Blog export
===========

posts/<slug>.md   every post as markdown with front matter
images/<name>     every uploaded image, byte for byte
posts.json        the same rows as JSON
blog.dump         pg_dump -Fc of the whole database

Restore the database:
  createdb blog_restored
  pg_restore -d blog_restored --no-owner blog.dump
  DATABASE_URL=postgresql://.../blog_restored gunicorn -b :8080 app:app

Or rebuild by hand from the markdown and images, if the dump is ever unusable.

The database dump (blog.dump) is deliberately not in this repository: it
contains the login rate-limit rows, which are private. Ask for the archive
blog-export-*.tar.gz, which holds the dump alongside these files.

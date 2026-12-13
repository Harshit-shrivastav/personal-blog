---
title: "How to write a post"
slug: "how-to-write-a-post"
date: "2026-12-10"
status: "published"
description: "Where to write, what the fields do, and what happens when you press Publish. A placeholder post, delete it when you are done."
image: ""
created: "2026-12-12T00:01:49+05:30"
updated: "2026-12-12T00:01:49+05:30"
---
Placeholder post. It explains the admin side, then you can delete it.

## Sign in

Go to `/admin` and sign in with the username and password saved in your vault. Every admin page asks for that sign in, and the form stops accepting tries for 15 minutes after five wrong ones.

## The fields

- **Title**: the headline, also the browser tab title and the feed title.
- **Date**: shown on the post, and used to sort the home page.
- **Slug**: the URL. Leave it empty and it is built from the title.
- **Description**: one or two sentences for search results and the home page list. Leave it empty and the first line of the post is used instead.

## Preview, draft, publish

Preview renders your markdown next to the editor and saves nothing. Save draft keeps the post off the blog. Publish puts it live at its slug.

Posts live in SQLite on the server, so there is no rebuild step: publish, and the page exists.

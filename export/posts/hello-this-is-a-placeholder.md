---
title: "This is a placeholder post"
slug: "hello-this-is-a-placeholder"
date: "2026-12-11"
status: "published"
description: "A placeholder post that shows how a finished post looks: headings, lists, quotes, code and links. Delete it once you write something real."
image: ""
created: "2026-12-12T00:01:49+05:30"
updated: "2026-12-12T02:25:47+05:30"
---
This post is a placeholder, so you can see how a real post looks before you write one. Delete it from `/admin` when you have your own.

## What a post can hold

Ordinary paragraphs, **bold**, *italic*, `inline code` and [links](https://example.com). Bullet lists work:

- first item
- second item
- third item

Numbered lists work the same way:

1. open `/admin`
2. write the post
3. press Publish

> A blockquote gets a rule down the left side, the way quotes looked on the web before anyone styled them.

Code blocks keep their indentation:

```python
def viva(notes):
    questions = build(notes)
    return questions
```

## A table

| Defect | Images | Model 1 F1 | Model 2 F1 |
| --- | --- | --- | --- |
| defect_a | 1,200 | 0.4821 | 0.5107 |
| defect_b | 1,150 | 0.4633 | 0.4902 |
| defect_c | 1,310 | 0.5012 | 0.5330 |
| defect_d | 1,088 | 0.4471 | 0.4815 |

## A wide code block

```python
def build_submission(model, loader, threshold=0.5, out_path="/kaggle/working/submission.csv", verbose=True, image_size=224, batch_size=16, num_workers=2):
    rows = [{"ID": index + 1, "image_id": image_id, "defect_type": defect, "mask_rle": encode_mask(mask, threshold)} for index, (image_id, defect, mask) in enumerate(loader)]
    return rows
```

## A long link

https://blog.iamharshit.serv00.net/posts/a-very-long-slug-that-keeps-going-and-going-and-going-and-going-and-going-and-going-and-going-and-going-and-going-forever/

### A smaller heading

Tables, images and headings all render the plain way: no cards, no borders, nothing that moves.

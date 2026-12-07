# Labelling instructions for Reddit YouTube mentions

You are labelling Reddit posts and comments from filmmaking, editing, colour,
photography and screenwriting subreddits. Each one links a YouTube video. Decide
**how the writer feels about the linked video**, using the thread title as
context.

Each input line is a JSON object with: `mention_id`, `subreddit`, `kind`
(post or comment), `thread_title`, `video_id`, `text`. If a text links several
videos, judge the one whose id is `video_id`.

## Labels (pick exactly one)

- `strong_recommendation`: clearly enthusiastic that others should watch it
  to learn: "best tutorial on X", "must watch", "this changed how I edit",
  "watch everything this guy made".
- `recommendation`: offers the video as a helpful answer or resource, without
  strong praise: "this explains it well", "here's a tutorial", "try this",
  "this should help".
- `neutral`: links it without endorsing it: asking how something in the video
  was done, citing it only as an example, sharing news, or no judgment at all.
- `joke`: meme, humour, sarcasm, or an off-topic link (music, gaming, memes).
- `criticism`: links it to say it is bad, wrong, misleading or an example of
  what not to do.
- `self_promo`: the writer's **own** video, channel or work: "my video", "I
  made", "my channel", "check out my", "our new short", asking for critique or
  views on their own work, or a creator advertising their tutorial/course. If
  the writer seems to be the video's creator, use `self_promo` even if the
  video teaches something.

When unsure between `recommendation` and `neutral`, ask: would a reader take
this as advice to watch the video? Yes means `recommendation`.

## Output

Write a JSON array to the output file you were given, one object per input
line, in input order:

```json
[{"mention_id": "abc123_dQw4w9WgXcQ", "label": "recommendation", "reason": "Offers it as the answer to the OP's question about keyframes."}]
```

`reason` is one short sentence. Label every line; skip none. Output only the
file, valid JSON.

# "Does it teach the craft?" instructions for Hacker News videos

Each input line is a JSON object for one YouTube video that Hacker News users
linked: `video_id`, `title`, `channel`, `hn_context` (titles of the HN threads
where it was linked) and `description` (start of the YouTube description).

Decide whether the video **teaches something concrete about the craft** of
filmmaking, cinematography, directing, editing, colour grading, lighting,
sound for film, visual effects, animation for film, screenwriting or
photography: a skill, a technique, or a way of thinking a filmmaker or
photographer could use.

**Yes** examples: how a film's VFX were made and why; how lenses or exposure
work for photographers; an editor explaining cutting choices; a video essay
analysing how a director stages scenes; how practical effects or miniatures
were built; how film cameras or film stock work, in a way useful to people
who shoot.

**No** examples: general science or tech talks (even about video codecs,
compression or GPUs, unless aimed at people making films); programming;
trailers, music videos, short films or full films shown without teaching;
news; product launches and gear reviews; entertainment, comedy, interviews
that don't teach craft; documentaries about a person's life; video games.

Be strict: if the title, channel and description don't show it teaches the
craft, answer no.

## Output

Write a JSON object to the output file you were given, keyed by `video_id`,
covering **every** input line:

```json
{
  "abc123def45": {"teaches": true, "track": "visual effects", "reason": "Breaks down how the miniature ships in Star Wars were shot and composited."},
  "xyz987uvw65": {"teaches": false, "track": null, "reason": "Conference talk on video compression algorithms, not filmmaking."}
}
```

`track` (only when teaches is true) is one of: cinematography, directing,
editing, colour, lighting, sound, visual effects, screenwriting, photography,
film analysis. `reason` is one short sentence. Output only the file, valid JSON.

---
name: reddit-research
description: Mine Reddit for product research on an app or idea using the free Arctic Shift archive. Finds what people ask for, what they complain about in competing apps, why they switch, what they say about price, and which subreddits are growing or shrinking. Use when the user asks what people want from a kind of app, what users hate about a competitor, where to launch or post about a product, whether a topic is growing on Reddit, or to "check Reddit" or "mine Reddit" for a product. For turning the findings into personas or JTBD, follow up with customer-research.
license: MIT
metadata:
  version: "1.0.0"
---

# Reddit research

The script is `scripts/reddit.py` in this skill's folder. Run it as `python3 <skill folder>/scripts/reddit.py <command>` from the folder where results should land, since every command writes under `runs/<run>/`. It needs Python 3.9 or later and no API key, and it uses only the standard library.

Data comes from [Arctic Shift](https://arctic-shift.photon-reddit.com), a free community archive of Reddit that runs a few days behind. Posts under about 36 hours old show 0 or 1 for score and comment count.

## Limits that shape the workflow

- Keyword search only works inside a named subreddit, and the archive throttles it hard. So `harvest` pulls post and comment listings once and `scan` filters them locally. Do not loop keyword searches against the API.
- The script sends one request at a time, 1.5 seconds apart. Timeouts (HTTP 422) and 502s are common. The script backs off and retries, and `harvest` names any time window it could not fill. Rerun with `--fresh` later instead of hammering the archive. If the archive is offline, the script stops and says so.
- Responses are cached for a day in `~/.cache/reddit-research`.
- Comments are where complaints and workarounds live, but they cost the most requests. Start with posts, then add comments for the two or three subreddits that matter.

## Workflow

### 1. Pin down the question

Name the product or idea and the decision the research feeds. Typical questions:

- What do people ask for that existing apps don't do?
- What do users of a named competitor complain about, and what makes them leave?
- How do people talk about price for this kind of app?
- Where do the likely users spend time, and is that community growing?

Write down the competitor names. They become `--terms`.

### 2. Pick subreddits

- `reddit.py subs meal recipe` lists subreddits whose name starts with each word, sorted by size. It matches names only, not descriptions.
- `reddit.py info mealprep MealPrepSunday` gives the size and description of subreddits you already know.
- `reddit.py neighbors mealprep` checks where 50 recent posters in a subreddit also post and ranks those subreddits by overlap. It takes one to two minutes. Use it on the one or two best subreddits to find communities nobody would think to search for.

Prefer competitor subreddits, subreddits about the problem, and role or life-stage subreddits where the user would be. Skip giant general subreddits unless you follow up with a narrow `--grep`.

### 3. Harvest

```
reddit.py harvest <run> <sub> [<sub> ...] [--months 12] [--windows 12] [--posts 1200] [--comments 0]
```

`harvest` spreads posts evenly over the period. Each window gets an equal share of the cap, so a busy subreddit doesn't collapse into its last two weeks. A first pass over three subreddits with `--months 6 --windows 6 --posts 300 --comments 600` takes 2 to 4 minutes.

### 4. Scan

```
reddit.py scan <run> --terms Paprika Mealime "Plan to Eat" [--grep "grocery list|shopping list"] [--only ask switch] [--top 15]
```

Built-in tags:

| Tag | Catches |
|---|---|
| ask | "is there an app", "looking for a tool", "best app for", "is there a way to" |
| switch | switched from, alternative to, migrated, ditched, cancelled my |
| pain | hate, frustrating, doesn't work, buggy, missing, no way to |
| wish | feature request, please add, I wish it, I just want |
| price | subscription, price increase, lifetime license, free tier, $/month |

A term with a capital letter matches case-sensitively, so `Paprika` skips the spice in the middle of a sentence. A lowercase term matches any case. `--grep` adds raw regexes as tags `grep1`, `grep2` and so on.

`scan` writes two files:
- `runs/<run>/scan.md` has hits and density per subreddit, hits per month, and the top examples for each tag with a snippet and a link.
- `runs/<run>/hits.jsonl` has every hit, for further reading or filtering with `jq`.

The tags are a first cut, so read the snippets. A "pain" hit can be someone praising an app for fixing a pain.

### 5. Read the threads that matter

```
reddit.py thread <post id or reddit URL> --run <run>
```

This writes the post and its full comment tree to `runs/<run>/threads/<id>.md`, sorted by score at each level. The replies often hold the real answer: the workaround people use, the app they moved to, or the price they would pay.

### 6. Check the trend

```
reddit.py trend mealprep MealPrepSunday [--months 24]
```

This prints monthly post and comment counts and compares the last three full months with the same months a year earlier. Use it to see whether a community is growing before planning a launch there, or whether a competitor's community is shrinking.

## Reporting

- Lead with the answer to the question from step 1, then give the evidence.
- Quote verbatim with the Reddit link. Never invent quotes, numbers or threads.
- Say what each finding rests on. "14 posts in one subreddit over 6 months" beats "lots of people".
- Keep what the data shows apart from your interpretation.
- Say what the run did not cover: subreddits skipped, windows that failed, comments not pulled.
- Leave the `runs/` folder in place so the user can open the raw data.

## Before posting anywhere

This skill only reads. If the research suggests posting in a subreddit, read that subreddit's rules first at `https://arctic-shift.photon-reddit.com/api/subreddits/rules?subreddits=<sub>`, and leave the posting to the user.

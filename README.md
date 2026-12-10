# Field Atlas

A skill for Claude that builds a map of a research field: who works on it, where they work, and what they have written. You describe the field in plain words. You get one web page that you can open, email or put on a website. You do not need to code.

**See one:** [Who studies the economics of AI, and where](https://lfe.econforeverybody.com/experiments/field-atlas/)

## Use it in claude.ai

It works on every Claude plan, as long as code execution is on (Settings, then Capabilities).

1. Download [`field-atlas.zip`](https://github.com/ashishefe/field-atlas/releases/latest/download/field-atlas.zip). Do not unzip it.
2. In Claude, open **Plugins** in the sidebar, click **Add**, and upload the file. If your sidebar says **Customize**, go to **Customize**, then **Skills**, click **+**, and choose to upload a skill.
3. Start a chat and say: *Build me a field atlas of coral reef research.* Use your own field.
4. Claude asks what belongs in the field and what does not. Then it gives you a link.
5. The link opens a page that shows your search in one sentence. Check it, then let the page collect the papers. You need a free [OpenAlex key](https://openalex.org/settings/api). It stays in your browser.
6. Add the file it saves to the chat. Claude shows you what it found, you correct it, and it builds the page.

Claude's own computer cannot reach OpenAlex unless your settings allow it, which is why step 5 happens in your browser.

## Use it in Claude Code

Copy `skill/field-atlas` into `~/.claude/skills/`, and ask for an atlas. Claude tells you where to save your key. Claude collects the papers itself.

## Use it in ChatGPT

It was written for Claude, and it runs in ChatGPT too. Give ChatGPT's Plugin Creator the same zip file and ask it to make a plugin. On 10 December 2026 that plugin built an atlas of kidney organoid research, with 604 papers. Try a small field first, and [say what breaks](https://github.com/ashishefe/field-atlas/issues).

## What it costs

OpenAlex gives each free key one dollar of use a day (checked December 2026). An atlas of 5,000 papers uses about five cents.

## How it counts

- A working paper and its journal version count as one paper, with the higher of the two citation counts.
- When authors come from four institutions, each institution gets a quarter of the paper's citations. Each author gets all of them.
- A person is listed if they have two papers in the atlas, or one with at least 500 citations and no more than ten authors.
- A person's institution is the one named most often on their papers from the last three years they published, so it can be out of date. Many people have more than one; the page shows one.
- In fields where the head of a group signs papers last, such as biology, the page can list likely group leaders first: people who are last author on two or more papers. It is a guess from the order of names, so check a person's website before you write to them. It is off unless you or your assistant turn it on, and it does not suit economics or mathematics, where names usually go in alphabetical order.
- Two author profiles are joined when they share an ORCID, or when their names match and they share a co-author. The second rule can join two people who are not the same.

Every page carries its own "How we counted" section.

## What it gets wrong

OpenAlex splits some people in two, joins some people who share a name, and misses some workplaces. The search misses papers that use other words. Citations favour older work and bigger fields. Use an atlas to find people and places, and then read their papers.

## The map's borders

The outlines come from Natural Earth's India point-of-view file, so disputed borders appear as India draws them. `tools/make_world_map.py` makes the outlines from any other Natural Earth version.

## Credits

The idea comes from [originsresearch.life](https://originsresearch.life/), Sajeesh's map of origins-of-life research. The data is from [OpenAlex](https://openalex.org/) (CC0). The map outlines are from [Natural Earth](https://www.naturalearthdata.com/) (public domain). The map runs on [Leaflet](https://leafletjs.com/) (BSD 2-Clause; its license is in `skill/field-atlas/assets`).

Ashish Kulkarni made this with Claude and Codex. He does not write code, so expect rough edges, and please [report what breaks](https://github.com/ashishefe/field-atlas/issues).

## For developers

Python 3.10 or later, standard library only. Run the tests with `python3 -m pytest tests`; those for the two web pages also need Node. To make the zip, run `sh tools/make_zip.sh`.

Licensed under the [MIT License](LICENSE).

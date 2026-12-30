# CBM Article Converter

Turns a finished article into HTML ready to paste into a Squarespace
Code Block, with working footnotes, pull quotes and Scripture
formatting. Developed for the Center for Biblical Missions'
publishing workflow.

It reads two kinds of article:

- a Word document (`.docx`)
- an InDesign export (`.html`)

## Getting it

Download the newest release from the
[Releases page](../../releases). The Windows `.exe` contains
everything it needs; nothing has to be installed.

It is not code-signed, so the first run on a machine is challenged:
choose **More info**, then **Run anyway**.

There is no Mac download for now. The Mac build could not be tested,
so it is no longer published; see `BUILD-NOTES.txt` for running the
converter from source on a Mac.

## Documentation

For whoever builds the web pages, there is a guide with live examples:
**[Building a CBM article page](https://rexbhavgreau.github.io/cbm-squarespace-tool/)**.
Bookmark it; it always matches the current release.

The app carries its own copies of these, reachable from the Guide button:

- `USER-GUIDE.txt` - for editors
- `HTML-REFERENCE.txt` - what the generated HTML looks like
- `BUILD-NOTES.txt` - building the app from source

## Versioning

This follows semantic versioning, with the levels defined against
the two things people actually depend on: the HTML the tool emits,
and the Word styles the template must provide.

| Change | Meaning |
| --- | --- |
| MAJOR | The HTML changed in a way whoever maintains the site must respond to, or the Word template needs new or renamed styles. Read the notes before updating. |
| MINOR | Something new. Nothing to do. |
| PATCH | A fix. Nothing to do. |

Version 1.0.0 was the first release. The work before it was numbered
Build 1 to Build 49 during development; articles converted in that
period carry a stamp reading `Build nn` rather than a version
number.

## Releases

### 1.10.0

The groups shown after each article can be defined in the app (Designer
› Groups after each article): their headings, order, what each shows and
how many. "More in This Series" and "Related Articles" are now separate
groups. After updating, copy the script and paste it over the earlier
one in Code Injection. The stylesheet has not changed.

### 1.9.0

Converting an article asks for its series, part and topics, with lists
of the ones already in use, so an InDesign article no longer needs them
typed into the layout. What the article states is filled in to begin
with. The list of tags (Preferences › Tags) now knows a series from a
topic. The question can be switched off in the Preferences menu.

### 1.8.0

Stores information about each article invisibly in its code: title,
authors, type, topics, series, part and Scripture. The editor supplies
type, topics, series and part as labelled lines in the Word document;
Bible references are found automatically in the text and notes. The
tags to give the post in Squarespace are printed above the code.

Older articles can catch up (Designer › Metadata for an older article).
Paste an article's link: its title, author, date, series, part and
Scripture are read from the page, the editor corrects or adds the rest,
and the app builds the tags and the hidden code to paste in.

Tags keep one wording. The app holds a list of series and topics
(Preferences › Tags), filled from the site's own; a tag written another
way is put right, a near miss is warned about, and a new one is added.

"More in this series" at the end of every article: the next part and an
earlier one, and one more that shares a topic, chosen automatically
when the page opens. It is one script for the whole site, pasted once
into Code Injection (Designer › Copy the More in this series script).
**Re-export the stylesheet to go with it.**

The stylesheet window's instructions are no longer copied along with
the stylesheet. They used to be pasted in above it, where they could
stop its first rule, the blurb's, from working.

### 1.7.0

**Windows only.** The Mac app is no longer built or attached to
releases, because nobody can test it. A Mac copy already installed
keeps working, but its update check will find no download for it.

Warns when an article is missing something it should have. If no
paragraph uses the Title, Author, Blurb or Author Bio style, the
report says so, for the blurb and bio only when Preferences includes
them. A paragraph that loses its style in Word usually keeps its look,
so until now the only sign was the piece missing from the page.

You decide which styles are looked for and what they become
(Preferences › Styles and what they become). Any built-in style can be
renamed, given a different result, or warned about when missing, and
styles can be added: as an existing element, with a CSS class of their
own, as a block placed in Preferences, or left out of the article.

An SEO description is printed above the code, from a paragraph in an
SEO Description style or a line starting "SEO Description:", or the
blurb if there is neither. Everything above the code can be renamed,
reordered or switched off, and sections added (Preferences › Above the
code).

Your own CSS (Designer › Your own CSS) is kept in the app and added to
the end of the stylesheet, so it survives every fresh paste. **CSS you
have been keeping below the END line can move there.**

Word's Subtitle style is no longer mistaken for the title. A subtitle
used to be left in the body with no styling and uncounted in the
reading time; it is now an ordinary paragraph.

Cards for more than articles on this site. The card builder (Designer
› Build a card) also makes cards for articles published elsewhere,
read from the summary a page keeps for social media and labelled with
the publication's name, and for books, looked up from an Amazon link's
ISBN through Google Books and Open Library, with the cover shown whole.
Videos too: a Video tick puts a play button over the card's picture,
for a video on this site ("Video · 5 March 2024") or a YouTube or
Vimeo link, looked up through the service's own oEmbed. Cards for
anything off the site open in a new tab. **Re-export the stylesheet
before adding a book or video card.**

Apply Styles to DOCX no longer asks which template to use: the window
already shows it, with Change beside it. You are asked only when no
template has been chosen, or the chosen one has been moved or deleted.

Wrapped pictures can be outdented into the margin like pull quotes:
a new Outdent setting under Pictures in Designer › Article styles,
0 by default, so nothing moves until it is set. The style preview now
includes a picture. **Re-export the stylesheet to use it.**

Links can be underlined or not, article-wide: a new Links setting in
Designer › Article styles, left to the site by default. Share icons
and a boxed PDF link are never underlined.

Link colours for the byline and the PDF link: the text colour (the
default), the site's link colour, or a colour of your own, typed or
picked. The PDF link can also be Same as byline. This also fixes the
PDF link and byline showing the site's link colour when they should
have matched the text: Squarespace colours links in a Code Block with
a more specific rule, which outranked the converter's. The Article
styles window is also wider, so no setting is cut off at the right.
**Re-export the stylesheet for any of these.**

A picture with text wrapped round it is no longer written inside its
paragraph. HTML does not allow that, and browsers coped by breaking the
paragraph apart, leaving its text without its paragraph spacing. The
picture now comes just before the paragraph, which flows round it.
**Reconvert any article with a wrapped picture and re-paste it.**

Also fixes a blurb that went missing when Word applied its "Blurb
Char" half. That happens when the text is selected without the
paragraph mark; it looks the same in Word, but the converter read only
paragraph styles. A paragraph whose text is all in a house style's
Char half is now treated as that style; one only partly in it
is reported.

### 1.6.0

Applying styles from a template now shows what the template actually
contains rather than looking for a fixed list of names. The styles are
grouped — the ones the converter understands first, then the house
list, then everything else — with the useful ones ticked already. The
choice is remembered per template and asked again only when the
template changes. This also fixes a quiet gap: the converter has always
recognised Author and Title styles that the old fixed list never
copied.

A PDF link, switched on in Preferences, sitting just after the reading
time. Each conversion asks for the file name, which can be typed or
filled in by picking the file; the article links to /s/ plus that name,
and the name is printed above the code so it is uploaded under exactly
the right one.

The article link card rules have moved into the exported stylesheet, so
they live in Custom CSS with everything else. A card no longer carries
its own styling, which means deleting the first card from a profile
page can no longer strip the styling from all the others.
**Re-export the stylesheet and re-paste it; then re-paste any profile
page cards already built.**

### 1.5.1

Fixes the share links. The script that fills them in only looked inside
pull quotes, so the article-wide row added in 1.4.0 kept its placeholder
and every one of its links pointed back at the article. An article with
that row and no pull quotes got no script at all. Both are fixed, and
the article-wide row shares the article's own title.

**Any article published with the article-wide share row needs
reconverting and re-pasting.**

### 1.5.0

Photographs. A picture in a Word document is no longer written into the
article as a megabyte of encoded text. Each one is saved to a folder
beside the article, and the article carries a conspicuous marker where
it belongs. How wide the picture is shown in Word becomes its share of
the text column, so it keeps its own shape; Word's text wrapping becomes
a float, with the picture taking the full column on a narrow screen. Alt
text and a Word caption come across, and any picture without alt text is
reported. Designer then Place the pictures swaps the markers for the real
thing once they have been uploaded, with a srcset so the browser takes a
suitable size.

Footnote callouts are fixed. Every Word-track article until now had its
reference numbers in square brackets, which came from the Word reader's
own default; they are now bare numerals, matching the InDesign track. A
reference that an author also superscripted by hand arrived wrapped
twice and rendered microscopically; those are now unwrapped.

**Articles published before this release should be reconverted and
re-pasted** — for the brackets, and because they still carry their own
copy of the styling from before 1.4.0 moved it to Custom CSS. The
stylesheet has new rules for figures, so re-export it from Designer.

### 1.4.0

A linked byline. The Author style now produces "By" and the names in
the order written, each linked to that author's profile page, with the
address worked out from the name. Articles with no profile page yet are
flagged above the code with the exact address to create.

A Designer menu: every article style laid out by element with a browser
preview, the stylesheet ready to paste into Custom CSS, and a builder
for article link cards on profile pages.

Styling has moved off the article. The .txt carries classes only, so
the look comes from Custom CSS and one edit reaches every article ever
published. The .html still carries the styling so it renders on its own
when checked. **Articles published before this release keep their own
copy of the old styling and should be reconverted and re-pasted.**

Also: styles are applied to whichever Word documents are already
chosen, several at once; a pull quote can no longer be the last thing
in an article; blurbs and article notes are centred; Hebrew inside an
English sentence is tagged; and the update download now opens at the
folder the app is in.

### 1.3.0

Preferences. What goes into an article, and in what order, is now yours
to set: the blurb, article note, reading time, author bio and a new
article-wide share row can each be included or left out and moved
around the article body. Heading alignment, reading speed, whether the
article carries its own styling, and where finished files are written
are all settings too, with one button to put everything back to the
defaults. The guides open inside the app, and an article can be dropped
straight onto the application.

### 1.2.0

The guides come with the app: a Guide button opens them, so they always
match the version in use. A release that carries no download for your
machine now says so rather than offering the wrong one. Adds a page for
whoever builds the web pages, published at the address above.

### 1.1.0

Checks GitHub for a newer version, at startup and on demand, and
offers to download it to a folder of your choosing. The new version
is saved alongside the old one rather than replacing it. The startup
check can be switched off in the window.

### 1.0.0

First release. Converts Word documents and InDesign exports into
HTML for a Squarespace Code Block: footnotes that link both ways,
pull quotes placed beside the paragraphs they quote, verse, Hebrew
set right to left, reading time, and the house front matter.

Every converted file begins with a hidden comment naming the version
that made it, so a published article can always be traced back.

## Licence

MIT. See `LICENSE`.

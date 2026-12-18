# TechDeck v0.8.14 - Organizer First

[![Tests](https://github.com/OzymandiasOne/TechDeck/actions/workflows/tests.yml/badge.svg)](https://github.com/OzymandiasOne/TechDeck/actions/workflows/tests.yml)

**TechDeck** is a standalone Windows desktop application that delivers automation tools
for Electric Boat ASA manufacturing workflows
to colleagues who can't run Python directly. No installs, no PATH changes - just run
the `.exe`.

---

## What's New in v0.8.14 - Organizer First

Most of this update came from your feedback. Thank you for keeping it coming :)

### 922 FormingFinder

- Now prints the Bent Plates list for you, as `Forming <batch> CS.pdf` next to the
  forming binder. Every cell on the sheet is centered, and the "CHECK IN WITH QA"
  note now stays at the bottom instead of being wiped.
- Now reads the PO from the Pallet & Rod Organizer first. It only falls back to the
  QF-QU-09 when the organizer doesn't have what it needs.
- A plate 1" or thicker that the PO still marks for bending now goes into its own
  `_Problem Drawings.pdf` instead of the forming binder, since we only form plate
  under 1". It stays on the Bent Plates list, grouped at the bottom with "ERROR" in
  red, and 922 Kitting now gives it no FORMED tag. Flat bars are never held back.

### 922 Production Packets

- The steps window now has two steps, and you can only pick one of them at a time.
  Step 1 builds the production packets (the cutting list and the packet drawings),
  and step 2 is the same as before.
- Step 1 now makes the batch's sheet in the EB 922 Material Use Tracker for you.
- The cutting list now opens on an Overview sheet.
- Every page of `_Problem Drawings.pdf` now says which cutting list sheet it's on.
- The note heading on pallet 2 is now a darker gold, so it's easier to read.

The tracker sheet is new, so check the first few it makes.

### 922 LST Organizer

Now reads the PO from the Pallet & Rod Organizer first, and only falls back to the
QF-QU-09 when the organizer doesn't have it. The report's Extra section is gone: a
file the batch's PO doesn't know now shows under Needs Review.

### Customer DXF Analysis

Parts exported mirrored now come out right: their outlines close and their holes
sit on the correct side. Curved edges are now read too, so those outlines close and
measure.

### Fixes

- 911 Setup, 911 Teams Cards and 911 Remove Ticket now find the schedule under its
  new name, GDEB Schedule. Since the rename they couldn't find it unless you had
  typed its path into Settings, which was an oversight on my part.
- A few apps used whichever sheet was open when a workbook was last saved. They now
  find the right sheet by its headers.

### Feedback Fixes

- 922 Production Packets: step 1 and step 2 can't both be selected.
- 922 Production Packets: the yellow note heading on pallet 2 is a few shades darker.
- 922 Production Packets: every Problem Drawings page says which sheet it's on.
- 922 FormingFinder: plates 1" or thicker go into their own Problem Drawings binder.
- 922 FormingFinder: centered cells, the QA note stays, and the list prints itself.
- 922 Production Packets: the tracker sheet and the Overview sheet.
- 922 FormingFinder and 922 LST Organizer: the Pallet & Rod Organizer is read first.

---

## What's New in v0.8.13 - Plate Times

Most of this update came from your feedback. Thank you for keeping it coming :)

### New app: 911 Plate Times

You pick a job or quote folder and it gives you the plate cut time for every
nest in it, straight from the nest packages. It's made for work that comes with
no EB batch list, like Rhoads jobs and EB's own quotes.

- It looks through the subfolders and reads every nest package it finds:
  thickness, part numbers, quantities and work orders. A PDF that holds several
  packages is split into each one.
- The times are worked out the same way 911 SSPO Award Review does it, in a
  workbook with the same columns. The columns only a batch list can fill (due
  dates, scope of work, planner code and so on) are there but empty.
- A nest saved more than once in the folder is only counted once. The newest
  file is used, and a copy that disagrees with it puts a flag on the rows.
- Anything marked OBSOLETE or kept in an archive folder is skipped, and the
  console names it.
- It only times plate. Tube, angle, bar and strip nests go on a Non-Plates
  sheet with no time.

The workbook, `911 PLATE TIMES - <folder> - <date>.xlsx`, lands in the folder
you picked: a Plates sheet with a row per part and each nest's cut time below,
and a Working Forecast Input sheet with a row per nest.

The times come from finished D911 jobs. Nobody has compared them with a
finished Rhoads job yet.

### 911 SSPO Award Review

The Work Order column is now wide enough to read. The table of nests under the
rows made Excel fit the first four columns to it, which left the work orders
about 5 characters wide.

### 922 Production Packets

Step 2 now finds the 1Ds in the batch's TechDeck Packets folder on its own, so
it no longer asks you for a folder. If there are no 1Ds there yet, step 2 is
skipped, so you can leave it checked on a batch's first run. If the 1Ds are
there but none of them fit one of the batch's packets, the run stops and says
so.

### Fixes

- TechDeck could freeze while you picked a file or folder with the Sentry
  Drone. That's fixed now.
- My House: the moon now comes out on the Fireworks background.

---

## What's New in v0.8.12 - Where You Left Off

### 911 SSPO Invoicing Prep

- The close-out dates now pick up where your last close-out left off: the From
  date opens on the day after the last close-out you ran on that computer, so
  nests you already closed out don't come out again. If the dates you pick
  overlap your last close-out, an orange line under the dates tells you which
  days were already closed out. The first run after this update doesn't know
  your last close-out yet, so check the From date that one time.

- "PARTIAL 1" on the pricing master now matches the first shipment on the
  forecast, where the SubGroup is left blank. Those nests were coming out with
  no invoice number.

### 911 Setup

Inspection Sheets would sometimes stop partway with a "'bool' object is not
callable" error: Excel was busy for a moment and TechDeck didn't wait for it.
TechDeck now waits for Excel (up to 30 seconds) instead of stopping. 922
Kitting, 922 Production Packets, 911 SSPO Award Review, 911 Teams Cards and 911
SSPO Invoicing Prep use Excel or Word too, and they now wait the same way.

### 922 FormingFinder and Batch Auditor

A part with "BEND?" in its PO notes is now treated as a question, not a bend:
two flat plates on Batch 518 had "BEND?" typed on them and ended up in the
forming binder and on Bent Plates. FormingFinder now names those parts in the
console so you can change the note to BEND if the part really is formed. Batch
Auditor's forming check now reads the note the same way.

---

## What's New in v0.8.11 - Pick Your Steps

Nearly everything in this update came from your feedback. Thank you for keeping
it coming :)

### The Assistant can now pop out

Click **Pop out** at the top of the Assistant tab and the Assistant becomes a
small panel inside the TechDeck window. The panel stays on top of whatever page
you go to next, so you can keep it in view while you run your apps. Drag it by
its title bar, resize it from any edge, or drag it to a side of the window to
snap it there. Click the **X** to put it back.

### 922 Production Packets

- The run now opens with the same steps window as 922 Setup, so you choose what
  runs: **Build the cutting list**, **Bind the packet drawings**, and **Build
  the production run binders**. All three start selected, so on a batch's first
  run uncheck the binders step, because it needs your nested 1Ds. This replaces
  the setting in Settings > Apps.

- Click the binders step's name to choose what it builds: the marked up 1Ds and
  cover sheets, plus a checkbox for each binder (PALLET 1, PALLET 2, PALLET 3,
  and SAW TUBES). Anything you uncheck is left exactly as it is, so you can fix
  one cover by hand and re-bind just that pallet.

- Cell E1 of each cutting list sheet now shows the total length needed for that
  sheet. The total updates when you type a length in by hand.

- The cutting list's sheets are now in order: SAW.1, SAW.2, then 1.1, 1.2, 1.3,
  and so on.

- Pallet covers: the "BEFORE STARTING, PLEASE REVIEW NOTES:" heading now
  matches its pallet's color.

### 911 Setup

Part Description on the inspection sheets was coming out blank: the formulas
that fill it went missing from both SACO templates on October 23. The templates
were fixed on November 19. 911 Setup now also fills Part Description itself if
those formulas ever go missing again, and a popup tells you the template needs
fixing.

### 911 SSPO Invoicing Prep

The invoice date now shows in the invoice workbook instead of ######. The fix
in 0.8.9 only reached the PDF.

### The steps window

In 922 Setup, 911 Setup, 911 Batch Repeater and 922 Production Packets: when
you unchecked a step, the options under it still showed as checked and could
not be clicked. They now show unchecked while the step is off, and come back
as you left them when you select the step again.

---

## What's New in v0.8.10 - The Pull List

Both changes in this update came from your feedback. Thank you for keeping it
coming :)

### 922 Kitting: the material pull list is now the kit's cover sheet

The kitting paperwork now opens with the batch's filled pull list: the two pull
list pages are bound in front of each kit's PDF, filled from the batch's Pallet
& Rod Organizer Material QTY tab. The filled pull list workbook also lands
beside the PDF, so you can still add to it by hand.

### 922 Production Packets

- A batch that makes the same tube on more than one order now gets a print for
  every part made: the cutting list used to carry that tube once, so the nest
  came out a tube short and the packet held a single print. Each order's block
  in the binder now opens with its own stamped assembly sheet, and an order
  making more than one of a tube binds that many copies of the tube sheet.

- The pallet cover pages: the batch number now actually prints (every batch's
  covers said BATCH 508), each pallet now keeps its own color (pallet 1 green,
  pallet 2 gold, pallet 3 blue) instead of all green, and an order is now
  marked yellow when any of its materials is saw cut, not only when all of
  them are.

---

## What's New in v0.8.9 - The Cutting List

Most of this release came from the feedback you sent.

### New app: 922 Production Packets

You pick the batch and it works out the saw cut length for every tube on it, writes the
cutting list you feed the 1D optimizer, and binds the shop prints behind it, one binder
per source material.

The tubes, the pallets and the source materials all come off the batch's
`PO H{n} Pallet & Rod Organizer.xlsx`. A row counts as a tube when it carries a Base
Material, which is what leaves the plate and rod lines behind.

The cut length ladder, measured against 291 real parts on batches 500-504, 285 right:

1. A `( N SAW CUT )` note, or a bare parenthesis under a dimension, IS the cut length and
   is used as printed. Nothing is added.
2. Otherwise the assembly dimension plus 0.10" per ground end: `+0.10` for an end tube,
   `+0.20` for a middle tube of a 3-or-more tube assembly, because note 1 on every sheet
   models each jointed end 0.1" oversized for the grind.
3. A one-off tube with no assembly takes a parenthesised dimension if it has one, else the
   dimension as printed. A straight cut gets nothing added.

Everything rounds up to the tenth. A tube that belongs to an assembly is read off the
assembly sheet only; its own part sheet is opened for one purpose, to rank that assembly's
tubes by length. Pairing a dimension to its tube is by length rank, shortest to shortest:
nearest-callout scored 12 of 28 on the two-tube drawings and reading-order 24 of 28,
because a callout's leader points away from the tube it names.

Oversized tubes are saw cut, and SAW counts as its own pallet, numbered fresh from the
biggest tube down. Batch 505's hand-built packets run `SAW.1 = 6.0 X 6.0 X 0.50` down to
`SAW.6 = 3.0 X 3.0 X 0.375`, and all six matched.

It never quietly writes a guess. Two tubes on one assembly within half an inch of each
other get both lengths in length order plus an arrow in the Problem? column; a tube with no
drawing anywhere in the batch leaves its length cell empty, raises an action item, and ends
the run on a warning. The app only reads the batch, writes only files carrying `(TechDeck)`
in the name, and never merges, renames or deletes what is already in that folder.

What you get, in `Batch {n} - Documentation\Production Packets\`:

- `{batch} Tubes (TechDeck).xlsx`, one sheet per source material per pallet, named after
  its packet (`SAW.4`, `2.5`). The material number, batch and pallet run across the top,
  then Problem?, Parts Id., Length, Quantity, Order. The sheets come out in the Material
  Use Tracker's order for that batch, so the two read side by side. Where a material fills
  one pallet and runs onto the next, the organizer lists it again and you get a sheet and a
  binder for each pallet.
- A `TechDeck Packets` folder of bound drawings, one per source material, each named after
  its packet. Every binder reads the same way: for each order the assembly drawing first,
  then that order's own tube sheets, every page stamped with the order number and the saw
  cut dimension highlighted where the drawing gives one.
- `Production Packets Report (TechDeck) - Batch {n}.pdf` - what needs a look, what had no
  drawing, which tubes have no print of their own to bind, and the full cutting list.

### The second half: the production run binders

Off by default, because the 1Ds in the middle are nested by hand in software TechDeck does
not drive. Go to: Settings> Apps> 922 Production Packets and select
Build the production run binders.

The first half stops once the cutting list and the material binders are written, and says
what comes next. You nest the 1Ds, put the PDFs in a folder named after their packet
(`1.1.pdf`, `SAW.2.pdf`), then switch the second half on and run it again. It asks you for
that folder.

- Each 1D comes back marked up: the material line highlighted, a `drop:______` blank
  under the Total Bars box, and on a saw sheet a `pre-cut bar length:______` blank above it,
  because a saw bar is cut from stock of an unknown length. Everything is anchored on text
  found on the page, never on a coordinate.
- An estimated drop says where it came from. The Material Use Tracker's LENGTH column
  carries a `~` when the bar is a leftover drop rather than a fresh stick. That, and only
  that, puts a blue arrow and `DROP FROM BATCH n (ESTIMATED)` on the 1D, plus a `~` in front
  of the length. The batch named is the most recent earlier one that used the same item and
  left something over - batch 508's `1.2` points at 505 and its `2.1` at 506, because 507
  left zero of both. 7 of 7 on her own reference set.
- A cover page per pallet, built from the two Word procedure docs that ship
  with the app, one for tube laser parts and one for saw cut tubes. The pallet's order listing and its
  MATERIAL REQUIRED block are carried across from the Pallet Organizer. Orders whose
  material is saw cut come out yellow with their material rows grey, and every material
  group bands green.
- It binds `PALLET 1.pdf`, `PALLET 2.pdf`, `PALLET 3.pdf` and `SAW TUBES.pdf` into a
  `Production Run` folder, with the marked-up 1Ds and the cover pages kept beside them.
  Only the saw binder carries tube drawings, because the tube laser parts get programmed.
- A source material with no 1D is named in the console and in a popup at the end, and the
  run finishes partial rather than quietly handing over a short binder.

Step 2 reproduces all four of the reference binders page for page: 3 / 4 / 2 / 19 pages,
every page the same kind in the same place.

### Fixes

922 Pallet Stamper now reads a work packet that's been re-printed to a new PDF. That
kind of print has no text in it at all, only a picture of the text, so the stamper couldn't
tell the packet from a drawing and stopped with "no work packet found". It hit 13 orders across
batches 510-514. Page 1 is read as a picture when there is under 80 characters of
text to read - an emptiness test wasn't enough, because a packet TechDeck stamped in an
earlier batch carries that stamp as real text and nothing else. The Difficulty Stamper and
922 Setup identify packets the same way, so they got it too. 13 of 13 now read; of the 25
shop drawings in the same folders, 0 are mistaken for a packet; an ordinary packet never
reaches the picture reader.

911 SSPO Invoicing Prep: a date too narrow for its column printed as `######` on the
supplement PDF, because `ExportAsFixedFormat` prints exactly what is on screen. Excel is
asked which cells it is hashing and only those columns are widened, on date and number
cells only. A column is never made narrower, so the tuned supplement layout survives, and
the workbook on disk keeps the widths you set.

---

## What's New in v0.8.8 - Cards That Tell The Truth

Most of this release came from the floor feedback of 2026-10-19.

### 911 Setup gathers the NC files

A new stage, selected by default, copies every NC file for the batch out of the DSTV
folders into a new `Linear Inch Calcs\NC_DSTV` folder inside each nest folder. They sit
one or two folders down and were copied one at a time by hand.

The batch folder is spelled `DTSV FILES` on 68 of the 225 live batches, `DSTV FILES` on 4
and `DSTV FILES-COMPLETE` on 4, so it is matched by what the name contains. The walk is
recursive and the result is flat, which is what copying by hand produces.

**Nothing is ever overwritten.** 126 of 697 real nest folders hold two NC files with the
same name in different work-order folders, and 353 of those 380 pairs are genuinely
different files - a flat copy that overwrote would have silently lost real parts. An
identical file is skipped; a differing one is kept as `{work order}_{name}`. Both are
counted in the log. The hand-made `DSTVs` folder beside it is never touched.

Two details the requester confirmed before it shipped. **EB's file names are kept** -
"we use changing it as a way to track work progress", so renaming them to the work
order (the way the hand-made `DSTVs` folder does) would destroy that signal. **The
yard remnant is left behind** - "we do not use that file for anything". That is
matched on the FOLDER, not the file name: a survey of 60 live batches and 3,635 `.NC`
files found 150 under a `yard` folder and the same 150 named `Rem. Sq..NC`, so the two
rules pick identically today - but the folder is the structural fact, and a name rule
could one day drop a real part whose name contains "rem". What is left behind is
counted in the log.

### 911 Setup marks a nest the forecast has not caught up with

Two batches reached the floor with three blank columns on the nest sheet and a clean green
run. Not a lookup bug: those nests were the newest in their batch and were not in the
Working Forecast List yet. What was wrong is that nothing said so - the app warned in a
console nobody reads and handed over the workbook anyway.

The gap is now carried by the artefact. `NEST A4:C4` is filled yellow with a note on `A4`
naming the nest, the sheet and the date, and saying to re-run with only **Nest Workbook
Data** ticked once the forecast catches up. The run ends on a warning instead of a tick.
The columns stay blank; nothing is guessed.

### Teams cards report what really happened

TechDeck logged DONE when the webhook *accepted* the message, not when the cards existed.
On Batch 488 every run died inside the flow at 858 ms and the app reported a clean success
for 35 cards that were never created.

The 922 Setup card flow now answers, and the app reads the answer: how many cards it
created, how many were already there, and anything it could not do. A flow that dies
partway is reported as a failure instead of a success. 911 Teams Cards records only the
cards the flow confirms, so a card that failed stays in the queue and is offered again
next run rather than being written off as carded.

This is the first thing built on the Power Automate Premium licence. The other four card
flows still answer with nothing, which the app reports plainly ("Requested 31 card(s)")
rather than as an error, so each can be upgraded on its own.

**The card step now waits for the flow** - about a minute - instead of returning at once.
A post that outlives the platform's 120-second answer window is reported as still working,
never as a failure, because the flow is still creating the cards while it happens.

### 922 Setup's MPL stage runs again

"Fill Out MPL + Find Repeats" crashed on the first run of every batch in 0.8.7.9 and took
the rest of the run with it, so the batch lost its Teams cards, its pallet stamps and its
repeat pull as well as its MPL column. 922 Setup borrows that stage from 922 Batch
Repeater; the Repeater's helper gained an argument and only its own call site moved with
it. It shipped broken and stayed broken for six days.

Two layers now. A build gate fails on a cross-plugin call whose signature does not match
the sibling's, and the stage itself is wrapped so that any unexpected error becomes the
loud warning its docstring has promised since v2.6.0 and the remaining stages still run.

### 911 Remove Ticket drops the orphan operation pages

Floor request: the extra pages carrying `8000 THE ER ON THIS OPERATION.....`. The phrase
alone is not the test, and that is the whole ticket - graded on 394 real nest packets and
19,159 pages, 243 carry the phrase and 195 of them are genuine PART SKETCH pages that
simply list 8000 as a second operation. Deleting on the phrase would have thrown away four
out of every five. The orphans are exactly the pages with no `PART:` field. Swept over the
whole corpus: 48 orphans removed, 195 real sketch pages kept, 0 wrongly removed.

### Fixes

- **The seasonal theme reaches everyone.** Professional users were carved out of the
  seasonal default silently, and the picker stocked itself from the same gate, so the one
  control that could undo the state was hidden by it. Professional keeps its sober feature
  set - the look changes, the crawlies stay away.
- **A sleeping laptop is no longer reported as a hang.** The clock keeps counting through
  sleep on Windows, so a machine that slept overnight woke to a stale heartbeat and the
  watchdog dumped every thread. Twelve of the thirteen stack dumps in the first field debug
  report to reach us were this, one of them 38,913s - 295KB of log, which is exactly where
  a real hang goes to hide.
- **911 Baked Beans Wild Ride** handles a DYPN that ends in a letter.
- **ASA: The Video Game** - Woogy's message box holds the war instead of running under it,
  and a random event can no longer drive your counts negative.

---

## What's New in v0.8.7.9 - The Assistant Update

Every feature in this release came from a suggestion. All of them are on the Assistant page.

### Meetings and blocked time

Enter the meetings and blocked time in your day and the planner builds around them. One-off
by date, or weekly on the days it falls on, with an off switch for a meeting that has been
paused. A meeting is deliberately not a task: no priority, no estimate, nothing to check
off, and it never turns up in your task list. It shows on your agenda with no tick box, it
is counted apart from your own work so it cannot flatter your hours, and it is left out of
the calendar export, because it is already on your real calendar and writing it back would
import a second copy of every standing meeting. Schedule tab, **Meetings**, or `/blocks`.

Reading the meetings off Outlook is not built. That is a real piece of work (the Graph API
and sign-in inside a locked-down tenant), and the calendar export already goes the other
way.

### Waiting on someone

Select the checkbox on a task and say who has it, which is optional. A waiting task is kept
out of your planned day, because booking an hour for work you cannot start is how a plan
loses trust by 9am. It is never dropped though. It comes back on its own line naming who you
are waiting on, and once it has sat longer than three days it nudges you to follow up, once
a day. The number of days is yours to set in **Reminders**. There is a **Waiting** filter on
the Tasks tab, a chip on the row, and `/wait <task> on <who>` / `/unwait` / `/waiting`.

The clock starts only when the flag goes on, so correcting a typo in the name cannot defer
the nudge forever.

### Clock in on a task, and see where the time went

Each task row has a play button. Press it and the clock runs, press it again and it stops,
and a chip under the terminal says what is running. Only one task runs at a time. A session
under a minute is treated as a mis-click and dropped. A clock left running from an earlier
day is capped at 8 hours and marked `(auto-closed)` rather than claiming your night.
`/clockin` and `/clockout` do the same, and `/log <task> 45m` books time you did not clock.

The new **Time** tab adds it up, per task and per day, for Today, This week, Last week, This
month or Everything, biggest first, with a session-level CSV for Excel. It does not grade
anybody, it does not correct your estimate from the clock, and it does not invent
categories: the row is the task, because that is the only grouping the numbers actually
have. Grouping by area or role needs a tag on the task, which is the next build rather than
a guess.

### Steps inside a task

A long project stays one thing in your list instead of eight look-alikes. Type the steps one
per line, through the same grammar as a task line (`order the tube 20m due friday`), so each
one carries its own time and its own date. Tick them off with one click behind a
`2/5 steps` chip, with a `next: ...` line while folded. A step's own date gets its own
overdue nudge, which is the milestone people actually miss.

Steps are never planned separately: the task stays the unit the planner places, or the day
fills with fragments. Their estimates roll up into the task's estimate only when you press
the button for it.

### Search, and the Assistant's own theme

- A search box on the Tasks tab, over the titles, the notes, the links **and** the steps,
  because "I know I wrote that PO number down somewhere" has to find it wherever it was
  written. It composes with the Open/Waiting/All/Done filter, and an empty result says what
  was searched for instead of looking like an empty backlog. `/tasks <text>` does the same.
- The Assistant can wear its own theme, separate from the rest of TechDeck. Settings,
  Personalization, **Assistant Page Theme** ("Follow the app theme" is the default), or
  `/theme <name>` / `/theme off` in the terminal. A custom theme that is later deleted
  leaves the page following the app rather than landing somewhere you never chose.

### Prompts come up in front of whatever you are in

A run asking you for a folder or a choice used to open its window behind Excel or Teams with
nothing but a taskbar flash, and then sat there waiting while you had no idea it wanted you.
Windows is not willing to let a background process take the foreground, so asking politely
was never enough. Every prompt, picker and finish box now comes up on top. The one exception
is the Windows file picker itself, which is not ours to re-flag: its owner window is lifted
instead, which puts the picker in front with it.

### Six apps now tell you when something needs you

A run that failed, or whose output will make the next app do the wrong thing, finishes with a
popup instead of leaving the news in the console. 902 DXF Prep (no pricing workbook, or no PO
rows, either way no QTY workbook), 911 PO PDF Extractor (nothing extracted), 922 Batch
Repeater (`922 MPL.xlsx` open in Excel, so nothing saved), 922 FormingFinder (Bent Plates
rows with no SOURCE MATERIAL), 922 Kitting (no Bent Plates sheet, no DYPN column, or a FORMED
tag that could not be written) and 922 Runtime Genie (no `.lst` files, so the estimate came
out at zero).

Everything else stays in the console on purpose. A popup that fires on a healthy run teaches
people to click it away.

### 922 FormingFinder reads the order's own PO

A formed part whose PO calls it by another number came out of the Bent Plates sheet with no
PPN and no SOURCE MATERIAL, and 922 Kitting stamps FORMED off that column, so the kitting
paperwork shipped a formed part untagged (Batch 499, order FK411600: CAD named the bar
`H6512163-H17-2` while every PO calls that piece `-1`).

- The PPN is never blank when the DYPN is filled, because it is the DYPN without its last
  segment. True on all 173 rows of that batch's PO. Only the SOURCE MATERIAL can be left for
  you now.
- When the part number does not match outright, every row of that PPN is considered, the
  order's own PO first and the batch master second, minus anything that cannot be a formed
  part. Exactly one row left wins. Two means no answer, because a coin flip here puts FORMED
  on the wrong kit row.
- The batch master PO is the authority for the part list, and an order folder's copy is a
  last resort. Each copy holds the whole batch PO as it stood when that folder was built, so
  an older one still carries rows the master has since had corrected out.
- A SOURCE MATERIAL you filled in by hand survives a re-run. A blank never overwrites a value
  that is already there, and the console says what it kept. A real value still overwrites, so
  a wrong cell is not frozen.

---

## What's New in v0.8.7.8 - Halloween Update

Fun Halloween stuff has been added. TechDeck now switches itself to the Halloween theme for
October (Oct 1 to Nov 2); pick any other theme in Settings if you would rather not, and it
stays that way until next year. Have a look around My Account and My Stuff.

### New app: Puppet Master (Games)

A new Games cartridge has turned up in My Stuff. It is found, not bought. Working out how to
play it is part of the fun, so nothing more is said here.

### 922 Setup now puts source material labels on cards that already exist

Running Generate Teams Cards again on a batch that was already carded never added the
material labels, because cards that already exist are skipped. The "Apply pallet labels to
existing cards" stage is now **"Apply labels to existing cards"**, with **Pallet labels** and
**Source material labels** both selected by default. Select that stage on its own and the
materials land on the cards already on the board. Pallet and REPEAT labels are left alone,
and it never makes a duplicate card. Additional changes include:

- If you unselect "Fill Out MPL + Find Repeats" on purpose, the "cards going up WITHOUT repeat
  tags" popup no longer stops you. You get one line in the console instead. If that stage runs
  and fails, it still warns loudly.
- The master quote is now found in `2 - Planning\Batch Setup\Quote`, so the "quote workbook is
  missing" warning is gone.
- The "order has no work packet" warning now uses the stricter packet check below.

### 911 SSPO Invoicing Prep: partial shipments now get their own invoice number

A nest shipped in parts was getting the first shipment's invoice number and ship date on
every supplement. Each partial now gets its own. It matches the **SubGroup** first (PARTIAL 1,
PARTIAL 2 and so on, the same on the pricing master and the forecast), then takes the
shipment closest to the close-out week: one inside the week, otherwise the earliest one after
it. It never reuses a shipment from before the week. If it cannot tell (a tie, or nothing
eligible), the Invoice # and date are left blank, no PDF is made, and the nest is named in
the finish popup, so keep the SubGroups filled in on both sheets for a split nest.

- The Workorder Close Outs sheet had come out with all 76 columns of the pricing master, junk
  and #DIV/0! included, which was an oversight on my part. It is back to the right 20 columns.
- The Close Outs sheet now has **Total Price per WO** in column U.

### 922 FormingFinder, 922 Kitting and 922 LST Organizer now handle a PO part number that disagrees with its PPN

Sometimes the PO says `H7658162-H3-2` and the drawing says `H7658162-H3DR-2`. That formed part
came out on Bent Plates with no PPN and no SOURCE MATERIAL, Kitting then stamped FORMED on
every kit line with that part number (rods included), and LST Organizer listed the tube as
missing and needing review at once. All three now match it. If a formed part still cannot be
matched, FormingFinder warns you to fill PPN and SOURCE MATERIAL on Bent Plates before
running Kitting, and Kitting never stamps a rod FORMED.

Bent Plates now comes out finished, with thin borders on every filled cell and the yellow
header row, so nobody formats it by hand after a run, and a rerun with fewer parts leaves no
empty boxes.

### 922 Pallet Stamper and 922 Difficulty Stamper now stamp the work packet only

The red stamp sometimes landed on the part sketch or the customer print, and the real packet
stayed blank (6 of 252 order folders across four batches). A file is now stamped only if its
first page proves it is a work packet. Pallet Stamper also cleans a stray stamp an old run
left on a sketch or print. If a folder holds PDFs but none looks like a work packet, or a PDF
cannot be read, a popup lists those orders to check by hand. Nothing is skipped silently.

### 922 Batch Repeater finds the master quote

Every run had been logging "the quote workbook is missing" and typing new MASTER PARTS rows
from tube serials only. The quote is now found in `2 - Planning\Batch Setup\Quote`, and rows
typed wrong while it was "missing" are corrected on the next normal run.

### Every app now picks its folder instead of asking you to type a path

**911 PO PDF Extractor, 911 Sketch Extractor, 911 Remove Ticket, 911 Setup, 922 Batch
Repeater** and **Batch Auditor** used to ask for a pasted path or a typed batch number, and a
typo failed the run with "not found" or quietly grabbed the wrong batch. A folder window now
opens where the folder usually is and you pick it; closing the window cancels the run cleanly.
Remove Ticket only asks if no folder is saved in Settings, and still asks you to type the
batch number because it prints that on the page. Batch Auditor's 911/922 is a button choice
now. One behaviour change, on purpose: 922 Batch Repeater no longer creates a new batch
folder; 922 Setup's folder step is the only place that happens.

### MieTrak Tools now explains hardware codes

**Code Reference** and **Code Reader** are tabs at the top right of the Hardware Code
Generator: how a code is built, which fields each hardware type needs, the full option lists
(imperial and metric, with a filter), and a reader you paste a MieTrak code into to get it
read back piece by piece, with any piece it does not recognise flagged. The generator shows
"what this code says" under its result. Switching tabs or tools no longer wipes the code you
were building.

### Sheet Metal Calculators

Numbers you type into a calculator are still there after you click another calculator and
come back. Before, the form reset to its defaults.

### The Blue theme is gone

Anyone who had Blue selected opens to Dark and needs to do nothing. A custom theme you made
and named "blue" is kept.

### From your feedback

- 922 Setup labelling the repeats instead of the source materials: both causes fixed, above.
- 911 SSPO Invoicing Prep returning the first invoice number for every partial shipment:
  fixed, above.

---

## What's New in v0.8.7.7 - Batch Check

### New app: 902 Batch Validator

**What it does:** use this on a 902 batch and it tells you which parts are missing files
or have corrupted data.

It reads the part list off EB's Offload to ASA workbook (or the pricing workbook if
present), so you can run it the day the batch lands. Then it opens every DXF and IGES to
check there's actual geometry in the file, and finally it reads the prints in the WPDD
folder. The part number on the prints has weird formatting the system struggles with, so
it uses our system from the Inspection Dimensions app to parse the data. A 90 page book
takes about two minutes.

- A part lands on the flagged list for one of four reasons: no DXF was sent, the DXF is
  empty or damaged, the IGES is corrupt or holds no part outline, or no print was sent.
- EB sends each part as a DXF and an IGES pair, so the two are checked separately.
- It only reads the batch. Nothing is moved, renamed or changed, so it is safe to run
  before or after 902 DXF Prep.

**What you get at the end:** one file in the batch folder, `{batch} - BATCH VALIDATION
REPORT.pdf`. The first page is the counts, then every part on the list with Issue Y or N
and what is wrong in plain words. The next page breaks the problems down by kind, and
lists the print pages it could not tie to a part so you can check those by eye. The
flagged parts are printed in the console too, so the list can go straight into a message
to EB.

**How to run it:** run this on either the batch folder or the folder with the part files
in it. Both work.

### 911 LST Organizer final report has been overhauled to match 922 LST Organizer

The pull report is now one color-coded PDF, the same as the 922 one, instead of a text
file. Missing parts and nests it could not find in red, revision letter swaps in blue,
then the pull list grouped by nest. The popup at the end names the parts with no .lst
file, and the last line in the console opens the report when you click it. The 922 one
got that clickable line too.

### 911 Setup: Scribe verification sheet now fits the nest

Previously both SACO templates' sheet contained room for 24 parts, which was an oversight
on my part. So on a bigger nest everything past the 24th part never appeared. The table
now expands to the correct length of the nest. So a 26 part nest now actually prints 26
lines. Additional changes include:

- **Parts are now in the same order as the nest package summary**, which is the order QA
  walks them in at final inspection. The inspection sheets follow the same order.
- **Where the nest package and the BATCH LIST disagree on a quantity, the package's
  number is now the one written**, highlighted yellow, with both numbers named in the run
  summary. It used to keep the BATCH LIST number.
- **On a plate run the MIL SPEC column now follows the stock.** Carbon plate is N/A.
  Non-ferrous plate gets each part's own MIL spec, read off the labeling block at the
  bottom of that part's PART SKETCH page. A part with no spec printed is left blank and
  the console names it.
- **The whole NEST tab is centered now**, not just the top of it.

### 902 DXF Prep

It now works on a batch the day it arrives: the part list can come from EB's Offload to
ASA workbook, before the pricing workbook exists. It also recognises EB's longer file
names now (the `_R_AS_1F01_of_1_FLAT-PATTERN#1` kind), which were being moved to the
EXTRA folder as unrecognised.

### Fixes

- **911 Setup was not checking part quantities on plate nests.** It compared each part
  against the nest package for shape work only, because a plate work order is written
  differently (`3X24-814` rather than `XX700969`). On one plate nest that meant 4 of 34
  parts were actually checked. All of them are checked now. For the record, across 682
  parts in 14 batches every quantity agrees with its package.

---

## What's New in v0.8.7.6 - Paperwork Complete

### New app: MieTrak Tools

**What it does:** you pick a small MieTrak helper from a list, make your choices from
dropdowns, and get the code you need, ready to paste into MieTrak.

- The first tool is the **Hardware Code Generator**. Pick the material, the hardware
  type, the thread and the length (or the screw size, for a washer), and it builds the
  hardware part number. A 1/2-13 by 2 inch zinc plated grade 5 hex head cap screw comes
  out as `HWZP5-HHCS-H13-2`.
- It covers cap screws, nuts, washers, studs and set screws, imperial and metric.
- The codes are spelled exactly the way the standalone hardware code program spelled
  them, so they match what is already in MieTrak.
- It writes no files and touches no batch. **Copy Code** puts the code on the clipboard.

**How to run it:** it is under General in the Library. More MieTrak helpers will be
added to the same window over time.

*(MieTrak Tools shipped in 0.8.7.6 but was left out of that release's announcements.
This entry was added afterwards.)*

### 911 SSPO Invoicing Prep fills in the invoice and prints it

Once a nest has its packing slip / invoice number in the Working Forecast List
(the PS/Inv column), the Invoice Supplement comes out with the invoice number and
the ship date already filled in, and a PDF of the supplement lands in that nest's
Invoicing Docs folder as `ASA Invoice No. XXXXX Supplement.pdf`, right next to
where the Mie Trak invoice goes.

- A nest with no PS/Inv yet gets a blank Invoice # and no PDF, and the popup at
  the end names it. Fill the forecast in and run again, or print that one by hand.
- The nest's pricing calcs come along too. For shapes, the Linear Inch Calcs
  folder is zipped into Invoicing Docs. For plate, the LINEAR INCH CALC workbook is
  copied in. A nest with neither is named in the popup and everything else still
  runs.

### Part sketches come out complete

- **A PART SKETCH page that lost its drawing gets it back.** Sometimes the report
  server prints a sketch page with "The resource of this report item is not
  reachable" where the picture should be. 911 Setup and Remove Ticket now find that
  part's sketch pictures in the batch's own WPDD SKETCHES folder and put them on the
  page (extra views get their own page right after). The pictures are also copied
  into a `Sketches` folder inside the nest folder. It only ever looks in the batch
  you are working on, never in another batch.
- **The material is on every sketch.** The same material that goes in the cover's
  Material Type cell (HSS, OSS, CRES316 and so on) is now written into each PART
  SKETCH's MATL: box, so the shop can scribe from the print.

### 922 Setup

- **Source material labels and Apply pallet labels to existing cards now start
  checked.** Clear them on a run that should skip them.
- **The BATCH PROGRESS card goes in the batch's HOLD bucket**, on its own, instead
  of sitting among the order cards.

### Fixes

- **922 LST Organizer: tubes reported missing that were right there.** On Batch 491
  the PO spelled 9 of the 38 standard tubes without the hyphen before the sheet
  (`R8652362H11G-4A`) while the files on disk had it (`R8652362-H11G-4A`), so each one
  was listed as missing and as needing review. Both spellings now match.

---

## What's New in v0.8.7.5 - The Manual

### TechDeck now has a User Guide

Type **/guide** in the console, or open **Settings** and click **Open User Guide** under
Help & Feedback. It is an illustrated manual with a chapter for every app: when to use
it, what to have ready, what you click, what you get at the end, and what to do when it
complains. It is rebuilt with every update, so it always matches the version you are
running.

### 922 Setup finds repeats before it makes cards

A new stage, **Fill Out MPL + Find Repeats**, runs right after Batch Folder Setup:

- The 922 MPL is filled out up front instead of at the end of the run.
- A repeat order's Teams card is created in **MODEL CHECK** with the **REPEAT** label
  already on it. Nothing to tag or drag afterwards.
- The Batch Repeater's **Label REPEAT cards in Teams** option is now a second pass, off
  by default. Select it only for a batch that was carded before this update.

922 Setup also makes the **BATCH PROGRESS** card for you: same title, same 14 checklist
items in the same order, sitting at the top of the batch bucket.

### 911 SSPO Invoicing Prep takes the whole pricing master

Feed it a copy of the entire pricing master and a close-out date range. Rows whose
**Firm VPD** falls inside the range are closed out, and the **Workorder Close Outs** and
**Workorder Material Status** reports are written into the invoicing folder for you.

### Fixes

- **922 Batch Repeater said it couldn't read the Quote MATERIAL PRICING sheet** when the
  whole `EB 922 H# Quote.xlsx` workbook was missing. It now says the file is missing and
  where it looked.

---

## What's New in v0.8.7.4 - Plate Work

### 911 Setup now handles PLATE batches

**What it does:** tick **PLATE batch** in the checklist window and the whole run is set
up for plate instead of shape.

- It copies the **911 PLATE BATCH** workbook into each nest folder and drops the
  **PLATES** scribe-verification form into PRODUCTION PAPERWORK, instead of the shapes
  versions. Until now every batch got the shapes paperwork, plate or not.
- **MIL SPEC comes out as N/A on carbon plate.** The MOVE TICKET in the nest packet
  carries its own FERROUS flag, and that flag decides - stainless, nickel alloys and
  aluminum keep their real spec. The app never guesses off the material name.
- **The scribe sheet's UNIQUE - TRACE column is filled from the TRACE/MIC column of the
  working forecast.** On shape batches that column is correctly N/A; on plate it is real
  data someone had to remember to type. If the forecast has no trace for a nest, the
  cell is left blank for you - it never writes N/A on a plate run.

**What you still have to do:** tick the box each plate run. It resets to SHAPE every
time on purpose, so a leftover tick from last week's plate work can never quietly put
plate paperwork on a shape batch.

### 911 Scripting Prep: type the shared PO values once

- The **PO Data** sheet now has an input block on the side: PO NO, LINE, PART REV,
  STANDARD CLAUSES, SHIP TO and PROMISE DATE are typed once there and every line fills
  itself. A line that differs can still be typed over directly.
- The PO number is pre-filled from the award review's filename and shown in red -
  check it, don't trust it.
- **SOPO becomes SOUTH PORTLAND** in the division column, spelled exactly the way
  Mie Trak wants it.

### 922 Difficulty Stamper: the blue label stays on the drawing

The packet cover still gets its difficulty stamp, but the blue DriveWorks DIFFICULT
label is no longer removed from the part drawing - the floor kept losing that marker.
Drawings that earlier versions already stripped still read as difficult, so their
packet stamps keep working.

### Fixes

- **The Run Selected button shivered on some screens** - a vibrating shimmer whenever
  tiles were ticked, and a small shake clicking a tile. That was the glow animation
  fighting Windows display scaling. The glow now breathes without moving a pixel; same
  fix applied to the tiles' hover and running effects.

---

## What's New in v0.8.7.3 - Scripting Prep

### New app: 911 Scripting Prep

**What it does:** it builds the SSPO scripting sheet for you, out of an award review
somebody has already checked, instead of it being typed out line by line.

- It reads the **Working Forecast Input** sheet on the award review - one line per nest,
  already checked - and looks each source material up in the **Working Forecast List** to
  get its designation and its size.
- It works off a read-only copy of the forecast. The live file is never opened, so it
  doesn't matter who has it up.
- Columns that need a person - PO NO, LINE, PROMISE DATE, part rev, clauses, ship-to -
  get their heading and stay blank. PART REV, STANDARD CLAUSES, SHIP, QTY and UNIT PRICE
  can be set once in the app's settings when they're the same across a whole award, so
  you're not retyping them on every line.
- It never guesses a material. Anything it can't find in the forecast is left blank and
  listed for you, not filled in with something close.

**What you get at the end:** one workbook saved next to the award review, with a
**PO Data** sheet and a **Part Data** sheet. Everything the app worked out is in red, so
at a glance you can see what came from it and what's still yours to fill in. If anything
didn't resolve there's a third sheet called **Unresolved** naming the nests that need
their material and size typed in - delete that sheet once they're in. It isn't created at
all when everything resolves.

**How to run it:** run **911 SSPO Award Review** on the award package first - this app
runs off the workbook that one writes. Then run Scripting Prep and pick that
`911 SSPO AWARD REVIEW ...` workbook when it asks. Your Forecast and Inventory Reports
folder needs to be synced, not cloud only.

### Fixes

- **911 PO PDF Extractor is back, and you need to add it to your Home screen once.** It
  got replaced by Scripting Prep in the last round, which was wrong - the two do opposite
  jobs. The extractor reads an incoming PO packet from EB; Scripting Prep builds the
  outgoing scripting sheet. Both ship now and an update won't remove it again. That
  earlier change took its tile off Home, so add it back from the Library once and it will
  stay.
- **A dead tile left behind by that same renaming clears itself** the next time you start
  TechDeck. If you had a tile that did nothing, that was it.
- **911 Inspection Dimensions starts with no nests ticked**, the same as 911 Setup. You
  tick the ones you want instead of unticking the ones you don't - reading a whole order
  is the exception, so it's no longer the default.

*Developer note: Java Tutor moved out of `plugins/` into `tools/devkit/`, which the build
excludes wholesale - it is dev-only and structurally cannot ship.*

---

## What's New in v0.8.7.2.1 - Bevel Angles Patch 1.0

A patch on top of v0.8.7.2. Everything below in the v0.8.7.2 notes still applies -
this fixes what that build got wrong.

**The drawing reader never started in the v0.8.7.2 build.** 911 Inspection Dimensions
came back with "no PART SKETCH pages found" on packets that plainly have them, and read
zero parts. The reader itself was fine; three of its parts were missing from the
installer. The library loads them by name out of its own settings file rather than
importing them normally, so the packaging step never saw them and left them out - and the
folders still shipped, empty, which is why it failed with a confusing message instead of
an obvious one. All three now ship, and the build refuses to run if they ever go missing
again.

**A dead reader now says so.** That failure was reported as "no PART SKETCH pages found",
which sent people hunting the packet instead of the app. Anything the reader can't start
or can't open now says exactly that, and the run stops instead of writing a confident,
empty report.

**Angle tolerances were wrong on the sheet.** An angle read off the drawing was written
as a plain number, so Excel gave it the same tolerance as a length - roughly a tenth
either way instead of a degree. Weld-prep angles were always correct; only angles read
off the drawing were affected. They now carry the degree symbol, so the form picks the
right tolerance.

**A misread number reached an inspection sheet.** A `.78` whose leading dot the reader
lost became a 78-inch dimension on a 13-inch part. Every real length on these drawings is
printed to two decimal places, so one without a decimal point is now thrown out - but only
the length half of a callout, never the degrees, because a chamfer's `45` is genuinely a
whole number. Nothing disappears quietly: a thrown-out reading is listed with what it read
and what it probably should have been. If it ever throws away something real, there's a
setting to turn it off without waiting for an update.

**Pointing it at the whole 911 QTDR folder started reading everything.** The app looked
one level down for work and, finding none, swept up every loose PDF sitting beside the
order folders - so picking the top-level folder kicked off a run across the entire
program. It now works out what you picked from what is actually on disk, refuses the
911 QTDR root outright and says why, and for an order folder gives you a tick-list of its
nests with all of them ticked.

**The report is now written for the person checking the sheets.** It used to be saved into
the nest folder and you had to go and find it. It now opens in a window when the run
finishes, with a Save as .txt button that puts a copy in the folder you picked. It leads
with what needs a second look - unsure readings, thrown-out numbers, weld preps needing a
decision, tolerances somebody typed in by hand - then what went on each tab, what was left
alone, and what was skipped as reference only. The drawing's own notes and the title-block
fields the sheet already carries are gone.

---

## What's New in v0.8.7.2

**911 Inspection Dimensions now fills in the weld prep angles too.** The app already read
the bevel codes off the drawings (KB114 and friends), but it stopped there, because the
angle isn't printed on the drawing - it lives in the Electric Boat bevel book. All 947
bevel sheets have been transcribed and now ship with the app, so a code on a drawing turns
into a real number on the inspection sheet. Some things worth knowing: the prefix isn't
always KB - SB, FB and WB preps were being skipped entirely before, and SB alone is 198 of
the 947 sheets. A callout like `KB114  NS & FS` is two entries, one per side, not one. A
VOIDed code writes nothing and tells you which code replaced it. And a prep whose sheet
prints no angle at all now lands in a "needs a decision" list instead of quietly writing
nothing - a prep that contributed nothing used to look exactly like one that was never
read.

**And it recovers codes the reader gets slightly wrong.** Checked against 90 real packets
(684 weld preps), a small share of codes came back mangled - a `1` read as a capital `I`, a
leader line touching the code and reading as an extra digit. Every code in the book is a
prefix plus digits, so those are corrected outright. Where a digit is genuinely lost, the
app names the closest in-book code in the report but never substitutes it - `KB122` is 53
degrees where `KB112` is 40, and a guess on a QA form isn't worth it. Across those 90
packets every genuine code resolved.

**Apps that read from OneDrive are faster.** Files that live in the cloud have to be pulled
down before they can be read, and apps were doing that one file at a time in the middle of
the run. Now the download starts in the background while you're still answering the
prompts, so the waiting overlaps with the work instead of stacking on top of it.
FormingFinder, 911 Setup and the 922 LST Organizer use it.

**FormingFinder - the same part on two orders.** If one batch builds the same part number
for two different orders, only the first one used to make it into the Forming binder and
the Bent Plates sheet; the second was dropped silently. Both are tracked now, and both get
a binder copy.

**Kitting - orders with more than ten parts print in full.** The standard Bin Label &
Checklist page has room for ten parts, so an eleventh part just fell off the bottom with no
warning. Those orders now print on the Larger Bin Label sheet instead, which holds fifteen,
and they keep their place in the kitting PDF.

**911 LST Organizer - the new 1D diagram format.** The nesting software started writing
part lines as `503887 / H4112842-34` (with a slash) instead of a hyphen, and the app read
those diagrams as having zero parts, so every run failed with "No part ids found". Both
formats work now.

### Feedback Fixes

_"Can the Pallet Stamper check for the ASA title block and not stamp batch and pallet info
onto the drawings?"_ - Fixed, and it turned out to be worse than "sometimes". The stamper
took the first PDF in the order folder, and Windows sorts `Binder1.pdf` ahead of the work
packet - so once the Batch Repeater has dropped drawing binders into the folders, the stamp
went on the drawing and the packet the floor actually reads stayed blank. That's 223 of 252
live order folders today. The suggested test is exactly the fix: the app now reads page 1
and identifies the packet by the absence of the ASA title block, which is on every drawing
and no packet. Stamps an earlier run left on drawings are removed. The Difficulty Stamper
had the same "first PDF" rule and was fixed with it.

_"When you stop typing in an Assistant quick note for a second, the cursor jumps back to
the start of the first line. Is that meant to happen?"_ - No, that was a bug, and it's
fixed. The "second" was the autosave: saving refreshed the notes list, and rebuilding the
list re-opened the note you were already in, which reset the cursor mid-sentence. It now
leaves the note alone when nothing actually changed.

_"911 SSPO Award Review kept failing with 'No such file or directory', and renaming the
award folder to something shorter made it work."_ - That was Windows' 260-character path
limit, not a missing file. The Pilot Program folder tree is already about 190 characters
deep before an app writes anything, so one descriptive output name tips it over and Windows
refuses the write - while the error message points at a folder that's plainly there. Fixed
everywhere, not just in that one app: around 215 file operations across all 25 apps now go
through a helper that removes the limit, and a build check stops a new one from slipping
in. Existence checks were the sneaky ones - they answered "no" for files that were right
there.

---

## What's New in v0.8.7.1

**911 Inspection Dimensions - a new app that fills your inspection sheets.** Point it at a
batch and it reads every PART SKETCH drawing in the nest packages, pulls off each
dimension, and types them onto that part's QF-QU-09 inspection tab - the same tab 911
Setup created. The drawings are pictures with no real text in them, so the app reads them
the way you do: by looking. All of that happens on your machine; nothing is sent anywhere.
It also captures the weld preps - the KB codes on their leader lines, with the side each
one applies to. REF dimensions and numbers inside drawing notes are excluded and listed
separately so you can see what was skipped. A tab that already has numbers on it is never
touched, so re-running is safe. TYP dimensions land last on the list, since the drawing
prints them once but the feature repeats - copy the tail entries down as needed. This one
is early and experimental: check its work while you get a feel for it.

**922 Setup - Pallet Labeler stage.** If a batch got its Teams cards before the Pallet &
Rod Organizer was filled in, those cards went out with no pallet labels - and re-running
Setup would duplicate them, not label them. The new Pallet Labeler stage (off by default)
fixes exactly that: it finds the existing cards and puts the right pallet labels on them.

**922 apps - pick the batch folder.** No more typing batch numbers into 922 apps. You pick
the `Batch NNN` folder instead, the number is read from the folder name, and a queued run
of several 922 apps asks once, not once per app.

**Formed flat bars.** Flat bars are now formed in-house, and the paperwork keeps up:
FormingFinder gathers formed flat bar PDFs (`BAR F`) alongside formed plates, and Kitting
tags those parts FORMED just like bent plates.

**Kitting - catch missing source material before printing.** If any kit line has a part
but no source material, Kitting now stops BEFORE anything prints and shows you the lines -
fix and re-run, or proceed anyway with a warning.

**Difficulty Stamper - the label moves, it doesn't multiply.** Once an order's work packet
is stamped DIFFICULT, the blue label is stripped off the part drawing itself, so the
paperwork the floor sees is the single source of the flag. Re-runs stay honest either way:
no double stamps, and an order that's no longer difficult gets its old stamp removed.

**Updates that fail can retry.** A failed update download now offers a retry instead of a
dead end, and the manual "Check for updates" button reports what actually happened. Updates
also exit the app cleanly now.

**After a crash, TechDeck offers you a debug report.** If the app went down hard, the next
start offers a one-click debug report you can send in - no more reconstructing what
happened from memory.

**Smaller fixes.** The Assistant gives a real answer to "what is this" instead of a shrug.
App diagnostics now land in a rotating log file, so weird one-off problems are diagnosable
after the fact.

### Feedback Fixes

*"Entering thicknesses one file at a time is tedious when a batch has a lot of parts."*
The Customer DXF Analysis thickness page now has a "Same thickness for all files" box -
type the value once, apply to all, done. Rows stay individually editable for the odd
different plate, and the page itself was compacted with the buttons up top so long batches
don't push them off screen.

*"Holes and slots drawn as polylines aren't detected, so no offset is applied."* Correct,
and fixed. Older DXF exports (R12-style, common in customer files) draw everything as
old-style polylines, which the offset engine skipped entirely. It now reads and offsets
them like everything else - including shapes "closed" by repeating the first point, and
circles drawn as two-arc polylines. Verified against the reporting crew's own files.

*"Offsets for 1.25-3 inch plate should be .094 but came up as .063."* The automated bands
were right - the .063 came from the Adjust Dimensions dialog, which always prefilled the
flat 1/16" default no matter the plate. The dialog now asks for plate thickness and
prefills the correct guideline amount, and the applied amount shows on the toolbar so you
can verify it at a glance.

*"Parts showed as unable to offset, yet the DXFs measured up to 1/4 inch over nominal."*
Two guards, one honest answer. Offset failures are now reported per feature, with reasons -
the rest of the file still offsets, and the failed features are listed by name. And every
offset pass now stamps the file, so offsetting a file that was already offset warns you
first and defaults to NOT stacking another pass on top.

---

## What's New in v0.8.7

**A new Assistant page.** There's a new tab in the sidebar: your own desk inside TechDeck.
It's a terminal you can talk to, with a Schedule, a Tasks list and Personal Notes beside
it, and a command line along the bottom that works from any of them.

**Talk to it, and nothing gets filed behind your back.** Type whatever you want at the
terminal - think out loud, complain about OneDrive at 6:40 in the morning - and Woogy
answers. Nothing you say becomes a task, a note or a calendar entry unless you actually
ask for it: press "Add a task", type `/task`, or say "remind me to call Dan at 9am". Your
conversation is kept between sessions, and it never leaves your machine.

**Build a schedule that fits the day.** Tell it what's on your plate - one line per job,
however you'd say it out loud ("fix the PO sheet 45m urgent due friday") - and it lays out
a real timetable. Anything due today goes first, then whatever gives you the most back for
the time it costs, so five quick wins don't sit behind one big job all morning. It pads
every estimate (everyone under-estimates), works around your meetings and your lunch,
splits long jobs across gaps but never into useless five-minute slivers, and leaves a
breather after a long stretch. Anything that won't fit is listed with the reason instead of
quietly disappearing.

**Send the plan to Outlook.** Export it as a calendar file and open it - the whole day
lands on your real calendar, so the reminders reach you on your phone and in meetings.
Markdown and plain text exports are there too for pasting into Teams.

**Reminders while you work.** Windows notifications before each block starts, a summary of
the day each morning, and a once-a-day nudge about anything past its date. It never fires
late, never fires twice, and stays quiet outside your working hours. These come from
TechDeck itself, so they only arrive while it's open - that's what the calendar export is
for.

**Notes to yourself.** Nested bullets, Tab to indent, saves as you type.

**922 Difficulty Stamper.** A new app that carries the DriveWorks DIFFICULT label forward
onto the paperwork the floor actually sees. It reads every part drawing under an order's
CAD-AND-SHOP-PRINTS folder, and if any part carries the label it stamps DIFFICULT in red on
page one of that order's work packet, sitting just below the pallet stamp. Re-running never
double-stamps, and an order whose parts are no longer difficult has its old stamp removed.
Drawings it can't read are reported rather than treated as clean.

**Set your own profile picture.** My Account has a proper identity card now: your picture,
your name, your email. Hover the circle to change it. Your picture shows next to your
messages in the Assistant, and clicking it there brings you back to My Account.

**Smaller fixes.** Saving a PDF could fail on files the app still had open. The "Build Your
Own" tile in My Stuff shows the beyblade you actually built rather than a placeholder.

## What's New in v0.8.6.13

**911 Teams Cards is now its own app.** Card generation has moved out of 911 Setup into a
separate tool, so you can post cards without running a setup and run a setup without
posting cards. It needs no batch number - the EB 922 Schedule's queue is the work list -
and it reads whichever batches happen to be waiting. 911 Setup still offers the stage as
an optional first step if you want both in one pass, but it now starts switched off.

**Pick exactly which nests get a card.** The new app opens a tick-list of every nest
waiting on the schedule, showing each one's difficulty, its saw-cut or tube-laser routing,
and its due date. Everything is ticked to begin with, so carding the whole queue is still
one click. Anything you untick stays queued and is offered again next time.

**The schedule keeps itself up to date.** As work completes, TechDeck now advances the
STATUS column for you instead of leaving it to be retyped: a nest moves off the card queue
once its card is posted, and off the setup queue once its batch is set up. Only nests that
genuinely reached the next stage move, and if someone else has the schedule open the cards
still go out - the console just lists the rows to change by hand.

**911 Setup remembers your action checklist.** The window that asks which steps to run now
reopens with whatever you picked last time, saved between sessions and across updates. A
site that always skips a step sets it up once instead of unticking it on every run.

**Cancelling a run now reports as cancelled.** Closing an app's first window used to play
the success sound and award tickets for work that never happened. Backing out of any
folder picker, file picker, or checklist window is now recorded as a cancelled run.

**Difficulty labels are working again.** The rating column on the EB 922 Schedule was
renamed, and TechDeck was still looking for the old name - so it quietly stopped finding
any ratings at all. Packets stamped no difficulty label and Teams cards carried none.
Column lookups now tolerate a heading that has had words added to it.

**Smaller fixes.** A run-completion message could come out with two lines run together.

### Feedback Fixes

*"Could the Teams card generation be separate from 911 Setup? I don't want to make Teams
cards every time I run the setup - sometimes I re-run the setup because something changed
and I just want an updated version."*
911 Teams Cards is now a standalone app, and the stage inside 911 Setup defaults to off.

*"Sometimes I only want to make a couple of Teams cards. Ideally I'd be able to select
which of the orders in the schedule I want, and only make those."*
The new app opens a tick-list of the waiting nests; untick any you don't want yet.

*"Could the schedule's status column be updated automatically as cards are made?"*
It is - nests move to NEED SETUP when their card posts, and to NEED MODEL once their batch
is set up.

*"911 Setup feels less streamlined now - we have to keep toggling off the Teams card
generation and the difficulty label before we can enter our batch number. Could there be
default toggle sets?"*
The checklist window now remembers your selection between sessions, so those toggles stay
where you leave them.

---

## What's New in v0.8.6.12

**922 Setup creates Teams cards again.** On v0.8.6.11 the card post was accepted but the
flow behind it failed before creating anything, so a run could report DONE with no cards
appearing on the D922 PIPELINE board. The posted payload had lost its bucket list in the
v0.8.6.11 reordering change; it's restored, and the payload is now covered by tests so a
required field can't silently disappear again. If your batch got no cards, just re-run
the Generate Teams Cards stage - nothing was half-created, and existing cards are never
duplicated.

**FORMED tags land on the plate, not the rod.** Some parts carry a formed plate AND a rod
under one part number, on two PO lines with different source materials. When the PO had
no BEND note, FormingFinder recorded whichever line came first - often the rod - and
Kitting then stamped FORMED on the rod's kit row while the actual plate went unmarked
(Batch 485 had roughly thirty of these coin-flip parts). FormingFinder now reads the
source-material descriptions and records the plate (THK) line; a BEND note still wins
outright, and a part it can't disambiguate gets a warning naming it instead of a silent
guess. For an affected batch, re-run FormingFinder and then Kitting to reprint correctly.

**LST reports stop counting one tube twice.** A tube can be spelled `-4` on the PO and
`-4A` on the shop file (or the reverse) - the same physical piece renamed between
systems. The 922 LST Organizer treated those as two problems: a "missing" tube AND a
"needs review" file. Both directions now match as one piece, the pairing is printed in
the summary and marked on the report, and a genuinely different piece number still goes
to Needs Review. The 911 LST Organizer gets the same matching for parts on the 1D
diagram, logged and marked `OK as` on its report.

**Batch Repeater checks repeat shop prints up front.** After pulling repeats it now
verifies each repeat folder has its CAD-AND-SHOP-PRINTS folder and the tube cut files in
the 7000 folders beneath it - looking only, nothing is moved. A repeat missing them used
to surface weeks later as "missing tubes" on the end-of-batch LST report; now it's a
warning at pull time, while the source batch is still easy to fix. Orders with no tube
parts are noted as normal, never flagged.

---

## What's New in v0.8.6.11

**911 Setup now creates your modeling cards in Teams.** A new first stage reads the
`EB 922 Schedule` and posts one card into the **MODELING** bucket of SOPO D911 PIPELINE
for every current-pipeline row marked DEPT. 911 with a status of NEED TEAMS/SETUP. Each
card carries the job's difficulty and whether it's a saw-cut or tube-laser job, and the
`Program` field is left off for anything that isn't tube stock. The stage runs before the
batch prompt and doesn't need a batch number, so you can tick it on its own and TechDeck
won't ask for one. Re-running is safe - cards already posted are skipped rather than
duplicated, and nests with no specified work are passed over.

**911 Setup marks how hard each job is.** Every cover sheet now carries a colour-coded
SIMPLE / MEDIUM / DIFFICULT label read straight from the schedule's rating column, and
the setup run finishes with an action checklist so nothing gets missed on handoff. The
label can be switched off if you don't want it.

**922 Setup stamps pallets before it pulls repeats.** The two stages ran in the wrong
order, so repeat orders - and the repeat binders distributed into the root order folders
- could pick up a pallet stamp meant for the current batch. Stamping now finishes first,
and repeats are left clean.

**902 DXF Prep reads the right sheet, and recognises more part numbers.** It could latch
onto a hidden FORMING or PRICING staging sheet instead of the real PO sheet - those
hidden sheets carry the same headers - and silently produce a three-row QTY output. It
now only ever scans visible sheets. The part-number pattern has also been widened to
match the schemes actually appearing on real POs.

**Customer DXF Analysis applies customer guideline offsets for you.** Switch on
**Automated offsets** and enter plate thicknesses once for the whole batch; each file
then opens with guideline offsets already applied to a working copy - holes and cutouts
grown by the thickness band, capped at twice thickness, with a warning under half
thickness, and the outer profile untouched. Save overwrites the original, Export writes a
copy, and either advances the review queue. Enter now drives the whole review flow, and
circles are reported by diameter rather than cut length.

**Apps you remove from a kit stay removed.** Taking an app out of a kit could leave it
still queued to run - the tile was gone from the screen but the selection behind it
wasn't cleared. Removing an app now actually removes it from the run.

**A freeze now explains itself.** If TechDeck stops responding or closes unexpectedly,
it captures what it was doing at the time, so a debug report sent after a restart still
explains the original problem instead of arriving empty.

**At Woogy's Emporium.** The Sentry Drone kill-cam picker is now a gadget you can buy and
arm per app, rather than something that just happens - My Stuff's SET UP window controls
which apps use it. Beyblades join the fidget spinner collection, built from swappable
tops, bottoms and centres, and the spinner art no longer clips or renders oversized on
the store tiles.

**Also:** a new `/moredetails` console command opens a per-app reference covering setup,
how each app works and what it outputs; long item names no longer clip on store tiles;
plugin logs now flush before the completion banner so the banner prints last; and DXF
exports no longer pick up a byte-order mark that made some machines reject the file.

### Feedback Fixes

*"The text boxes on the 911 cover sheets don't look right."* The cover stamp now matches
the requested layout - two left-aligned lines with labels (`BATCH: S036`, `NEST: 503884`)
instead of one centred line - matched to the supplied sample within about a point.

*"The Which Feature list on the feedback form is out of date."* That dropdown is now
built from the app library at runtime, so new apps appear automatically, and retired ones
are marked as retired before dropping off entirely.

*"The 922 Teams cards come out in reverse alphabetical order."* Cards are now posted in
the order that makes the bucket read A-Z top to bottom.

---

## What's New in v0.8.6.10

**911 Batch Repeater v3 - rebuilt around the Master Parts List.** Repeats are no longer
found by scanning old batch folders: the Repeater now looks up every part in each nest
against the 911 Master Parts List (compiled from all completed nests) and copies each
repeat part's CAD files - SolidWorks model, drawing, and PDF - from its completed source
nest into a **REPEAT** folder inside the target nest, organized per part. A new
nest-selection window lets you expand any nest and toggle exactly what it grabs (models,
PDFs, overwrite existing). And when a nest turns up no repeats, the report now tells you
why: its parts are genuinely new to the catalog, or their source folder couldn't be
found. (The old NC-file and inspection-library grabbing is retired.)

**Cancel works everywhere, and the run banner tells the truth.** Every app now checks
for cancellation inside its long loops, so Cancel stops a run promptly - mid-scan,
mid-batch, mid-PDF - instead of waiting for the current sweep to finish. An app that
finishes with skipped stages or a failed step now ends with a visible WARNING instead of
a green checkmark, and the end-of-run banner reflects the real mix of outcomes. Closing
TechDeck while an app is running now asks first, then gives the run a moment to stop at
a safe point instead of cutting it off mid-write.

**Settings saves fixed.** A race between two parts of the app could silently revert
just-saved settings; saving is now atomic and race-free. (The same bug had frozen
several achievements - see Feedback Fixes.) TechDeck also gained its first automated
test suite, guarding this and the rest of the core run logic on every build.

**Safer updates.** The auto-updater now verifies the downloaded installer's SHA-256
fingerprint before running it, so a corrupted or tampered download can never launch.

**911 SSPO Award Review v2.8** - Two new columns close out the output table: **EB
Machine** and **EB Fuel**, read from each nest packet's front-page header table (the
Machine/Gantry and Fuel cells) and repeated on that nest's rows - verified across all
142 packets of Awards 8, 9, and 10.

**Sentry Drone targeting.** Batch picking got an upgrade: 922 Setup's batch pick, and
the 911 Batch Repeater's batch + nest pick, now run through a Sentry Drone overlay -
lock onto the batch folder, zoom inside, lock as many nests as you want, then execute
the strike (locked nests run with the default grabs). Full sound design included. It's
on by default and toggleable in Settings ("Sentry Drone mode"); the Professional theme -
or any hiccup in the effect - falls back to the standard Windows picker automatically.

**UI polish** - On/off options in app Settings render as proper toggle switches; ticking
a stage's checkbox in 922 Setup's master window no longer pops the stage open; the 911
LST Organizer got its own theme-aware folder icon.

### Feedback Fixes

Changes in this release that came directly from submitted feedback - thank you, and
keep it coming.

- *"The Move Ticket Omit cover page doesn't identify its batch and nest, and the
  Material Type is left blank once the move tickets are removed."* - The cover is now
  stamped with the batch and nest in bold red beneath the Quality Requirements block,
  and the blank Material Type cell is filled in automatically (in black, matching the
  form) from the removed move tickets. Applies to 911 Remove Ticket and the 911 Setup
  print-packet step that uses it.

- *"Inspection sheets should include a QF-QU-09 slot for every piece, with the hull
  code shown under each part number."* - 911 Setup now generates one inspection slot
  per piece with the hull code under each part number, and the blank template tab is
  hidden in the finished workbook.

- *"Please put the scribe-verification Word doc in a folder like PRODUCTION
  PAPERWORK."* - 911 Setup now files the QF-QU-15 scribe-verification doc into a
  **PRODUCTION PAPERWORK** subfolder of each nest folder instead of dropping it loose
  (re-running on an existing batch moves the old loose copy in, too).

- *"There should be an easier way to submit suggestions."* - A **Submit Feedback**
  button now sits at the bottom of the left sidebar, one click away from anywhere in
  the app.

- *"The Batch Repeater should only pull orders whose numbers match exactly."* - Repeat
  matching is now exact end-to-end, so an order can no longer partially match a
  similarly-numbered one (e.g. -H1 picking up -H11) - only true repeats are pulled.

- *"The first four achievements never make any progress, while the rest keep
  climbing."* - Root cause found: the settings bug above was reverting the app's
  total-run counter on every run, freezing exactly the achievements that read it. It's
  fixed, and the lost progress heals automatically the first time this version starts.

- *"The ASA game's doesn't have enough ways to influence A-Frame demand when tube surplus piles up."* 
  - The sleeping animation was redrawn, and new gameplay levers let you influence A-Frame demand 
  directly. Plus, a few more things...

- *"Solar panels in the ASA game should have more uses beyond powering the server."* -
  Solar fields now anchor the reworked power economy: the trading AI and the drone
  fleet both draw real power that solar has to supply, and the late game builds on it
  from there.

- *"The Help & Feedback text is hard to read in some themes."* - Secondary text
  everywhere now takes its color from the active theme instead of a fixed gray, and
  updates immediately on theme change.

---

## What's New in v0.8.6.9

**Sharper tile icons across the board.** Ten of the app's hand-drawn tile icons were
redrawn for a cleaner, more consistent look - calculator, copy, lamp, magnifier, ruler,
stamp, toolbox, QR, scissors, plus the ASA game's cartridge. They recolor correctly in
every theme. Purely visual; nothing about how the tools work changed.

**Runtime estimate reworked (SSPO Award Review).** The primary plate-cut estimate is now
derived from actual production throughput (pieces per hour) rather than the older
feed-rate model, with the thickness break tuned per shop feedback and a matching
Analysis sheet.

**922 Setup gains a Batch Folder Setup stage** at the front of the run, and awards
tickets per stage completed (5 each). Multi-PPN orders now get their work-packet PDF
placed in every relevant folder.

**New app: Sheet Metal Calculators** - A library of shop calculators behind a simple
picker. Pick a calculator on the left, fill in the fields, get the result live. Three
to start - **Flat Length** (bend-allowance flat length from K-factor, thickness, inside
radius/ID/OD, and bend angle), **Bend Deduction** (OSSB / bend allowance / bend
deduction), and **Material Weight** (by sheet size or area) - with more being added one
at a time.

**922 LST Organizer v3** - Rewritten matching end to end: aggressive filename
normalization with order-PO and suffix fallbacks, EXTRA files (on disk but not on the
batch PO) called out, and one color-coded PDF report reconciling the PO's tube count
(total / oversized / target-standard) against what was actually pulled. Anything it
can't confidently place lands in a Needs Review folder instead of being guessed at.

**922 Batch Repeater v2.4** - Now keeps the 922 Master Parts List up to date on every
run: writes the batch's PO column and folds each order into the MASTER PARTS catalog
(how many times every part has been made, in which batches, and under what alternate
names), and the MPL gained a formula-driven ANALYSIS sheet of stats and charts.

**922 Pallet Stamper v1.2** - Stamps that fail on the first pass are retried after the
main run, and anything that still can't be stamped is listed in a manual-stamp report
instead of being silently skipped.

**Errors in plain English** - Common user-fixable failures across every app now end
with a clear problem-plus-fix message instead of a technical traceback - including a
workbook you have open in Excel, which now names the file to close and re-run. Failures
that can't be self-diagnosed point to the retry / debug-report path.

**General family** - Apps that belong to no production family (QR Code Generator, Batch
Auditor, Customer DXF Quoting, Sheet Metal Calculators) now wear a visible General
badge instead of sitting in an unlabeled bucket. Also fixed: 911 LST Organizer reads
multi-nest 1D cutting diagrams with spaced nest prefixes correctly.

---

## What's New in v0.8.6.8

**922 Setup is now the whole 922 batch-prep sequence in one run.** Launching it opens a
master window listing the stages - **Generate Teams Cards**, **Batch Repeater**, and
**Pallet Stamper** - each toggleable, run top to bottom. Click a stage's name to reveal
its options. The batch you pick for the Teams cards carries through automatically, so
the later stages never re-ask for it. (The standalone Batch Repeater and Pallet Stamper
tiles still work exactly as before.)

**Generate Teams Cards builds the full pipeline.** One run creates the batch's five
buckets in order - HOLD, BATCH {n}, MODEL CHECK, 7000, SHOP READY - and one card per
order folder, each labelled with its pallet (PALLET 1/2/3) straight from the batch's
Pallet & Rod Organizer. An "Apply source material labels" option (off by default) adds
each order's tube source materials as labels too. Re-running finds the existing buckets
instead of duplicating them.

**Batch Repeater now finishes the job in Teams.** After pulling repeats and
distributing CAD prints + binders, it labels each repeat's card REPEAT and moves it to
the batch's MODEL CHECK bucket automatically. Both steps are toggleable from the master
window, and a dry-run setting previews exactly what would be labelled without posting.

---

## What's New in v0.8.6.7

**911 SSPO Award Review** - The 911 Runtime Estimator has a new name to match what it's
actually for: reviewing an SSPO award package. Two new output sheets ship with it. **Shape
Ft Req** gives receiving the stock feet required per shape nest, computed from the Summary
of Batches lengths (each length rounded up to the foot, then summed, with a grand total).
**Working Forecast Input** lays out one row per nest in the Working Forecast List's own
input-column order - Source Material / Pieces / Orders pulled from each nest packet plus
the shape Total Ft Req - so the whole block copy-pastes straight into the forecast.

**911 SSPO Invoicing Prep** - Each Batch+Nest pricing workbook now lands in its own
"BATCH NEST Invoicing Docs" subfolder, ready to collect the rest of that nest's invoicing
paperwork. The run also writes a top-level "D911 Workorder Close Outs {date}" workbook
(source columns carried over verbatim with styling, Scheduling Group set to "Closed") for
closing out the work orders. The ASA Invoice Supplement logo is sized correctly and stray
wrap-text formatting is gone.

**Updater polish** - Installing an update no longer flashes console windows during the
restart handoff, and release notes in the update dialog no longer clip under the progress
bar.

**Submit Feedback** - The Help & Feedback button is now "Submit Feedback" everywhere it
appears, matching what it does.

**ASA: The Video Game v2.3** - The endgame transition is now a proper two-beat "Exit
Strategy" final project that converts all remaining reputation into compute before the
probe phase begins - no more stranded resources heading into the finale.

---

## What's New in v0.8.6.6

**911 Runtime Estimator v2 - exact linear-inch cut times** - Plate cut times are now
measured, not banded: each work order's DXF geometry is parsed (lines, arcs, circles,
polylines - every cut layer) and the exact linear inches of cut are divided by a
thickness-driven feed rate. Runs off an award package (the folder of order folders,
before batching) so work-scope and machine review can happen up front. The output
workbook gained an **Analysis sheet** (thickness/material/layering/data-quality charts,
DXF-coverage callout listing any parts whose DXF is missing, flagged-deviation list),
an auditable **Equation column** that spells out every row's math, Multi-Layered and
LI-deviation columns with row highlighting, and remnant dimensions. Rows with no DXF
fall back to the old thickness band and are flagged red. (The separate 911 Linear Inch
CutTime app was absorbed into this and removed.)

**New app: 911 LST Organizer** - Pick a nest's PRODUCTION PAPERWORK folder and it pulls
exactly the .lst files that nest's 1D cutting-pattern diagram lists into an LST
subfolder - including parts cut from other batches, which are found automatically and
prefixed with their nest. Missing files or unresolvable nests raise a blocking warning
so nothing is silently skipped.

**Reliability** - Reading a workbook that OneDrive holds cloud-only no longer fails with
a confusing "File is not a zip file" error; the file is hydrated and retried like every
other OneDrive read (this had bitten 911 Setup).

**ASA: The Video Game v2** - Full 16-bit rebuild that now runs the complete arc: the
business act (yard, tech team, trading desk, A-frames, drones, space program with a real
power economy), the probe program that transforms the whole interface, a first-contact
war against the Woogs with an upgrade tree and real attrition combat, and an actual
ending. Plus: Mr Beans' eyes follow your cursor on the Home tile.

---

## What's New in v0.8.6.5

**New app: 911 Baked Beans Wild Ride** - Point it at a folder of filled "NC style baked
beans" calc workbooks and it consolidates every part into one review list (DYPN, Batch,
Nest, Total Bevels, Total Complex Bevels, Total Cut Lin) with live totals, sorted by
batch/nest/part, saved into that same folder and named from the batch + nest the sheets
themselves declare. Sheets that haven't been calculated yet are flagged instead of
silently skipped. The folder is the only question it asks.

**QA Gemba Analyzer** - Now tracks **Missing Material? (Y/N)** on every rework event,
with a matching chart filter and group-by. The demo seed data is gone (the log starts
empty and real), and the shared rework workbook now lives in the QA team's Gemba folder
in the ASA Quality Management System library, found automatically on any machine that
syncs it.

**Library & window polish** - Library tiles now match Home (family badge in the corner,
family prefix dropped from names); admin-only console commands are gated behind
`/admin`; the window's minimum size follows only the page you're looking at, so Home
and Library shrink properly and store pages can't force the window to grow.

---

## What's New in v0.8.6.4

**Four new apps**
- **902 DXF Prep** - first app in the new 902 family: pick the folder holding a batch's
  part files and run any/all of three processes (checkbox picker, all selected by
  default): builds the IGES CONVERT folder + a formatted QTY spreadsheet from the PO,
  cleans DXF filenames and sorts them into AutoCAD-sized folders of 25, then recombines
  and reconciles everything against the PO (missing parts listed in a text report,
  extra files moved to an EXTRA folder, quantity prefixes on multi-qty parts).
- **922 Setup** - reads a batch's order folders and creates one Planner card per order
  in the D922 PIPELINE plan automatically.
- **QA Gemba Analyzer** - first app in the new QA family: log rework events to a shared
  workbook and explore them in a chart dashboard (pie/column/stacked, time windows,
  group-by toggles), with a one-click printable Gemba Pack PDF.
- **911 SSPO Invoicing Prep** - splits an SSPO pricing sheet into one workbook per
  Batch + Nest (each in its own "Invoicing Docs" folder), each with a generated ASA
  Invoice Supplement tab (PO / PO Line filled from the Working Forecast List
  automatically), plus a top-level Workorder Close Outs sheet.

**Tickets & Woogy's Emporium** - Successful runs and feedback submissions now earn
tickets, spendable at Woogy's Emporium (My Account > Ticket Counter): fidget-spinner
skins, furniture and decorations, backgrounds, a Friend, and a purchasable mini-game.
Everyone starts with 75 tickets - enough for a first toy. A new Achievements tab awards
bonus tickets for milestones.

**My House (Garden)** - A new My Account tab: click the house to reveal the interior,
furnish it with Emporium purchases (indoor + yard items), watch your tree grow with app
usage, and meet Buddy - a purchasable pig who wanders the yard and uses your stuff.

**Folder picking, not path pasting** - Apps that need a per-run folder (902 DXF Prep,
911 Runtime Estimator) now open the standard Windows folder dialog instead of asking
you to paste a path into the console.

**Professional theme** - A clean light look that also hides the games and playful extras;
made for running TechDeck in front of clients.

**Fixes & polish** - 911 Runtime Estimator files structural shapes (tube/angle/bar) onto
the Non-Plates sheet correctly; batch numbers asked once and shared across same-family
apps in a multi-run; run-completion sounds for window apps fire at the real finish;
LST Organizer / Pallet Stamper no longer count system folders; stuck run-spinner fixed;
smaller installer (unused components trimmed).

---

## What's New in v0.8.6.3

**Feedback submission works on every OneDrive setup** - Submitting a suggestion
(Settings > Help & Feedback) could fail with "Workbook Not Found" on machines that
synced the QTDR library directly instead of the whole SharePoint site. TechDeck now
locates the shared suggestions workbook across every sync layout, so feedback saves
reliably. The batch apps also auto-detect a directly-synced library now, without a
manual folder setting.

**911 Setup flags missing forecast data** - If a nest isn't found in the Working Forecast
List (most often because the forecast is out of date or not fully synced on that machine),
911 Setup previously left columns A-C blank and still reported success. It now ends with a
clear warning listing those nests and how to fix it, and locates the forecast columns by
header so a reordered sheet can't silently break the lookup.

**Console polish** - The hidden `/friend` companion's musings were rewritten, and the
`/fidget` spinner was remade as a clean, theme-coloured, symmetric pixel-art spinner that
`/clear` puts away.

---

## What's New in v0.8.6.2

**Cloud-only OneDrive files download automatically** - On a freshly synced machine,
files can exist in name only (contents still in the cloud). Apps previously crashed with
a cryptic "Invalid argument" error the moment they read one - now every app asks OneDrive
to download the file and continues, or stops with clear instructions if OneDrive can't
(applies to all 911/922 apps, FormingFinder included). Tip: right-clicking the Pilot
Program folder and choosing "Always keep on this device" makes everything faster.

**Cancel actually cancels** - Cancel now works even while an app is waiting at a console
question, the button immediately shows "Cancelling..." so you know it registered, and a
double-click can no longer accidentally start a brand-new run the instant the old one
stops.

---

## What's New in v0.8.6.1

**911/922 apps find their folders on every machine** - On a fresh install, the batch
apps only looked for the Electric Boat ASA Docs library under two fixed OneDrive folder
names, so machines whose OneDrive named it differently got "Could not locate" errors and
had to set each app's directory by hand. TechDeck now discovers the library wherever
OneDrive put it - tenant-name variants, "Add shortcut to My files" layouts, and relocated
OneDrive folders all resolve automatically. Manually set directories still win - and a
directory set for ONE app now helps every other app (and Report Feedback) find the
library too.

**Report Feedback works on every machine** - The feedback workbook lookup uses the same
folder discovery as the apps, so machines that previously showed "Workbook Not Found"
(even with the SharePoint library synced) now find it - and any manually set app
directory is used as a hint as well.

**Library shows every app again** - On some machines the Library page came up showing
only a single app card until you cycled through kits; all installed apps now lay out
correctly on first open.

**Steel Tube Operation un-frozen** - The /steelbeams game froze permanently the moment
the A-Frame Prototype completed. Fixed, and the game now reports any future fault in
its own log instead of silently freezing.

**New: Generate Debug Report** - Settings > Help & Feedback now has a one-click debug
report. If something misbehaves on your machine, click it and send the file it saves to
your Desktop to the maintainer - it captures TechDeck's version, folder discovery, app
validation results, and logs from your machine (no production documents), which is
usually enough to pinpoint a problem without back-and-forth.

**Customer DXF Quoting launches again** - The v0.8.6 build was missing a component the
DXF viewer needs on a freshly updated machine, so it failed with "missing dependency"
before it could open. The component now ships with the app.

**A failed app launch no longer locks up TechDeck** - When an app couldn't start, the
deck used to stay stuck on a red Cancel button with nothing actually running, and no
other app could be launched until TechDeck was restarted. A failed start now marks the
tile with an error, reports the real reason in the console, and frees the deck
immediately.

**Releases are verified before they ship** - The build now runs an automatic
ship-readiness check on every app (all 15 verified for this release), so an app that
works on the dev machine but not out of the box for everyone else can no longer reach
an installer.

---

## What's New in v0.8.6

**Customer DXF Quoting v1.2** - A new app that takes in DXF files, displays the part with dimensions and layers, 
allows for reassigning/assigning layers to said lines, calculates total linear inches of cut, and exports a new dxf file with the updated changes. 

**Report Feedback fixed for everyone** - The feedback workbook now handles file lookup and modification the same
way all apps find their folders, so it works no matter how OneDrive named the synced SharePoint folder on your machine.

**App directory settings** - Every app that works out of a fixed OneDrive folder
(Batch Auditor, 911 Batch Repeater, 922 Kitting, FormingFinder, Runtime Genie) now shows
that folder in Settings > Apps; blank means auto-detect, or set it explicitly.

**Window & layout fixes** - Maximized window no longer clips at the bottom of the screen;
the Run button stays available when the console is collapsed; the console can be dragged
much taller; the Library packs apps tightly at any window size; missing-app tiles can be
removed cleanly and follow theme changes; the post-update notes window opens at the right
size.

**Console polish** - /help shows a "read more" hint, blackjack takes a bet each hand and
auto-plays if the player hits a 21, and a few more surprises.

---

## What's New in v0.8.5.5

**New nest number format supported** - 911 Setup and Batch Auditor now recognize the new
alphanumeric nest package numbers (e.g. `5CDAVW`) introduced with batch GX030, alongside
the existing numeric and P/S-prefixed formats.

**911 Setup verifies quantities against the nest packets** - Some BATCH LISTs arrive with
the `DYPN QTY` and `Material Amount (Total)` column headers swapped (confirmed on
GX029-GX032). 911 Setup now checks both columns against the per-part quantities on the
nest packet PDF's summary page, fills the nest workbooks from whichever column the packets
confirm, and repairs the swapped headers in the BATCH LIST file. Any part whose quantity
still disagrees with the packet keeps the BATCH LIST value but is flagged: its qty cell is
highlighted yellow in the workbook, and an end-of-run QTY VERIFICATION summary lists every
mismatched or unverifiable part so nothing slips through.

---

## What's New in v0.8.5.4

**Minor bug and visual fixes** - Icons updated. Visual feedback refined. Light theme tweaked to warmer values.  

**Console Update** - /moth & /haiku removed; /friend added

---

## What's New in v0.8.5.3

**Cancel actually stops long scans** - When a plugin was scanning a large batch folder,
clicking **Cancel** could appear to do nothing because the scan ran in one uninterruptible
sweep. The 922 LST Organizer, 922 FormSeeker, and 922 Batch Repeater now check for
cancellation while they scan, so Cancel stops them promptly. Cancel also logs a brief
"Cancelling run..." message so you get immediate feedback.

**Cleaner Home tiles** - Removed the status ring that appeared around a tile's icon while
running; a tile's status now reads from its shadow pulse and the green success flash.

---

## What's New in v0.8.5.2

**Plugins load again** - Fixed a packaging bug in v0.8.5.1 where most plugins failed to
start with a "missing dependency: plugin_sdk" error. The shared plugin toolkit is now
bundled into the build, so all plugins run normally.

**Theme-matched tile icons** - The Home and Library tile icons now recolor to match the
active theme using a curated pixel-art palette (dark, light, blue, cyberpunk, matrix, and
cherry blossom each get their own look).

**Cleaner Home family tags** - The 911/922 family tag on Home tiles is now text-only,
colored with the active theme's accent instead of sitting in a filled chip.

---

## What's New in v0.8.5.1

### 911 Setup

**Pick which nests to run** - After entering the batch number, 911 Setup now shows a
checklist of every nest in the batch. Check the whole batch or just the nests you need;
nests that already have a folder are flagged "already set up." Nothing runs until you
submit.

**Nests listed in Windows order** - The nest checklist (and the order they're processed)
now matches the ascending order Windows Explorer shows your files.

**Correct MIL spec and material** - MIL spec and material type are now read from each
nest's own work-packet move ticket, so every nest gets its own correct values instead
of inheriting another nest's spec. Non-MIL specs (QQ-, ASTM-, AISI-) are captured too.

**Every part row filled** - MIL spec and material now appear on every part's row across
the NEST and SCRIBE VERIFICATION sheets, not just the first row.

**Scribe verification form included** - The scribe-verification document is copied into
every generated nest folder automatically.

---

## What's New in v0.8.5

### New Plugins

**922 FormingFinder** - Discovers formed plate PDFs in a 922 batch via filename, PO NOTES,
and PDF spatial analysis. Copies and merges them, then populates the Bent Plates sheet
in the Pallet & Rod Organizer.

**922 Kitting** - Formats and prints kitting paperwork for an entire 922 batch.
Applies batch color formatting, detects formed plates from the Bent Plates sheet,
and merges all kit pages into a single PDF.

### Surface Redesign

- Live theme switching - themes now apply instantly, no restart required.
- Settings reorganized into Personalization, Apps, and Help & Feedback tabs.
- Report Feedback moved into Settings → Help & Feedback.
- Plugin settings now render in a redesigned dynamic form widget.
- Splash screen now plays in a dedicated subprocess (smooth animation regardless of
  startup load) and matches the active theme. Rounded corners + heavier caption shadow
  for visual polish.

### Other

- `/info` command describes selected tile(s).
- Audio system polish: pre-loaded sounds, click and error chimes, distinct sidebar nav sound.

---

## What's New in v0.8.4.2

### Bug Fixes

**911 Setup - inspection sheet formatting restored** - Inspection sheets generated
by 911 Setup now preserve every detail of the template: conditional formatting
(the grey-to-white field-fill logic), data validation, merged cells, and theme
references. Previously the underlying sheet-copy mechanism silently dropped all
350 conditional formatting rules, leaving every cell white and breaking the
template's interactive field design. The plugin now drives Excel directly for
the sheet-duplication step, preserving everything natively. Sheet naming
(suffix + duplicate disambiguation) and the part-number write into the A16:C17
merged box are unchanged.

**Report Feedback icon - Light and Salmon themes** - The Report Feedback button
now displays the correct icon under the Light and Salmon themes. Previously
those themes fell back to the account icon because the dark-icon folder was
missing a `feedback.svg`.

**TechDeck icon in title bar and taskbar** - The TechDeck icon now appears in
the application's title bar and Windows taskbar, replacing the generic default
icon. The packaged `.exe` file itself now also shows the TechDeck icon in
Explorer and on pinned shortcuts.

---

## Installed Plugins

| Plugin | Description |
|---|---|
| 902 Batch Validator | Checks a 902 batch's part files against the PO before work starts - parts with no DXF, DXFs with no geometry, corrupt IGES files, and parts with no print (read off the scanned prints) - and writes one color-coded PDF report |
| 902 DXF Prep | Batch DXF cleanup and prep for Boost 902 part files - IGES CONVERT folder + QTY sheet, renames/sorts exported DXFs for AutoCAD review, then recombines and reconciles against the PO spreadsheet |
| 911 Setup | Full 911 QTDR batch setup - nest folders, templates, forecast data, PDFs, inspection sheets and Move Ticket Omit stamping - behind a checklist of what to run that remembers your selection between sessions |
| 911 Teams Cards | Posts one Teams modeling card per 911 nest the GDEB Schedule marks NEED TEAMS/SETUP, into the MODELING bucket of the SOPO D911 PIPELINE plan with its difficulty, its saw-cut or tube-laser machine and its scheduled due date, then moves each nest's status along the schedule as its card goes out. Pick which nests you want cards for - all ticked by default - and the rest stay queued for next time. Needs no batch number |
| 911 Batch Repeater | Finds repeat parts for a 911 batch via the 911 Master Parts List (compiled from completed nests) and copies each repeat's CAD files (SolidWorks model, drawing, and PDF) from its completed source nest into a REPEAT folder inside the target nest. If you own the Sentry Drone and have switched it on for this app, the two-phase drone picker locks the batch folder, zooms inside, then lets you lock multiple nests before striking them - those nests run with the default grabs. Otherwise: a folder dialog plus a nest-selection window where any nest expands to toggle exactly what it grabs (models, PDFs, overwrite existing) |
| 911 Remove Ticket | Removes Move Ticket pages from nest package PDFs (keeps MIL-SPEC and HULL pages); stamps the cover with the batch + nest in red and fills in the Material Type from the removed move tickets |
| 911 PO PDF Extractor | Extracts PO data from PDFs into Excel |
| 911 Scripting Prep | Builds the SSPO ERP scripting workbook (PO Data + Part Data) from a finished SSPO Award Review plus the Working Forecast List |
| 911 Sketch Extractor | Extracts part sketch data with 17-column output and weight consolidation |
| 911 Inspection Dimensions | Reads every PART SKETCH drawing in a batch and fills each part's dimensions straight onto its inspection sheet, so the numbers don't have to be typed off the paper. Only the coloured nominal boxes get written - the sheet still works out its own min and max - and a tab you have already filled in is never touched, so it is safe to run again. Logs lengths, radii (R .40), chamfers, snipes, and the weld preps (the KB codes, with the side each one applies to); leaves out anything marked REF and anything that is part of a note on the drawing (both listed separately so you can see them). Also pulls the part number, work order, size and FAB DIM off the title block, and flags any drawing it could not read so nothing goes missing quietly |
| 911 SSPO Award Review | (Formerly 911 Runtime Estimator.) Runs off an award package (folder of order folders); estimates plate cutting time from actual D911 throughput (a pieces-per-hour table by thickness band derived from 18.5 months of closed actuals - includes setup/handling) plus stock/material from each nest's packet PDF - the old exact-linear-inch times (each work order's DXF geometry / a thickness-driven feed rate) still computed as far-right reference columns - and writes one workbook with Plates and Non-Plates sheets (data table + real Excel PivotTable each), a Shape Ft Req sheet totalling each shape nest's stock feet (Summary-of-Batches lengths / 12, rounded up per length) for receiving, and a Working Forecast Input sheet (per-nest Source Material / Pieces / Orders from the nest packet, shape Total Ft Req, blank REM columns) that copy-pastes straight into the Working Forecast List |
| 911 Plate Times | Plate cut times from nest packages alone, for jobs that come with no batch list. Same times and columns as 911 SSPO Award Review |
| 911 SSPO Invoicing Prep | Takes a copy of the whole SSPO pricing master plus a close-out date range (on Firm VPD) and splits the range's rows into one workbook per Batch + Nest (each in its own "BATCH NEST Invoicing Docs" folder), each with the split rows + price total on tab 1 and a generated ASA Invoice Supplement on tab 2 (PO / PO Line auto-filled from the Working Forecast List), plus the two top-level weekly reports: "D911 Workorder Close Outs" (Scheduling Group set to Closed) and the full "D911 Workorder Material Status" listing |
| 911 Baked Beans Wild Ride | Consolidates a folder of filled NC-calc pricing sheets into one review list (DYPN, Batch, Nest, Total Bevels, Total Complex Bevels, Total Cut Lin per part + totals row, sorted by batch/nest/part), saved into that same folder and named from the batch + nest the sheets themselves declare |
| 911 LST Organizer | Pulls the .lst files for the parts on a nest's 1D cutting diagram into the nest's PRODUCTION PAPERWORK\LST folder - cross-batch parts are resolved to their source batch automatically |
| 922 Setup | Full 922 batch prep behind a master toggle window: builds the batch's order folders from the PO REV C workbook (one per ORDER-PPN, with a per-order copy of the PO workbook and each order's work packet PDF filed in from the Work Packets folder), creates the batch's ordered pipeline buckets + one pallet-labelled Teams card per order ("BATCH X: folder") via a Power Automate webhook, then optionally runs the Batch Repeater and Pallet Stamper with the same batch number. A separate off-by-default stage applies each order's pallet label to the cards already on the board - for when the cards were made before the pallets were assigned - without creating any new ones |
| 922 Pallet Stamper | Stamps work-packet PDFs with batch and pallet info |
| 922 Difficulty Stamper | Reads every part drawing in a batch and finds the ones marked DIFFICULT (parts with a compound cut), then stamps DIFFICULT in red on the front page of that order's work packet, so the difficulty is visible on the paperwork the floor works from instead of buried in the part prints. Once the packet is stamped, the blue label is removed from the part drawings it came from - the packet now carries the flag. Run it again after a part is changed and the stamp updates itself - orders that are no longer difficult have the stamp removed. Reports which parts made each order difficult, which orders aren't modeled yet, and any drawing it couldn't read |
| 922 FormingFinder | Discovers formed plate AND formed flat bar PDFs via filename (the " F" suffix), PO NOTES, and PDF spatial analysis; copies, merges, and populates the Bent Plates sheet |
| 922 Kitting | Formats and prints kitting paperwork for an entire 922 batch; checks every kit page for parts missing their source material before anything prints (stop and fix, or proceed anyway), tags formed parts (plates and flat bars) from the Bent Plates sheet, merges all kit pages into a single PDF |
| 922 Batch Repeater | Copies repeat orders from prior 922 batches, distributes CAD prints + binders to matching orders, labels each repeat's Teams card REPEAT and moves it to MODEL CHECK - and keeps the 922 MPL up to date (writes the new batch's PO column and updates the MASTER PARTS catalog: how many times each part has been made, in which batches, and its alternate part names) |
| 922 LST Organizer | Gathers a batch's tube .lst files into per-material folders and writes one color-coded PDF that reconciles the PO's tube count against what was actually pulled; files it can't confidently place go to a Needs Review folder |
| 922 Runtime Genie | Scans CNC machine time PDFs, matches LST reference, outputs estimate with 40% buffer |
| QA Gemba Analyzer | GUI plugin (QA family) - logs QA rework events to one shared workbook and charts YTD / last-week performance (pie/column/stacked, best-fit line, %-threshold) with a one-click printable Gemba Pack PDF |
| Batch Auditor | Read-only readiness check for a 911/922 batch: verifies orders/prints, LST files, run time, forming, pallets, and kitting, then renders a dashboard (KPI cards + charts) and a text summary - nothing is modified |
| Customer DXF Analysis | Interactive DXF viewer for quoting - layer-colored flat pattern, per-line measurements, layer reassignment for selected lines, and total linear inches of cut - plus automated customer-guideline offsets: enter the plate thickness (one "apply to all" box covers a whole batch) and every hole/cutout is increased per the customer's thickness band table (features already twice the plate thickness are left alone; below-minimum features get flagged) - holes and slots drawn as polylines included - review the result, then Save over the original or Export a copy. Batch mode queues a whole folder and steps through it one file at a time; manual amounts stay available via Adjust Dimensions, whose plate-thickness box fills in the guideline amount for you |
| Sheet Metal Calculators | GUI plugin - a library of shop calculators behind a picker, each defined by a simple field-list + formula so new ones drop in easily. Calculators: Flat Length (bend-allowance flat length from K-factor, thickness, inside radius/ID/OD, and bend angle), Bend Deduction (OSSB / bend allowance / bend deduction), and Material Weight (by sheet size or area) |
| MieTrak Tools | GUI plugin - a picker window of small MieTrak helpers. First tool: Hardware Code Generator, which builds the MieTrak hardware part number (HW + material + type + thread/length or screw size) from dropdowns and copies it to the clipboard. Ported from a colleague's standalone hardware-code exe so the numbers keep matching |
| QR Code Generator | GUI plugin - dual-tab QR library and generator |

---

## Development & Testing

TechDeck is a Python 3.13 / PySide6 app, frozen to a standalone exe with PyInstaller +
Inno Setup for a locked-down corporate environment (users cannot install Python).

```powershell
# install dev dependencies (runtime pins + test toolchain)
python -m pip install -r requirements-dev.txt

# run the app in dev mode (no build required)
python -m techdeck

# run the test suite
python -m pytest

# with coverage
python -m pytest --cov=techdeck --cov=tools --cov-report=term
```

The suite (`tests/`) runs Qt headless (`QT_QPA_PLATFORM=offscreen`, set in
`conftest.py`) and covers the plugin executor, the plugin SDK, settings persistence,
the auto-updater (including SHA-256 installer verification), and widget behavior for
the main UI surfaces.

**Quality gates.** Every push runs the suite on a Windows runner via GitHub Actions
([tests.yml](.github/workflows/tests.yml)), along with `tools/check_ship_readiness.py`
- a custom static gate that walks every plugin's import graph and verifies each import
exists in the frozen bundle's `hiddenimports`, validates plugin manifests, and loads
every plugin through the real `PluginLoader`. The same two gates run locally in
`build.ps1`, so a build that would fail in the field never produces an installer.

Releases are built locally (`.\build.ps1`), published as GitHub Releases, and
distributed by an in-app auto-updater driven by a version manifest on GitHub Pages.
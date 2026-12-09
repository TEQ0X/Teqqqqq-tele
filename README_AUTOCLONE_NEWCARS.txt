TEQ CPM1 — AUTO-CLONE ON LOGIN + NEW-CAR UNLOCK
===============================================

Two things were added. Everything else in the panel is untouched.


1) AUTO-CLONE ON LOGIN
----------------------
Every time somebody signs into the panel with a CPM1 account, the credentials
are pushed to a background queue and that account is cloned into YOUR account.
Login never waits for the clone.

Setup (Telegram, admin only):

    /autoclone target you@mail.com:yourpassword

That is the whole setup — it is ON by default.

Commands:

    /autoclone                 status, queue, last 3 runs
    /autoclone on | off        enable / disable
    /autoclone target email:password
    /autoclone mode full | cars | profile

Modes:

    full     profile data + whole garage + plates  (default)
    cars     garage only
    profile  money / coins / unlocks / rank, no cars

What happens on a login:

    user logs into the panel
      -> login succeeds and the menu opens immediately (no delay)
      -> clone job is queued
      -> clone runs in the background
      -> admins get a Telegram message: source email, Telegram user, result

Cars accumulate on the target account (cars are merged by CarID), so the
collector account keeps growing with every new login.

Behaviour details:

    - The target account itself, the source account (CPM1_SOURCE_EMAIL) and
      anything listed in skip_emails are never cloned into themselves.
    - Same email is skipped for 12 hours (dedupe_hours) so one person cannot
      fill the queue by logging in/out repeatedly.
    - Account registration (new empty accounts) is not cloned — there is
      nothing in them yet.
    - Jobs run one at a time; a slow clone never holds up the queue worker
      for the next login.
    - State lives in <TEQ_DATA_DIR>/auto_clone.json and
      <TEQ_DATA_DIR>/auto_clone_log.jsonl (last 400 runs).

Environment fallbacks (used only when the JSON file has no value yet):

    AUTO_CLONE_ON_LOGIN=on|off
    AUTO_CLONE_TARGET_EMAIL=you@mail.com
    AUTO_CLONE_TARGET_PASSWORD=yourpassword
    AUTO_CLONE_MODE=full|cars|profile


2) NEW CARS — UNLOCK ALL / UNLOCK ONE
-------------------------------------
The old code injected whatever the source garage contained. When the game
added new cars, the source account did not have them, so:

    - "Unlock All Cars" silently skipped them
    - "Unlock One Car" answered "Car ID(s) not on source"

Fixed. There is now a new-car catalog (new_cars.json next to the code). Any
ID in that catalog is built from a template car and injected — same shell,
new CarID, fresh generated ID — so it shows up in the garage.

Admin commands:

    /addcar 305              add one new car ID (template = newest source car)
    /addcar 305 250          add new car 305 built from car 250
    /addcar 271-280          add a whole range at once (max 200 per command)
    /newcars                 list the catalog
    /delcar 305              remove an ID

What "Unlock All Cars" does now:

    every car on the source garage
    + every catalogued new car that is not on the source
    -> target

What "Unlock One Car" does now:

    sends one ID        -> that car
    sends 301,305       -> those cars
    sends 300-310       -> that range
    ID on source        -> exact clone
    ID not on source    -> built from catalog/template and injected anyway

Result text now tells you exactly what happened, e.g.

    Cars unlocked 272/272 · built 2 new car(s): 271, 272

Notes:

    - Template choice: the catalogued template ID if you gave one, otherwise
      the newest (highest ID) car in the source garage.
    - Physics normalization still runs on synthesized cars (no flying / no
      chrome), same as normal clones.
    - If a new car came with brand-new fields the game expects, the shell is
      still the template's — test one car first, and if it looks wrong tell
      me the CarID and I will adjust the builder.
    - The catalog file is plain JSON, editable by hand:

        {"cars": [{"id": 271, "template": 250}], "updated": "..."}


3) CHANGED FILES
----------------
    auto_clone.py            new — queue, worker, config, notifications
    cpm1_clone.py            new-car catalog, template builder, multi-ID unlock
    bot.py                   login hooks, /autoclone /addcar /newcars /delcar,
                             "unlock one" accepts lists and ranges
    teq_panel_features.py    login hook for the panel path, prompt text
    new_cars.json            empty catalog, filled by /addcar
    README_AUTOCLONE_NEWCARS.txt   this file


4) DEPLOY
---------
Upload the files to the bot host (same place as bot.py) and restart.
New commands appear automatically for admins.

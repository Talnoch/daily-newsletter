# The Daily Quest (working title)

A daily World of Warcraft news email for Aussie players, written automatically from the
overnight news and sent through Kit. Built for Talnoch Warcraft.

**What happens each day**

1. **5:00am AEST**, GitHub runs the job in the cloud. Your PC can be off.
2. It reads the Wowhead news feeds (Retail, Classic, WoW Forever) plus any optional sources
   in `config.toml`, and keeps only new items since the last run.
3. Claude writes the issue from those items, using your Claude subscription. No API credits.
4. The issue lands in Kit as a **draft** and GitHub sends you a notification. You check it
   and press send. (Later you can switch to `auto` and it schedules itself for 6:30am.)
5. Every two hours, a second job updates `feed.xml`, which puts each published issue on
   talnoch.com.au through GoDaddy's blog feed section.

**Running cost:** $0 (GitHub free, Kit free up to 10,000 subscribers, Claude uses your plan).

---

## One-time setup (about 30 minutes)

You'll do these steps yourself, because they involve your accounts and keys.

### 1. Kit

1. Sign up for the free plan at kit.com.
2. Set your newsletter name and turn on the newsletter site under **Grow**.
3. Get an API key: **Settings**, then **Developer**, then create a new v4 API key. Copy it
   somewhere safe for step 4.

### 2. GitHub

0. **Move the two workflow files into place first.** In this folder, create a folder named
   `.github`, and inside it a folder named `workflows`. Move `daily.yml` and `feed.yml` from
   `move-to-.github\workflows` into `.github\workflows`, then delete the empty
   `move-to-.github` folder. (They had to be delivered this way because the remote tools
   can't write into `.github`.)
1. Create a free account at github.com if you don't have one.
2. Install **GitHub Desktop** (desktop.github.com) and sign in.
3. **File > Add local repository**, choose this folder (`Documents\daily-newsletter`). If it
   asks, click **create a repository** here, then make the first commit.
4. Click **Publish repository**. **Untick "Keep this code private"**: the website feed uses
   GitHub Pages, which is only free for public repos. There are no passwords or keys in
   this code; those live in GitHub Secrets.

### 3. Claude token (lets GitHub use your Claude subscription)

Open **PowerShell** and run:

```powershell
npm install -g @anthropic-ai/claude-code
claude setup-token
```

(If `npm` isn't found, install Node.js LTS from nodejs.org first.) Sign in when the browser
opens, then copy the long token it prints.

### 4. Put the keys into GitHub

In your repo on github.com: **Settings > Secrets and variables > Actions**.

**Secrets** tab, **New repository secret**, add two:

| Name | Value |
|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | the token from step 3 |
| `KIT_API_KEY` | the Kit key from step 1 |

**Variables** tab, **New repository variable**:

| Name | Value |
|---|---|
| `DRY_RUN` | `true` |

### 5. First test

**Actions** tab > **Daily issue** > **Run workflow** (leave "Dry run" ticked) > **Run**.

When it finishes, click the run and read the **Summary**: it shows which sources worked and
the full preview of the issue. Nothing is sent in a dry run.

---

## Going live

1. **First week:** leave `DRY_RUN` as `true`. The 5am run makes a preview every day. Read a
   few and tell Claude what to change in the writing brief (`newsletter/prompt.py`).
2. **Drafts:** set the `DRY_RUN` variable to `false`. Each morning a draft lands in Kit and
   you get a GitHub notification (turn on notifications in the GitHub mobile app). Open the
   draft in Kit, read the editor's notes in the notification, then **Send email & publish
   post** (tick "publish to web" so it reaches the website).
3. **Auto:** when you trust it, change `mode = "auto"` in `config.toml`. Issues then schedule
   themselves for 6:30am and you only need to step in if something looks wrong. If the
   link check ever fails, that day is automatically held back as a draft instead.

## Website (talnoch.com.au)

1. In the repo: **Settings > Pages > Build and deployment**: Source **Deploy from a branch**,
   branch **main**, folder **/docs**. Your feed will be at
   `https://<your-github-username>.github.io/daily-newsletter/feed.xml`.
2. In GoDaddy Website Builder: add a **Blog** section, choose **External blog feed**, and
   paste that feed URL. Publish the site.
3. Optional: give the Kit newsletter site your own address (e.g. `daily.talnoch.com.au`) in
   Kit under **Settings > Domains**, and add the DNS record it shows you in GoDaddy
   (**Domain > DNS > Add record**). Then set a repository variable
   `NEWSLETTER_SITE_URL` to that address.

## Version tags (readers only see the games they play)

Each game section in the email is shown only to readers with that version's Kit tag.
Readers with none of the version tags see everything, so nobody gets an empty email.
The Big One and the Lore Note go to everyone. The web version shows everything.

1. In Kit, create three tags spelled exactly: `Retail`, `Classic`, `WoW Forever`
   (or change the names in `config.toml` > `[audience]` to match yours).
2. Add your own email as a subscriber, tag it `Classic` only, and send yourself a test of a
   draft. You should see The Big One and the Classic section, and nothing else.
3. To let readers choose, go to **Subscribers > Subscriber Preferences** in Kit and add three
   Topics of Interest: "Retail news" (tag `Retail`), "Classic news" (tag `Classic`) and
   "WoW Forever news" (tag `WoW Forever`). Readers tick them from the **Update preferences**
   link in every email footer, and the email tells them so.
4. To switch filtering off, set `filter_by_tags = false`.

## Changing things

| To change | Edit |
|---|---|
| Name, sign-off, latest video link | `config.toml` > `[newsletter]` |
| Draft vs auto, send time | `config.toml` > `[schedule]` |
| PTR section on or off | `config.toml` > `include_ptr` |
| Version tags, preferences link | `config.toml` > `[audience]` |
| News sources | `config.toml` > `[[sources]]` |
| Writing style and rules | `newsletter/prompt.py` |
| Run time (5am) | `.github/workflows/daily.yml` > `cron` (it's in UTC: 19:00 UTC = 5:00am AEST) |

Commit and push the change in GitHub Desktop; the next run uses it.

## If something goes wrong

- **A run fails:** GitHub opens an issue called "Newsletter run failed" with a link to the
  log. One broken news source never stops the issue; it's just listed in the report.
- **Claude sign-in error:** run `claude setup-token` again and replace the
  `CLAUDE_CODE_OAUTH_TOKEN` secret. (Backup: add an `ANTHROPIC_API_KEY` secret instead and it
  will use pay-as-you-go API credits.)
- **Kit error 401:** the Kit API key is wrong or was deleted. Make a new one and update the
  `KIT_API_KEY` secret.
- **GitHub emails that scheduled workflows were disabled:** this can happen to public repos
  with no activity for 60 days. Open **Actions** and click **Enable workflow**.

## Testing on the ROG (optional)

```powershell
cd $HOME\Documents\daily-newsletter
py -m pip install -r requirements.txt
py -m pytest -q
py -m newsletter run --dry-run --fake-writer   # reads the real feeds, no Claude call
py -m newsletter run --dry-run                 # needs `claude` installed and signed in
```

Results go in the `output` folder.

## Rules the writer follows

The writer reads the full articles as source material, then writes everything in its own
words and links every story. A copy check flags any run of 8+ words that matches a source,
and a link check flags any link that wasn't in the day's news; either one holds an auto
issue back as a draft. Only facts from the day's items are used. Label PTR and datamined content every time. Australian
English, no em dashes. Full details in `newsletter/prompt.py`.

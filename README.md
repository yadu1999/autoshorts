# AutoShorts

Roz apne aap: Hindi script → voice → AI images → captions wala 9:16 video → YouTube Shorts + Instagram Reels.

## Setup (computer par, ek baar)

### 1. YouTube, Instagram aur Buffer
1. YouTube channel banayein. Instagram ko Professional (Creator ya Business) account mein badlein.
2. buffer.com par free account banayein aur dono channels connect karein.
3. Buffer mein har channel ka posting time set karein, jaise roz shaam 7 baje. Video isi time par post hoga.

### 2. Chaar keys lein
Inhe kisi ko na bhejein, aur config.yaml ya kisi aur file mein na likhein.

| Secret ka naam | Kahan milega |
|---|---|
| `GEMINI_API_KEY` | aistudio.google.com → Get API key |
| `CLOUDFLARE_ACCOUNT_ID` | dash.cloudflare.com → Workers AI → Use REST API |
| `CLOUDFLARE_API_TOKEN` | Usi page par → Create a Workers AI API Token |
| `BUFFER_API_KEY` | publish.buffer.com/settings/api (posts aur assets ki read/write permission dein) |

### 3. GitHub par daalein
1. github.com par naya **Public** repository banayein. Iske bina "Approve" button free mein nahi milta.
2. ZIP kholein. **Add file → Upload files** mein folder ke andar ki saari cheezein drag karein, phir Commit karein.
3. Dekhein ki `.github/workflows/autoshorts.yml` upload hua ya nahi. Nahi hua to **Add file → Create new file** mein yahi naam likhkar uska content paste karein.
4. **Settings → Secrets and variables → Actions → New repository secret** se chaaron keys jodein.

### 4. Apna channel set karein
`config.yaml` mein naam, niche, character aur style badlein.

### 5. Test
**Actions → AutoShorts → Run workflow**, is order mein:
1. `check-keys`: teeno services ke aage OK aana chahiye.
2. `make-only`: video banega, post nahi hoga. Run ke page par video ka link milega.
3. `make-and-post`: video Buffer ki queue mein jayega.

Iske baad system roz 2:47 PM (India) par khud chalega.

## Approve button (salah: pehle 2 hafte zaroor rakhein)
**Settings → Environments → New environment** → naam `approval` → **Required reviewers** mein khud ko jodein → Save.
Ab har video aapke Approve karne ke baad hi post hoga. Reviewer hata denge to system poora automatic ho jayega.

## Aur baatein
- Time badalna: `.github/workflows/autoshorts.yml` mein `cron` (UTC mein; India time se 5:30 ghante peeche).
- Band karna: Actions → AutoShorts → `...` → Disable workflow.
- Background music: `assets/music.mp3` rakh dein. Sirf wahi music jiska commercial use allowed ho.
- Repo public hai, isliye code aur videos koi bhi dekh sakta hai. Secrets chhupe rehte hain.
- Ek platform par post fail ho to us run mein **Re-run failed jobs** dabayein. Jo post ho chuka hai wo dobara nahi jayega.
- Apne computer par bina keys ke test: `python main.py make --demo` (ffmpeg chahiye).

Caption font: Mukta (SIL Open Font License, `fonts/OFL.txt`).

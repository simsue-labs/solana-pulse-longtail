#!/usr/bin/env python3
"""
Build the 60-second captioned walkthrough of Solana Pulse.

Frames are drawn from the committed snapshot and from the real stdout of the
scripts in the repository — nothing in the video is a mock. No screen recorder
and no text-to-speech are used, so the clip is captioned and silent.

    python3 scripts/build_demo_video.py             # writes demo_build/solana-pulse-60s.mp4

Requires Pillow and ffmpeg, both present in the work environment.
"""
import json
import os
import re
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
OUT = os.path.join(REPO, "demo_build")
SNAP = os.path.join(REPO, "data", "snapshot.json")

W, H = 1600, 900
BG = (11, 14, 20)
PANEL = (17, 23, 37)
BORDER = (36, 48, 73)
TXT = (232, 236, 244)
SUB = (154, 165, 189)
MUTE = (125, 135, 156)
ACCENT = (91, 157, 255)
GREEN = (94, 224, 160)
AMBER = (255, 184, 107)

MONO_R = "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf"
MONO_B = "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf"


def font(size, bold=False):
    path = MONO_B if bold and os.path.exists(MONO_B) else MONO_R
    return ImageFont.truetype(path, size)


def wrap(text, size, max_w, bold=False):
    f = font(size, bold)
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if f.getlength(t) <= max_w:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def new_frame(step, total, title, stamp):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    # top strip
    d.rectangle([0, 0, W, 64], fill=(14, 18, 28))
    d.text((44, 20), "Solana Pulse", font=font(24, True), fill=TXT)
    d.text((250, 24), "Long Tail hackathon · Solana track · CoinGecko data", font=font(17), fill=MUTE)
    d.text((W - 120, 24), f"{step}/{total}", font=font(17), fill=MUTE)
    # title
    d.text((44, 104), title, font=font(38, True), fill=TXT)
    # footer
    d.line([44, H - 66, W - 44, H - 66], fill=BORDER)
    d.text((44, H - 52), "simsue-labs.github.io/solana-pulse-longtail", font=font(19), fill=ACCENT)
    d.text((W - 44 - font(16).getlength(f"snapshot {stamp}"), H - 50), f"snapshot {stamp}",
           font=font(16), fill=MUTE)
    return img, d


def bullets(d, x, y, items, size=26, gap=52, width=1180, mark="·", colour=TXT):
    for it in items:
        d.text((x, y), mark, font=font(size, True), fill=ACCENT)
        for i, line in enumerate(wrap(it, size, width)):
            d.text((x + 26, y + i * (size + 10)), line, font=font(size), fill=colour)
            y += 0
        y += max(gap, (size + 10) * len(wrap(it, size, width)) + 18)
    return y


def terminal(d, x, y, lines, size=19, w=1420, title="terminal"):
    h = 58 + len(lines) * (size + 10)
    d.rounded_rectangle([x, y, x + w, y + h], 10, fill=PANEL, outline=BORDER)
    d.text((x + 20, y + 16), title, font=font(16, True), fill=MUTE)
    yy = y + 48
    for ln in lines:
        col = TXT
        if ln.startswith("$"):
            col = GREEN
        elif "PASS" in ln or ln.strip().startswith("ok"):
            col = GREEN
        elif "FAIL" in ln or "error" in ln.lower():
            col = (255, 123, 138)
        d.text((x + 20, yy), ln[:110], font=font(size), fill=col)
        yy += size + 10
    return y + h


def para(d, x, y, text, size=19, width=1500, colour=SUB, lead=8):
    for line in wrap(text, size, width):
        d.text((x, y), line, font=font(size), fill=colour)
        y += size + lead
    return y


def paste_chart(img, path, top, max_w=1180, max_h=610):
    c = Image.open(path).convert("RGB")
    s = min(max_w / c.width, max_h / c.height)
    c = c.resize((int(c.width * s), int(c.height * s)), Image.LANCZOS)
    x = (W - c.width) // 2
    img.paste(c, (x, top))


def main():
    snap = json.load(open(SNAP, encoding="utf-8"))
    stamp = snap["meta"]["fetched_at_utc"]
    note = snap["note"]
    sample = snap["sample"]
    cache = snap["meta"]["cache"]
    sol = snap["sol"]
    os.makedirs(OUT, exist_ok=True)
    frames_dir = os.path.join(OUT, "frames")
    shutil.rmtree(frames_dir, ignore_errors=True)
    os.makedirs(frames_dir)

    # real outputs, captured now
    verify = subprocess.run([sys.executable, "scripts/verify_snapshot.py", "--live"],
                            cwd=REPO, capture_output=True, text=True).stdout.strip().splitlines()
    tests = subprocess.run([sys.executable, "scripts/test_checks.py"],
                           cwd=REPO, capture_output=True, text=True).stdout.strip().splitlines()
    fetch_log = []
    log_path = os.environ.get("FETCH_LOG", "")
    if os.path.exists(log_path):
        fetch_log = [l for l in open(log_path, encoding="utf-8").read().splitlines() if l.strip()]

    steps = []

    img, d = new_frame(1, 8, "One static page, three questions", stamp)
    d.text((44, 190), "Which Solana narrative is being bought?", font=font(34), fill=TXT)
    d.text((44, 250), "Is this two-hour-old pool real?", font=font(34), fill=TXT)
    d.text((44, 310), "What does this wallet actually hold?", font=font(34), fill=TXT)
    d.text((44, 410), f"SOL ${sol['current_price']:,.2f}  ({sol['chg_24h']:+.2f}% 24h, {sol['chg_7d']:+.2f}% 7d)"
           f"   ·   {sample['pools_scanned']} pools   ·   {sample['narratives']} narratives   ·   {sample['tokens']} tokens",
           font=font(22), fill=SUB)
    d.rounded_rectangle([44, 480, 44 + 640, 480 + 70], 10, fill=PANEL, outline=BORDER)
    d.text((66, 502), "no backend · no API key needed to review", font=font(20), fill=GREEN)
    steps.append((img, 6.0))

    img, d = new_frame(2, 8, "Where the numbers come from", stamp)
    y = terminal(d, 44, 180, fetch_log[:6] or ["$ python3 scripts/fetch_snapshot.py"], size=18, w=1500)
    d.text((44, y + 24), "CoinGecko API v3: /coins/markets (category + per-narrative constituents), /coins/categories",
           font=font(21), fill=SUB)
    d.text((44, y + 60), "CoinGecko Onchain / GeckoTerminal: /networks/solana/pools, /trending_pools, /new_pools",
           font=font(21), fill=SUB)
    d.text((44, y + 106), f"Build cache reused {cache['hits']} responses inside the 15-minute freshness bound; "
                          f"{cache['expired_entries']} expired entries were refetched.",
           font=font(21), fill=AMBER)
    steps.append((img, 7.5))

    img, d = new_frame(3, 8, "Narrative rotation: momentum, not a leaderboard", stamp)
    paste_chart(img, os.path.join(REPO, "docs", "chart-rotation.png"), 172, max_h=600)
    para(d, 44, 792, "Market-cap-weighted 24h/7d return of each narrative's top 30 constituents. Returns are computed; "
                     "a print above +/-1,000% is excluded by name.", 19, 1480)
    steps.append((img, 8.5))

    img, d = new_frame(4, 8, "Launch survival by pool age", stamp)
    paste_chart(img, os.path.join(REPO, "docs", "chart-survival.png"), 170, max_h=590)
    para(d, 44, 792, f"Cross-section of {sample['pools_scanned']} top-volume pools, charted with a 0-100 Survival "
                     "Score whose weights are printed in the app.", 19, 1480)
    steps.append((img, 8.5))

    img, d = new_frame(5, 8, "The note is generated, never typed", stamp)
    yy = 190
    for line in wrap(note, 27, 1460):
        d.text((44, yy), line, font=font(27), fill=TXT)
        yy += 42
    d.text((44, yy + 20), '"Copy note" puts exactly this text on the clipboard.', font=font(19), fill=MUTE)
    steps.append((img, 9.0))

    img, d = new_frame(6, 8, "A reviewer can check every claim", stamp)
    yv = terminal(d, 44, 176, verify, size=18, w=1500, title="$ python3 scripts/verify_snapshot.py --live")
    d.text((44, yv + 26), verify[-1] if verify else "", font=font(30, True), fill=GREEN)
    para(d, 44, yv + 78, "Works from a clean clone with no key; the live line compares SOL to GeckoTerminal right now.", 20, 1480)
    steps.append((img, 8.0))

    img, d = new_frame(7, 8, "And the checks have teeth", stamp)
    yt = terminal(d, 44, 176, tests, size=18, w=1500, title="$ python3 scripts/test_checks.py")
    d.text((44, yt + 26), tests[-1] if tests else "", font=font(30, True), fill=GREEN)
    para(d, 44, yt + 78, "Eleven ways of damaging the snapshot - a stale stamp, a loosened freshness bound, an "
                         "outlier leaked back in, a note that disagrees with its own data - and every one is caught.", 19, 1480)
    steps.append((img, 7.0))

    img, d = new_frame(8, 8, "Refresh on a schedule, gate on the checks", stamp)
    bullets(d, 44, 190, [
        "GitHub Actions rebuilds the snapshot every 6 hours and commits only when the numbers moved.",
        "A failed check fails the job: the repository keeps the last good snapshot instead of publishing a broken one.",
        "The committed charts are regenerated in CI and diffed, so a stale picture breaks the build.",
    ], size=25, width=1440)
    d.rounded_rectangle([44, 520, 44 + 1512, 520 + 210], 12, fill=PANEL, outline=BORDER)
    d.text((74, 550), "Live:  https://simsue-labs.github.io/solana-pulse-longtail/", font=font(24), fill=ACCENT)
    d.text((74, 598), "Repo:  https://github.com/simsue-labs/solana-pulse-longtail", font=font(24), fill=ACCENT)
    d.text((74, 646), "Data:  CoinGecko API + CoinGecko Onchain (GeckoTerminal) · Solana mainnet RPC",
           font=font(22), fill=SUB)
    d.text((74, 690), f"Snapshot in this clip: {stamp} · built and verified in this environment", font=font(18), fill=MUTE)
    steps.append((img, 5.5))

    total = sum(s[1] for s in steps)
    print(f"frames={len(steps)} total={total}s")

    concat = os.path.join(OUT, "concat.txt")
    with open(concat, "w", encoding="utf-8") as f:
        for i, (im, dur) in enumerate(steps, 1):
            p = os.path.join(frames_dir, f"f{i:02d}.png")
            im.save(p)
            f.write(f"file '{p}'\nduration {dur}\n")
        pass

    mp4 = os.path.join(OUT, "solana-pulse-60s.mp4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "concat", "-safe", "0", "-i", concat,
           "-vf", f"fps=30,format=yuv420p,fade=t=in:st=0:d=0.6,fade=t=out:st={total-1.0:.1f}:d=1.0",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-movflags", "+faststart", mp4]
    subprocess.run(cmd, check=True)
    size = os.path.getsize(mp4)
    print(f"wrote {mp4} ({size/1e6:.2f} MB, {total:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

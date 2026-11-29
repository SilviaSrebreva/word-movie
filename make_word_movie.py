"""
random is seeded with SEED

WORDS (check_words, order_words)
  - Each section has its own word list. Before anything is drawn, every word is
    checked against the section's rule (for example, the "A" section only allows
    words with exactly one A and no I), so a typo can't sneak in.
  - The first word of a section is picked at random. For each frame after that,
    the next word is chosen like this:
      1. leave out any word shown in the last NO_REPEAT_WITHIN frames;
      2. from what's left, keep the words that share the FEWEST letters with the
         previous word (not counting the locked letter);
      3. pick one of those at random.
    Neighbouring words therefore look as different as possible, so the eye
    notices the one letter that stays put.

PLACEMENT (draw_frame)
  - The font is monospaced, so every letter is exactly the same width.
  - The locked letter is always drawn centred on the screen, and the rest of
    the word is shifted around it: the word starts
    (position of the locked letter in the word) x (letter width) to the left.
    So in LAND and STAR the A sits in exactly the same spot.
  - In the "AI" section the A is the one that's centred, with the I right
    next to it.
  - Vertically, the text sits so that capital letters look centred.

COLOURS (build_plan)
  - Background: a random colour from PALETTE, never the same as the previous
    frame's, so every cut is visible.
  - Text: a random colour from PAIRS for that background (only combinations
    that stay readable).
  - Highlight (only in HIGHLIGHT_SECTIONS, i.e. the "AI" section): the locked
    letters get the first colour in HIGHLIGHT_PREF that is readable on the
    background and different from the text colour.
  - Colour-only frames: each frame has a COLOR_ONLY_CHANCE (10%) chance of
    showing no word at all, just the background. This never happens on the
    first frame of a section, or twice in a row.
"""
import argparse
import csv
import random
from datetime import datetime
from multiprocessing import Pool
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent

# ============================== SETTINGS ==============================
FPS = 24
W, H = 1920, 1080
FONT_PATH = HERE / "fonts" / "DejaVuSansMono-Bold.ttf"   # must be MONOSPACED
FONT_SIZE = 190
SEED = 29                  # change for a different (but repeatable) shuffle
COLOR_ONLY_CHANCE = 0.10   # share of frames that are pure color, no word
NO_REPEAT_WITHIN = 12      # a word can't come back within this many frames
OUT_DIR = HERE / "frames"   # each run gets its own subfolder, e.g. frames/2026-11-29_153012/
PREVIEW = HERE / "preview.png"

# (name, seconds, locked letter(s), word list)
# Rules checked automatically:
#   "A"  words: exactly one A, no I
#   "I"  words: exactly one I, no A
#   "AI" words: exactly one A and one I, with I right after A
SECTIONS = [
    ("A", 45, "A", """
        LAND SAND HAND BAND STAR CAR DARK MARK PARK LAKE WAVE NAME GAME FRAME
        FLAME PLANE OCEAN LATE GATE SALT WATCH CATCH LAMP CAMP STAMP BLACK TRACK
        SPACE PLACE GRACE FACE TEAR YEAR HEART EARTH DREAM STREAM BEACH REACH
        TEACH BREAD SHADOW FLASH CRASH GLASS GRASS DANCE LAUGH CALM PALM SWAN
    """.split()),
    ("I", 45, "I", """
        LIGHT NIGHT SIGHT MIND WIND KIND FILM SILK MILK LIP SHIP TRIP DRIP SKIN
        TWIN SPIN COIN POINT VOICE NOISE RISE WISE LINE FINE SMILE WHITE BITE
        KITE FIRE WIRE TIME CRIME PRISM LIMB BIRD THIRD SHIRT GIRL FIST MIST
        LIST TWIST QUIET STILL CHILL HILL FISH WISH PINK BLINK THINK DRINK
        SILVER RIVER WINTER MIRROR
    """.split()),
    ("AI", 30, "AI", """
        RAIN PAIN MAIN GAIN TRAIN PAINT SAINT FAITH WAIT BAIT CHAIR PAIR HAIR
        AIR DAILY MAIL TAIL SAIL NAIL RAIL FAIL TRAIL PLAIN CHAIN BRAIN DRAIN
        STAIN STAIR WAIST RAISE PRAISE BRAID MAID PAID LAID RAID SAID CLAIM AIM
        FAINT QUAINT DAISY DAIRY FAIRY HAIL WAIL VAIN STRAIN SPRAIN GRAIN
    """.split()),
]

PALETTE = {  # RGB
    "black": (12, 12, 12), "white": (242, 240, 232), "blue": (28, 52, 190),
    "orange": (240, 120, 20), "purple": (112, 36, 150), "red": (205, 30, 35),
    "yellow": (250, 215, 30),
}
# background -> text colors that stay readable on it
PAIRS = {
    "black": ["white", "yellow", "orange"],
    "white": ["black", "red", "blue", "purple"],
    "blue": ["white", "yellow", "orange"],
    "orange": ["black", "blue", "purple"],
    "purple": ["white", "yellow", "orange"],
    "red": ["white", "yellow", "black"],
    "yellow": ["black", "red", "blue", "purple"],
}
HIGHLIGHT_SECTIONS = {"AI"}  # sections where the locked letters get a highlight color
HIGHLIGHT_PREF = ["red", "yellow", "orange", "blue", "white", "black", "purple"]
# ======================================================================


def check_words():
    for section_name, _, locked_letters, words in SECTIONS:
        for word in words:
            if locked_letters == "A":
                follows_rule = word.count("A") == 1 and "I" not in word
            elif locked_letters == "I":
                follows_rule = word.count("I") == 1 and "A" not in word
            else:
                follows_rule = (word.count("A") == 1 and word.count("I") == 1
                                and word.index("I") == word.index("A") + 1)
            if not follows_rule:
                raise SystemExit(f"Word '{word}' breaks the rule for section {section_name}")
        if len(words) <= NO_REPEAT_WITHIN:
            raise SystemExit(f"Section {section_name} needs more than {NO_REPEAT_WITHIN} words")


def order_words(words, locked_letters, count, randomizer):
    """count words in a row; neighbours share as few letters as possible besides the locked ones."""
    word_sequence = [randomizer.choice(words)]
    for _ in range(count - 1):
        previous_letters = set(word_sequence[-1]) - set(locked_letters)
        recent_words = set(word_sequence[-NO_REPEAT_WITHIN:])
        candidates = [word for word in words if word not in recent_words]
        shared_letter_count = {
            word: len(previous_letters & (set(word) - set(locked_letters)))
            for word in candidates
        }
        fewest_shared = min(shared_letter_count.values())
        best_candidates = [word for word in candidates
                           if shared_letter_count[word] == fewest_shared]
        word_sequence.append(randomizer.choice(best_candidates))
    return word_sequence


def build_plan():
    randomizer = random.Random(SEED)
    plan = []
    for section_name, seconds, locked_letters, words in SECTIONS:
        frame_count = seconds * FPS
        word_sequence = order_words(words, locked_letters, frame_count, randomizer)
        last_background, previous_was_color_only = None, False
        for frame_number in range(frame_count):
            background = randomizer.choice([color for color in PALETTE if color != last_background])
            last_background = background
            is_color_only = ((not previous_was_color_only) and frame_number > 0
                             and randomizer.random() < COLOR_ONLY_CHANCE)
            previous_was_color_only = is_color_only
            text_color = randomizer.choice(PAIRS[background])
            highlight_color = None
            if section_name in HIGHLIGHT_SECTIONS:
                highlight_color = next((color for color in HIGHLIGHT_PREF
                                        if color in PAIRS[background] and color != text_color),
                                       text_color)
            plan.append({"section": section_name, "locked_letters": locked_letters,
                         "word": "" if is_color_only else word_sequence[frame_number],
                         "background": background, "text_color": text_color,
                         "highlight_color": highlight_color})
    return plan


_font = None


def draw_frame(frame):
    global _font
    if _font is None:
        _font = ImageFont.truetype(str(FONT_PATH), FONT_SIZE)
    letter_width = _font.getlength("M")              # every letter is this wide (monospaced)
    locked_letter_left = W / 2 - letter_width / 2    # left edge of the locked letter
    baseline = H / 2 + FONT_SIZE * 0.36              # visually centred capitals
    image = Image.new("RGB", (W, H), PALETTE[frame["background"]])
    if frame["word"]:
        drawing = ImageDraw.Draw(image)
        word = frame["word"]
        first_locked_letter = frame["locked_letters"][0]
        word_left = locked_letter_left - word.index(first_locked_letter) * letter_width
        for position, letter in enumerate(word):
            if frame["highlight_color"] and letter in frame["locked_letters"]:
                color = frame["highlight_color"]
            else:
                color = frame["text_color"]
            drawing.text((word_left + position * letter_width, baseline), letter, font=_font,
                         fill=PALETTE[color], anchor="ls")
    return image


def render(job):
    frame_number, frame, out_dir = job
    draw_frame(frame).save(out_dir / f"wordmovie_{frame_number:05d}.png", compress_level=6)


def timecode(frame_number):
    total_seconds, frames = divmod(frame_number, FPS)
    minutes, seconds = divmod(total_seconds, 60)
    return f"00:{minutes:02d}:{seconds:02d}:{frames:02d}"


def write_cue_sheet(plan, path):
    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["frame", "timecode", "section", "word", "background", "text", "highlight"])
        for frame_number, frame in enumerate(plan):
            writer.writerow([frame_number, timecode(frame_number), frame["section"],
                             frame["word"] or "(color frame)",
                             frame["background"],
                             frame["text_color"] if frame["word"] else "",
                             frame["highlight_color"] or ""])


def make_preview(plan, frames_per_section=12, columns=4, thumbnail_width=480):
    """One image: frames_per_section consecutive frames from the middle of each section."""
    section_middles, section_start = [], 0
    for _, seconds, _, _ in SECTIONS:
        frame_count = seconds * FPS
        section_middles.append(section_start + frame_count // 2)
        section_start += frame_count
    thumbnail_height = thumbnail_width * H // W
    rows_per_section = -(-frames_per_section // columns)   # divide, rounding up
    gap = 24
    sheet_width = columns * thumbnail_width
    sheet_height = len(section_middles) * (rows_per_section * thumbnail_height + gap) - gap
    sheet = Image.new("RGB", (sheet_width, sheet_height), (60, 60, 60))
    for section_index, first_frame in enumerate(section_middles):
        for offset in range(frames_per_section):
            thumbnail = draw_frame(plan[first_frame + offset]).resize(
                (thumbnail_width, thumbnail_height), Image.LANCZOS)
            x = (offset % columns) * thumbnail_width
            y = (section_index * (rows_per_section * thumbnail_height + gap)
                 + (offset // columns) * thumbnail_height)
            sheet.paste(thumbnail, (x, y))
    sheet.save(PREVIEW)
    print(f"Preview saved: {PREVIEW}")


def main():
    parser = argparse.ArgumentParser(description="Generate Word Movie frames.")
    parser.add_argument("--preview", action="store_true",
                        help="only render preview.png instead of all frames")
    options = parser.parse_args()

    if not FONT_PATH.exists():
        raise SystemExit(f"Font not found: {FONT_PATH}")
    check_words()
    plan = build_plan()
    total_frames = len(plan)
    print(f"{total_frames} frames = {total_frames / FPS:.1f} s at {FPS} fps")

    if options.preview:
        make_preview(plan)
        return

    run_dir = OUT_DIR / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    run_dir.mkdir(parents=True)  # new folder per run, so earlier runs are never overwritten
    cue_sheet = run_dir / "cue_sheet.csv"
    print(f"Writing to {run_dir}")
    write_cue_sheet(plan, cue_sheet)
    jobs = ((frame_number, frame, run_dir) for frame_number, frame in enumerate(plan))
    with Pool() as pool:
        for finished_count, _ in enumerate(pool.imap_unordered(render, jobs, chunksize=48), 1):
            if finished_count % 288 == 0 or finished_count == total_frames:
                print(f"  {finished_count}/{total_frames}")
    print(f"Done: {run_dir}")


if __name__ == "__main__":
    main()

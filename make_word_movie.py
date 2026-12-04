"""
random is seeded with SEED

24 fps, therefore 120 seconds × 24 frames = 2,880 frames

STRUCTURE (4 sections, 30 s each)
  1. "A"         0:00-0:30  words with only an A; the A is locked in one spot
  2. "I"         0:30-1:00  words with only an I; the I is locked in one spot
  3. "APPROACH"  1:00-1:30  two-word phrases (A word + I word); the A and the I
                            slide towards each other
  4. "AI"        1:30-2:00  "AI" words; A and I locked side by side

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

APPROACH SECTION (approach_frames)
  - Every frame shows a phrase: a word from the A list, then a word from the I
    list (all combinations are built automatically).
  - D = distance between the left edge of the A and the left edge of the I.
    It shrinks from START_GAP_CELLS to END_GAP_CELLS letter widths over the
    section, following EASING. The pair stays centred on the screen:
    A at W/2 - D/2, I at W/2 + D/2. The AI section then has D = 1 letter width,
    so the last small gap closes at the cut to 1:30.
  - For each frame, a phrase is only allowed if the space between the two words
    is WORD_GAP_MIN..WORD_GAP_MAX letter widths and the whole phrase stays
    EDGE_MARGIN pixels inside the frame. Among those, words shown in the last
    NO_REPEAT_WITHIN frames are left out (this is relaxed only when nothing is
    left), and the phrase sharing the fewest letters with the previous phrase
    wins. If no phrase fits at all, the closest fit is used and a warning is
    printed.

PLACEMENT (build_plan, draw_frame)
  - The font is monospaced, so every letter is exactly the same width.
  - In the A, I and AI sections the locked letter is drawn centred on the
    screen, and the rest of the word is shifted around it. So in LAND and STAR
    the A sits in exactly the same spot. (In "AI" the A is centred.)
  - Positions are in pixels, not whole letters, so the APPROACH movement is
    smooth.
  - Vertically, the text sits so that capital letters look centred.

COLOURS (build_plan, pick_colors)
  - Sections not in BLACK_SHARE (A and I): background is a random colour from
    PALETTE, never the same as the previous frame's; text is a random colour
    from PAIRS for that background (only readable combinations).
  - Sections in BLACK_SHARE (APPROACH and AI): the background is black with
    that probability (black may repeat); otherwise a non-black colour different
    from the previous frame's.
      On black: text white, A red, I yellow.
      On other colours: text from PAIRS (avoiding red and yellow if possible);
      A red and I yellow if readable on that background, otherwise another
      readable colour that differs from the text.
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

# --- APPROACH section: the A and the I slide towards each other ---
START_GAP_CELLS = 7.0      # A-to-I distance at the start, in letter widths
END_GAP_CELLS = 1.2        # A-to-I distance at the end (the AI section is 1.0)
EASING = "ease_in_out"     # "linear", "ease_in" or "ease_in_out"
WORD_GAP_MIN = 0.15        # allowed space between the two words, in letter widths
WORD_GAP_MAX = 2.0
EDGE_MARGIN = 60           # phrase must stay this many pixels inside the frame

# --- mostly-black backgrounds: section -> chance of a black background ---
# Sections not listed keep the full colour flicker.
BLACK_SHARE = {"APPROACH": 0.6, "AI": 0.6}
LOCKED_LETTER_COLORS = {"A": "red", "I": "yellow"}   # preferred A / I colours
TEXT_ON_BLACK = "white"

# Word lists. Rules checked automatically:
#   A words:  exactly one A, no I
#   I words:  exactly one I, no A
#   AI words: exactly one A and one I, with I right after A
A_WORDS = """
    LAND SAND HAND BAND STAR CAR DARK MARK PARK LAKE WAVE NAME GAME FRAME
    FLAME PLANE OCEAN LATE GATE SALT WATCH CATCH LAMP CAMP STAMP BLACK TRACK
    SPACE PLACE GRACE FACE TEAR YEAR HEART EARTH DREAM STREAM BEACH REACH
    TEACH BREAD SHADOW FLASH CRASH GLASS GRASS DANCE LAUGH CALM PALM SWAN
    SODA COMMA OPERA COBRA ZEBRA TUNDRA EXTRA HYENA
    TUBA SOFA PUMA YOGA COLA ORCA VODKA POLKA
""".split()
I_WORDS = """
    LIGHT NIGHT SIGHT MIND WIND KIND FILM SILK MILK LIP SHIP TRIP DRIP SKIN
    TWIN SPIN COIN POINT VOICE NOISE RISE WISE LINE FINE SMILE WHITE BITE
    KITE FIRE WIRE TIME CRIME PRISM LIMB BIRD THIRD SHIRT GIRL FIST MIST
    LIST TWIST QUIET STILL CHILL HILL FISH WISH PINK BLINK THINK DRINK
    SILVER RIVER WINTER MIRROR
    ICE INK IRON ISLE ITCH IDLE INCH ICON
    IDOL ITEM INDEX IVORY IGLOO
""".split()
AI_WORDS = """
    RAIN PAIN MAIN GAIN TRAIN PAINT SAINT FAITH WAIT BAIT CHAIR PAIR HAIR
    AIR DAILY MAIL TAIL SAIL NAIL RAIL FAIL TRAIL PLAIN CHAIN BRAIN DRAIN
    STAIN STAIR WAIST RAISE PRAISE BRAID MAID PAID LAID RAID SAID CLAIM AIM
    FAINT QUAINT DAISY DAIRY FAIRY HAIL WAIL VAIN STRAIN SPRAIN GRAIN
""".split()

# (name, seconds, locked letter(s), word list)
# APPROACH has no list of its own: it combines A_WORDS and I_WORDS.
SECTIONS = [
    ("A", 30, "A", A_WORDS),
    ("I", 30, "I", I_WORDS),
    ("APPROACH", 30, "AI", None),
    ("AI", 30, "AI", AI_WORDS),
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
# ======================================================================

_font = None


def get_font():
    global _font
    if _font is None:
        _font = ImageFont.truetype(str(FONT_PATH), FONT_SIZE)
    return _font


def letter_width():
    return get_font().getlength("M")   # every letter is this wide (monospaced)


def check_words():
    for section_name, _, locked_letters, words in SECTIONS:
        if words is None:   # APPROACH reuses the A and I lists, checked above
            continue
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
    if EASING not in ("linear", "ease_in", "ease_in_out"):
        raise SystemExit(f"Unknown EASING '{EASING}'")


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


def ease(progress):
    """progress goes 0 -> 1; returns the eased value, also 0 -> 1."""
    if EASING == "linear":
        return progress
    if EASING == "ease_in":
        return progress * progress
    return 3 * progress ** 2 - 2 * progress ** 3   # ease_in_out


def pick_background(section_name, last_background, randomizer):
    if section_name in BLACK_SHARE:
        if randomizer.random() < BLACK_SHARE[section_name]:
            return "black"   # black may repeat
        return randomizer.choice([color for color in PALETTE
                                  if color not in ("black", last_background)])
    return randomizer.choice([color for color in PALETTE if color != last_background])


def pick_colors(background, randomizer):
    """Text colour plus the colours of the A and the I (mostly-black sections)."""
    if background == "black":
        return TEXT_ON_BLACK, dict(LOCKED_LETTER_COLORS)
    readable = PAIRS[background]
    reserved = set(LOCKED_LETTER_COLORS.values())            # red and yellow
    text_choices = [color for color in readable if color not in reserved] or readable
    text_color = randomizer.choice(text_choices)
    letter_colors = {}
    for letter, preferred in LOCKED_LETTER_COLORS.items():
        if preferred in readable:
            letter_colors[letter] = preferred
            continue
        others = [color for color in readable
                  if color != text_color and color not in letter_colors.values()]
        others_unreserved = [color for color in others if color not in reserved]
        letter_colors[letter] = randomizer.choice(others_unreserved or others or readable)
    return text_color, letter_colors


def all_phrases():
    """Every (A word, I word) combination, with the numbers needed to place it."""
    phrases = []
    for first in A_WORDS:
        a_index = first.index("A")
        for second in I_WORDS:
            i_index = second.index("I")
            phrases.append({
                "first": first, "second": second,
                "a_index": a_index, "i_index": i_index,
                # letters from the A to the end of word 1 + letters before the I in word 2
                "letters_between": len(first) - a_index + i_index,
                "letters_from_i": len(second) - i_index,
                "letters": (set(first) | set(second)) - {"A", "I"},
            })
    return phrases


def phrase_misfit(phrase, distance, cell):
    """0 if the phrase fits at this A-to-I distance, otherwise how far off it is (pixels)."""
    a_x = W / 2 - distance / 2
    i_x = W / 2 + distance / 2
    word_gap = distance / cell - phrase["letters_between"]        # in letter widths
    left_edge = a_x - phrase["a_index"] * cell
    right_edge = i_x + phrase["letters_from_i"] * cell
    return (max(0, WORD_GAP_MIN - word_gap) * cell
            + max(0, word_gap - WORD_GAP_MAX) * cell
            + max(0, EDGE_MARGIN - left_edge)
            + max(0, right_edge - (W - EDGE_MARGIN)))


def choose_phrase(phrases, distance, cell, history, previous, frame_number, randomizer, notes):
    misfit = {id(phrase): phrase_misfit(phrase, distance, cell) for phrase in phrases}
    fitting = [phrase for phrase in phrases if misfit[id(phrase)] == 0]
    if fitting:
        # never reuse a word within NO_REPEAT_WITHIN frames; shrink that window only if needed
        for window in range(NO_REPEAT_WITHIN, -1, -1):
            recent = {word for shown_at, first, second in history
                      if frame_number - shown_at <= window for word in (first, second)}
            candidates = [phrase for phrase in fitting
                          if phrase["first"] not in recent and phrase["second"] not in recent]
            if candidates:
                break
        if window < NO_REPEAT_WITHIN:
            notes["relaxed"].append(frame_number)
    else:
        closest = min(misfit.values())
        candidates = [phrase for phrase in phrases if misfit[id(phrase)] == closest]
        print(f"WARNING: frame {frame_number} ({timecode(frame_number)}): no phrase fits, "
              f"using closest fit (off by {closest:.1f} px)")
    if previous is not None:
        shared = {id(phrase): len(phrase["letters"] & previous["letters"]) for phrase in candidates}
        fewest = min(shared.values())
        candidates = [phrase for phrase in candidates if shared[id(phrase)] == fewest]
    return randomizer.choice(candidates)


def build_plan():
    randomizer = random.Random(SEED)
    cell = letter_width()
    phrases = all_phrases()
    notes = {"relaxed": []}
    plan = []
    for section_name, seconds, locked_letters, words in SECTIONS:
        frame_count = seconds * FPS
        is_approach = section_name == "APPROACH"
        if not is_approach:
            word_sequence = order_words(words, locked_letters, frame_count, randomizer)
        last_background, previous_was_color_only = None, False
        history, previous_phrase = [], None
        for index_in_section in range(frame_count):
            frame_number = len(plan)
            background = pick_background(section_name, last_background, randomizer)
            last_background = background
            is_color_only = ((not previous_was_color_only) and index_in_section > 0
                             and randomizer.random() < COLOR_ONLY_CHANCE)
            previous_was_color_only = is_color_only
            if section_name in BLACK_SHARE:
                text_color, letter_colors = pick_colors(background, randomizer)
            else:
                text_color, letter_colors = randomizer.choice(PAIRS[background]), {}

            frame = {"section": section_name, "background": background,
                     "text_color": text_color, "letter_colors": letter_colors,
                     "pieces": [], "a_x": None, "i_x": None}   # pieces: (word, left x)
            if is_approach:
                progress = index_in_section / (frame_count - 1)
                gap_cells = START_GAP_CELLS + (END_GAP_CELLS - START_GAP_CELLS) * ease(progress)
                distance = gap_cells * cell
                if not is_color_only:
                    phrase = choose_phrase(phrases, distance, cell, history, previous_phrase,
                                           frame_number, randomizer, notes)
                    history.append((frame_number, phrase["first"], phrase["second"]))
                    previous_phrase = phrase
                    a_x = W / 2 - distance / 2
                    i_x = W / 2 + distance / 2
                    frame["pieces"] = [(phrase["first"], a_x - phrase["a_index"] * cell),
                                       (phrase["second"], i_x - phrase["i_index"] * cell)]
                    frame["a_x"], frame["i_x"] = a_x, i_x
            elif not is_color_only:
                word = word_sequence[index_in_section]
                locked_letter_left = W / 2 - cell / 2    # left edge of the locked letter
                word_left = locked_letter_left - word.index(locked_letters[0]) * cell
                frame["pieces"] = [(word, word_left)]
            plan.append(frame)
    if notes["relaxed"]:
        frames = notes["relaxed"]
        print(f"Note: APPROACH no-repeat rule relaxed on {len(frames)} frames "
              f"(between {timecode(frames[0])} and {timecode(frames[-1])}) "
              f"because too few phrases fit there")
    return plan


def draw_frame(frame):
    font = get_font()
    cell = letter_width()
    baseline = H / 2 + FONT_SIZE * 0.36              # visually centred capitals
    image = Image.new("RGB", (W, H), PALETTE[frame["background"]])
    drawing = ImageDraw.Draw(image)
    for word, word_left in frame["pieces"]:
        for position, letter in enumerate(word):
            color = frame["letter_colors"].get(letter, frame["text_color"])
            drawing.text((word_left + position * cell, baseline), letter, font=font,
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
        writer.writerow(["frame", "timecode", "section", "word", "background", "text",
                         "highlight", "a_x_px", "i_x_px"])
        for frame_number, frame in enumerate(plan):
            has_words = bool(frame["pieces"])
            highlight = " ".join(f"{letter}:{color}"
                                 for letter, color in frame["letter_colors"].items())
            writer.writerow([frame_number, timecode(frame_number), frame["section"],
                             " ".join(word for word, _ in frame["pieces"]) or "(color frame)",
                             frame["background"],
                             frame["text_color"] if has_words else "",
                             highlight if has_words else "",
                             "" if frame["a_x"] is None else f"{frame['a_x']:.2f}",
                             "" if frame["i_x"] is None else f"{frame['i_x']:.2f}"])


def make_preview(plan, frames_per_group=12, columns=4, thumbnail_width=480):
    """12 consecutive frames from the middle of each section, plus 12 APPROACH
    frames spread from its first to its last frame. Each tile shows its timecode."""
    groups, section_start = [], 0
    for section_name, seconds, _, _ in SECTIONS:
        frame_count = seconds * FPS
        middle = section_start + frame_count // 2
        groups.append([middle + offset for offset in range(frames_per_group)])
        if section_name == "APPROACH":
            last = section_start + frame_count - 1
            approach_spread = [section_start + round(k * (last - section_start) / (frames_per_group - 1))
                               for k in range(frames_per_group)]
        section_start += frame_count
    groups.append(approach_spread)

    label_font = ImageFont.truetype(str(FONT_PATH), 18)
    thumbnail_height = thumbnail_width * H // W
    rows_per_group = -(-frames_per_group // columns)   # divide, rounding up
    gap = 24
    sheet_width = columns * thumbnail_width
    sheet_height = len(groups) * (rows_per_group * thumbnail_height + gap) - gap
    sheet = Image.new("RGB", (sheet_width, sheet_height), (60, 60, 60))
    for group_index, frame_numbers in enumerate(groups):
        for offset, frame_number in enumerate(frame_numbers):
            thumbnail = draw_frame(plan[frame_number]).resize(
                (thumbnail_width, thumbnail_height), Image.LANCZOS)
            ImageDraw.Draw(thumbnail).text((8, 6), timecode(frame_number),
                                           font=label_font, fill=(150, 150, 150))
            x = (offset % columns) * thumbnail_width
            y = (group_index * (rows_per_group * thumbnail_height + gap)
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

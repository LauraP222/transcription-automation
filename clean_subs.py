import pysrt
import argparse
import re
import copy
from datetime import timedelta

def load_fillers(filler_file="fillers.txt"):
    """Lataa täytesanat tiedostosta."""
    try:
        with open(filler_file, "r", encoding="utf-8") as f:
            return [line.strip().lower() for line in f if line.strip()]
    except FileNotFoundError:
        return []

def clean_text(text, fillers):
    """Poistaa täytesanat ja peräkkäiset toistot."""
    words = text.split()
    cleaned = []
    last_word = None
    for w in words:
        lw = w.lower().strip(",.!?")
        if lw in fillers:
            continue
        if lw == last_word:
            continue
        cleaned.append(w)
        last_word = lw
    return " ".join(cleaned)

def split_text_into_sentences(text):
    """Jaa tekstin lauseisiin pisteen, huutomerkin tai kysymysmerkin mukaan."""
    sentence_endings = re.compile(r'([.!?])')
    parts = sentence_endings.split(text)
    sentences = []
    for i in range(0, len(parts) - 1, 2):
        sentence = parts[i].strip()
        punct = parts[i + 1]
        sentences.append((sentence + punct).strip())
    if len(parts) % 2 != 0 and parts[-1].strip():
        sentences.append(parts[-1].strip())
    return sentences

def split_segment_prefer_comma(text, max_chars=40, min_words=3):
    """Yrittää pilkkoa segmentin pilkun kohdalta, vain jos molemmat puolet ovat riittävän pitkiä."""
    words = text.split()
    if len(words) < (min_words * 2):
        return [text]

    split_points = []
    for i, token in enumerate(words, start=1):
        if token.endswith(","):
            split_points.append(i)

    for idx in split_points:
        left = words[:idx]
        right = words[idx:]
        if len(left) >= min_words and len(right) >= min_words:
            return [" ".join(left).strip(), " ".join(right).strip()]

    return [text]

def split_into_two_lines(text, max_chars=40):
    """Jakaa tekstin max kahdelle riville, pyrkien pitämään rivit mahdollisimman samanpituisina."""
    words = text.split()
    if not words:
        return [""], []

    if len(text) <= max_chars:
        return [text], []

    # Etsi tasapainoisin jako kahteen riviin
    best_balance = None
    best_split = None
    for i in range(1, len(words)):
        line1 = " ".join(words[:i])
        line2 = " ".join(words[i:])
        if len(line1) <= max_chars and len(line2) <= max_chars:
            diff = abs(len(line1) - len(line2))
            if best_balance is None or diff < best_balance:
                best_balance = diff
                best_split = (line1, line2)

    if best_split:
        return list(best_split), []

    # fallback perinteisellä logiikalla
    lines = []
    remaining_words = words.copy()
    for _ in range(2): 
        line_words = []
        while remaining_words:
            w = remaining_words[0]
            if len(" ".join(line_words + [w])) <= max_chars:
                line_words.append(remaining_words.pop(0))
            else:
                break
        if line_words:
            lines.append(" ".join(line_words))
        elif remaining_words:
            lines.append(remaining_words.pop(0))
    return lines, remaining_words

def timedelta_to_subriptime(td: timedelta):
    """Muunna timedelta SubRipTimeksi."""
    total_ms = int(td.total_seconds() * 1000)
    hours, remainder = divmod(total_ms, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    seconds, milliseconds = divmod(remainder, 1000)
    return pysrt.SubRipTime(hours=hours, minutes=minutes, seconds=seconds, milliseconds=milliseconds)

def apply_cps_limit(subs, cps_limit=20):
    """Tarkistaa että CPS ≤ raja ja pidentää tarvittaessa aikaväliä."""
    for i, sub in enumerate(subs):
        text_length = len(sub.text.replace("\n", " "))
        min_duration = text_length / cps_limit if text_length else 1.0

        start = sub.start.ordinal / 1000
        end = sub.end.ordinal / 1000
        duration = end - start

        if duration < min_duration:
            new_end_time = start + min_duration
            if i < len(subs) - 1:
                next_start = subs[i + 1].start.ordinal / 1000
                new_end_time = min(new_end_time, next_start - 0.1)

            new_end_ms = int(new_end_time * 1000)
            sub.end = pysrt.SubRipTime.from_ordinal(new_end_ms)
    return subs

def merge_adjacent_segments(subs, max_chars=40):
    """Yhdistää peräkkäiset segmentit, jos edellinen loppuu pilkkuun ja tekstit mahtuvat yhteen."""
    if not subs:
        return []

    merged = [subs[0]]
    for sub in subs[1:]:
        last = merged[-1]

        # tarkistus: edellinen segmentti päättyy pilkkuun
        if not last.text.strip().endswith(","):
            merged.append(sub)
            continue

        # yritetään yhdistää
        combined_text = last.text + "\n" + sub.text

        # max 2 riviä, kumpikin ≤ max_chars merkkiä
        lines = combined_text.split("\n")
        if all(len(line) <= max_chars for line in lines) and len(lines) <= 2:
            last.text = combined_text
            last.end = sub.end
        else:
            merged.append(sub)
    return merged

def fix_too_short_segments(subs, min_words=2, max_chars=40):
    """
    Yhdistää liian lyhyet (alle min_words) segmentit seuraavaan, 
    jos mahdollista ja jos ei ole lauseen lopetusmerkkiä.
    """
    if not subs:
        return []

    fixed = []
    i = 0
    while i < len(subs):
        sub = subs[i]
        words = sub.text.replace("\n", " ").split()

        # jos segmentti on liian lyhyt
        if len(words) <= min_words and i < len(subs) - 1:
            next_sub = subs[i + 1]

            # jos ei lopu pisteeseen/huutomerkkiin/kysymysmerkkiin
            if not sub.text.strip().endswith((".", "!", "?")):
                combined_text = sub.text + " " + next_sub.text
                lines = combined_text.split("\n")

                # tarkista merkkirajat (max kahdella rivillä)
                if all(len(line) <= max_chars for line in lines) and len(lines) <= 2:
                    # yhdistä aikavälit
                    new_sub = copy.deepcopy(sub)
                    new_sub.text = combined_text
                    new_sub.end = next_sub.end
                    fixed.append(new_sub)
                    i += 2
                    continue

        fixed.append(sub)
        i += 1

    return fixed

def mark_incomplete_segments(subs):
    """
    Lisää '-' segmentin loppuun, jos se ei pääty pisteeseen, huutomerkkiin tai kysymysmerkkiin.
    """
    for sub in subs:
        text = sub.text.rstrip()
        if not text.endswith((".", "!", "?")):
            if not text.endswith("-"):
                sub.text = text + " -"
    return subs

def process_subs(input_file, output_file, max_chars=40, min_words_segment=3, cps_limit=20):
    subs = pysrt.open(input_file, encoding="utf-8")
    fillers = load_fillers()
    final_subs = []

    for orig_sub in subs:
        text = clean_text(orig_sub.text, fillers)
        if not text.strip():
            continue

        # pilko alkuperäinen sub lauseisiin
        sentences = split_text_into_sentences(text)
        new_segments = []
        for sentence in sentences:
            words = sentence.split()
            if len(words) < min_words_segment and new_segments:
                new_segments[-1] += " " + sentence
            else:
                new_segments.append(sentence)

        # kerää tämän subin segmentit
        segs_for_this_sub = []
        for seg in new_segments:
            comma_segments = split_segment_prefer_comma(seg, max_chars, min_words_segment)
            for cseg in comma_segments:
                segs_for_this_sub.append(cseg)

        # testaa jos koko sub mahtuu kahdelle riville
        big_text = " ".join(segs_for_this_sub)
        lines, overflow_words = split_into_two_lines(big_text, max_chars)
        if not overflow_words:
            # ✅ Kaikki mahtuu yhteen subiin -> käytä alkuperäistä aikaväliä
            new_sub = copy.deepcopy(orig_sub)
            new_sub.text = "\n".join(lines)
            final_subs.append(new_sub)
        else:
            # tarvitaan jako useampaan segmenttiin tämän subin sisällä
            seg_defs = []
            for cseg in segs_for_this_sub:
                overflow = cseg
                while overflow:
                    lines, overflow_words = split_into_two_lines(overflow, max_chars)
                    seg_defs.append({
                        "text": "\n".join(lines),
                        "words": len(" ".join(lines).split())
                    })
                    overflow = " ".join(overflow_words) if overflow_words else ""

            # jaa aikaväli suhteessa sanoihin
            start = timedelta(hours=orig_sub.start.hours, minutes=orig_sub.start.minutes,
                              seconds=orig_sub.start.seconds, milliseconds=orig_sub.start.milliseconds)
            end = timedelta(hours=orig_sub.end.hours, minutes=orig_sub.end.minutes,
                            seconds=orig_sub.end.seconds, milliseconds=orig_sub.end.milliseconds)
            total_duration = (end - start).total_seconds()
            total_words = sum(seg['words'] for seg in seg_defs) or 1
            elapsed = 0.0

            for seg in seg_defs:
                share = seg['words'] / total_words
                seg_duration = total_duration * share
                seg_start_td = start + timedelta(seconds=elapsed)
                seg_end_td = start + timedelta(seconds=elapsed + seg_duration)
                elapsed += seg_duration

                new_sub = copy.deepcopy(orig_sub)
                new_sub.text = seg["text"]
                new_sub.start = timedelta_to_subriptime(seg_start_td)
                new_sub.end = timedelta_to_subriptime(seg_end_td)
                final_subs.append(new_sub)

    # Yhdistä lähisegmentit jos mahtuvat rajoituksiin JA pilkku välissä
    final_subs = merge_adjacent_segments(final_subs, max_chars=max_chars)

    # Korjaa liian lyhyet segmentit (yhdistä seuraavaan, jos järkevää)
    final_subs = fix_too_short_segments(final_subs, min_words=2, max_chars=max_chars)

    # Lisää "-" kesken jääviin segmentteihin
    final_subs = mark_incomplete_segments(final_subs)

    # CPS-raja
    final_subs = apply_cps_limit(final_subs, cps_limit=cps_limit)

    # Kirjoita SRT
    with open(output_file, "w", encoding="utf-8") as f:
        for i, sub in enumerate(final_subs, start=1):
            f.write(f"{i}\n")
            f.write(f"{sub.start} --> {sub.end}\n")
            f.write(sub.text + "\n\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Siivoa ja paranna SRT-tekstitykset")
    parser.add_argument("input", help="Syötetiedosto (SRT)")
    parser.add_argument("output", help="Tulostiedosto (SRT)")
    parser.add_argument("--max-chars", type=int, default=40, help="Maksimimerkit per rivi")
    parser.add_argument("--min-words-segment", type=int, default=3, help="Minimisanojen määrä per segmentti")
    parser.add_argument("--cps", type=int, default=20, help="Maksimi characters per second")
    args = parser.parse_args()

    process_subs(args.input, args.output,
                 max_chars=args.max_chars,
                 min_words_segment=args.min_words_segment,
                 cps_limit=args.cps)
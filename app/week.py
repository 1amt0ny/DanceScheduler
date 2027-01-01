"""The rules for making a week of classes. No screen code and no files in here."""

NEW, PRACTICING, KNOWN = 0, 1, 2
APART = 3  # not in the week, only for the USB drives she fills herself
FLEXIBILITY = 2  # a class can be this many minutes shorter or longer


def length(songs):
    return sum(song["seconds"] for song in songs)


def plan_week(songs, days, minutes=60, turn=0):
    """Share songs over the classes of a week. Returns one list of song ids for each class.

    1. Every song gets one class first, so nothing is forgotten.
    2. New songs then go in every class, and songs being practiced in three, while there is room.
    3. Leftover time is filled with the songs that have had the least of their share.
    A song is never twice in one class. Another turn gives another mix. Songs kept apart stay out.
    """
    songs = [song for song in songs if song["kind"] != APART]
    if not songs or days < 1:
        return [[] for _ in range(days)]
    longest, shortest = (minutes + FLEXIBILITY) * 60, (minutes - FLEXIBILITY) * 60
    classes = [[] for _ in range(days)]
    plays = {song["id"]: 0 for song in songs}
    want = {NEW: days, PRACTICING: min(3, days), KNOWN: 1}
    start = turn * 7 % len(songs)
    order = songs[start:] + songs[:start]

    def put(song):
        fits = [day for day in range(days)
                if song not in classes[day] and length(classes[day]) + song["seconds"] <= longest]
        if fits:
            day = min(fits, key=lambda d: (length(classes[d]), (d + turn) % days))
            classes[day].append(song)
            plays[song["id"]] += 1

    def put_all(kind):
        for song in order:
            if song["kind"] == kind:
                put(song)

    for kind in (KNOWN, PRACTICING, NEW):
        put_all(kind)
    for _ in range(want[NEW] - 1):
        put_all(NEW)
    for _ in range(want[PRACTICING] - 1):
        put_all(PRACTICING)

    for one in classes:
        while length(one) < shortest:
            fits = [song for song in order if song not in one and length(one) + song["seconds"] <= longest]
            if not fits:
                break
            song = min(fits, key=lambda s: plays[s["id"]] / want[s["kind"]])
            one.append(song)
            plays[song["id"]] += 1
        one.sort(key=lambda s: s["kind"])
    return [[song["id"] for song in one] for one in classes]


def left_out(songs, week):
    """The songs that should be in the week but are in no class."""
    used = {song_id for one in week for song_id in one}
    return [song for song in songs if song["kind"] != APART and song["id"] not in used]

"""Turn the songs and videos she saved into MP3 files a basic speaker can play."""
import os
import re
import subprocess

import imageio_ffmpeg

SOUND_FILES = (".mp3", ".m4a", ".aac", ".wav", ".aif", ".aiff", ".flac", ".ogg", ".opus", ".wma", ".caf",
               ".mp4", ".mov", ".m4v", ".webm", ".mkv", ".flv", ".avi", ".ts", ".3gp")


class NoSound(Exception):
    """The file can't be read, or it has no sound in it."""


def _ffmpeg(*args):
    # creationflags and stdin are set so ffmpeg never waits for the keyboard
    return subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-nostdin", *args],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def look(path):
    """Read a file's sound format and length: (codec, sample rate, seconds)."""
    text = _ffmpeg("-i", path).stdout.decode("utf-8", "replace")
    sound = re.search(r"Stream #.*?Audio: (\w+).*?(\d+) Hz", text)
    if not sound:
        raise NoSound(path)
    length = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", text)
    seconds = 0.0
    if length:
        hours, minutes, rest = length.groups()
        seconds = int(hours) * 3600 + int(minutes) * 60 + float(rest)
    return sound.group(1), int(sound.group(2)), seconds


def make_mp3(source, target):
    """Write all of source's sound to target as MP3 and return its length in seconds.

    An MP3 is copied as it is, so it loses no quality. Pictures and tags are left out,
    because some basic players trip over them.
    """
    codec, rate, _ = look(source)
    if codec.startswith("mp3") and rate in (44100, 48000):
        sound = ["-c:a", "copy"]
    else:
        sound = ["-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100", "-ac", "2"]
    return _write(source, target, ["-map", "0:a:0", "-vn", "-sn", "-dn", *sound])


def cut(source, target, pieces):
    """Write only some pieces of source to target, one after another. Returns the length in seconds.

    pieces is a list of [from, to] in seconds. Each piece fades in and out for a hundredth of a
    second, so a join doesn't click.
    """
    steps, names = [], ""
    for n, (start, end) in enumerate(pieces):
        fade = min(0.01, (end - start) / 4)
        steps.append(f"[0:a:0]atrim={start:.3f}:{end:.3f},asetpts=PTS-STARTPTS,"
                     f"afade=t=in:d={fade:.4f},afade=t=out:st={end - start - fade:.4f}:d={fade:.4f}[p{n}]")
        names += f"[p{n}]"
    steps.append(f"{names}concat=n={len(pieces)}:v=0:a=1[out]")
    return _write(source, target, ["-filter_complex", ";".join(steps), "-map", "[out]",
                                   "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100", "-ac", "2"])


def _write(source, target, how):
    """Run ffmpeg into a side file, and only put it at target when it came out right."""
    partial = target + ".part"
    done = _ffmpeg("-y", "-i", source, *how, "-map_metadata", "-1", "-id3v2_version", "3", "-f", "mp3", partial)
    try:
        if done.returncode != 0 or not os.path.getsize(partial):
            raise NoSound(source)
        seconds = look(partial)[2]
        if seconds < 1:
            raise NoSound(source)
        os.replace(partial, target)
    except OSError:
        raise NoSound(source)
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    return seconds

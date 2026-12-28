"""Read-only checks for gaps and repeated part numbers in queue filenames."""
from collections import Counter, defaultdict
import os
import re


_PART = re.compile(r"(.+\.part)([0-9]{1,9})(\.rar)|(.+\.(?:zip|7z|rar)\.)([0-9]{3,9})", re.I)


def check_parts(files):
    """Return one report per sequence. Work scales with queue size, not part numbers."""
    groups = defaultdict(list)
    for directory, filename in files:
        match = _PART.fullmatch(filename)
        if not match:
            continue
        prefix, digits, suffix, split_prefix, split_digits = match.groups()
        key = directory, prefix or split_prefix, suffix or ""
        groups[key].append(digits or split_digits)

    reports = []
    for (directory, prefix, suffix), numbers in groups.items():
        counts = Counter(map(int, numbers))
        width = min(map(len, numbers))

        def name(number):
            return f"{prefix}{number:0{width}d}{suffix}"

        issues = []
        expected = 1
        for number in sorted(counts):
            if number == 0:
                issues.append("Unexpected part zero: " + name(0))
            if number > expected:
                gap = name(expected)
                if number > expected + 1:
                    gap += " to " + name(number - 1)
                issues.append("Missing: " + gap)
            if counts[number] > 1:
                issues.append(f"Repeated part number: {number} ({counts[number]} entries)")
            expected = number + 1
        label = os.path.join(directory, prefix + "*" + suffix)
        reports.append((label, issues))
    return reports

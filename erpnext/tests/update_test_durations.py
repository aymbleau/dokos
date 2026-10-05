"""Rebuild test_durations.json from the logs of green `tests` CI jobs.

run-parallel-tests splits shards on these durations (see dodock's
frappe/parallel_test_runner.py). Download every shard log of a few green
pipelines, then:

    python erpnext/tests/update_test_durations.py logs/*.txt > erpnext/tests/test_durations.json

A file's duration is the time between its test class header and the next
one, taking the median across logs. Files missing from the JSON get the
median duration, so a stale file only degrades the balance.
"""

import collections
import datetime
import json
import re
import statistics
import sys

HEADER = re.compile(r"^(\S+Z) \S+ (erpnext(?:\.\w+)+)\.(Test\w*)\s*$")
SCRIPT_END = re.compile(r"section_end:\d+:step_script")


def parse_time(stamp: str) -> datetime.datetime:
	return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def file_durations(log_path: str) -> dict[str, float]:
	marks, end = [], None
	with open(log_path, errors="ignore") as f:
		for line in f:
			if match := HEADER.match(line):
				marks.append((parse_time(match.group(1)), match.group(2)))
			elif marks and SCRIPT_END.search(line):
				end = parse_time(line.split()[0])
	if not marks or not end:
		return {}

	durations = collections.defaultdict(float)
	for (start, module), (stop, _) in zip(marks, [*marks[1:], (end, None)], strict=True):
		durations[module.replace(".", "/") + ".py"] += (stop - start).total_seconds()
	return durations


def main(log_paths: list[str]) -> None:
	samples = collections.defaultdict(list)
	for path in log_paths:
		for test_file, seconds in file_durations(path).items():
			samples[test_file].append(seconds)
	durations = {name: round(statistics.median(values)) for name, values in sorted(samples.items())}
	json.dump(durations, sys.stdout, indent="\t")
	sys.stdout.write("\n")


if __name__ == "__main__":
	main(sys.argv[1:])

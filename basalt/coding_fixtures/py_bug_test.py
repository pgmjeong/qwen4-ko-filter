import sys

def run(merge_intervals):
    cases = [
        ([(1, 3), (2, 6), (8, 10)], [(1, 6), (8, 10)]),
        ([(1, 10), (2, 3)], [(1, 10)]),
        ([(5, 7), (1, 2), (2, 4)], [(1, 4), (5, 7)]),
        ([], []),
        ([(1, 5), (2, 3), (4, 4)], [(1, 5)]),
    ]
    fails = 0
    for given, want in cases:
        got = [tuple(x) for x in merge_intervals(list(given))]
        if got != want:
            print("FAIL", given, "got", got)
            fails += 1
    print("FAILED %d" % fails if fails else "PASS")
    return fails

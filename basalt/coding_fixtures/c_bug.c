#include <stddef.h>

int find_first_greater_or_equal(const int *values, size_t count, int target)
{
    size_t lo = 0;
    size_t hi = count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (values[mid] <= target) {
            lo = mid + 1;
        } else {
            hi = mid;
        }
    }
    return lo < count ? (int)lo : -1;
}

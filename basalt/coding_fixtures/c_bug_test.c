#include <stdio.h>
int find_first_greater_or_equal(const int *values, size_t count, int target);
static int ref(const int *v, size_t n, int t) { for (size_t i = 0; i < n; ++i) if (v[i] >= t) return (int)i; return -1; }
int main(void)
{
    const int a[] = {1, 3, 3, 3, 5, 8, 13};
    const size_t n = sizeof(a) / sizeof(a[0]);
    int fails = 0;
    for (int t = -1; t <= 15; ++t) {
        if (find_first_greater_or_equal(a, n, t) != ref(a, n, t)) { printf("FAIL target=%d\n", t); fails++; }
    }
    if (find_first_greater_or_equal(a, 0, 3) != -1) { printf("FAIL empty\n"); fails++; }
    printf(fails ? "FAILED %d\n" : "PASS\n", fails);
    return fails != 0;
}

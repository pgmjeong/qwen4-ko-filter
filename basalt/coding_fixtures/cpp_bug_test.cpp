#include <cstdio>
#include <string>
#include <vector>
std::vector<std::string> split_fields(const std::string& line, char delimiter);
static int check(const std::string& in, std::vector<std::string> want)
{
    auto got = split_fields(in, ',');
    if (got != want) { std::printf("FAIL \"%s\" got %zu fields\n", in.c_str(), got.size()); return 1; }
    return 0;
}
int main()
{
    int fails = 0;
    fails += check("a,b,c", {"a", "b", "c"});
    fails += check("a,,c", {"a", "", "c"});
    fails += check("a,b,", {"a", "b", ""});
    fails += check("one", {"one"});
    fails += check("", {""});
    std::printf(fails ? "FAILED %d\n" : "PASS\n", fails);
    return fails != 0;
}

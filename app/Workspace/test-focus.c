#include "focus.h"
#include <stdio.h>

static int failures;
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d failed: %s\n",__LINE__,#x); ++failures; } } while(0)
int main(void) {
    const WindowKey terminal = {11,51}, report = {22,77}, private = {22,78};
    WindowKey list[] = {terminal, report};
    Focus f = {0};
    follow(&f, private, list, 2, 0);
    CHECK(!f.active.window);
    follow(&f, terminal, list, 2, 10);
    follow(&f, terminal, list, 2, 310);
    CHECK(same(f.active,terminal));
    follow(&f, report, list, 2, 400);
    follow(&f, private, list, 2, 510);
    follow(&f, report, list, 2, 700);
    CHECK(same(f.active,terminal));
    follow(&f, report, list, 2, 1000);
    CHECK(same(f.active,report));
    follow(&f, private, list, 2, 1100);
    follow(&f, private, list, 2, 1600);
    CHECK(same(f.active,report));
    follow(&f, (WindowKey){33,51}, list, 2, 1700);
    follow(&f, (WindowKey){33,51}, list, 2, 2300);
    CHECK(same(f.active,report));
    follow(&f, private, list, 1, 2400);
    CHECK(!f.active.window);
    follow(&f, terminal, list, 1, 2600);
    follow(&f, terminal, list, 0, 3000);
    CHECK(!f.active.window);
    return failures != 0;
}

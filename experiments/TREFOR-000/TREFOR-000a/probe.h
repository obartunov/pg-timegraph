#include <stdio.h>
static int seq, act, parent;
static char site;

static void enter(char use) {
    parent = ++act;
    site = use;
    printf("r1 %d %c %d enter - 0 -\n", ++seq, use, parent);
}
static void leave(void) {
    printf("r1 %d %c %d leave - 0 -\n", ++seq, site, parent);
    site = 0;
}

/* One shared function, no inlining. One level of nesting in this fixture. */
#if defined(__GNUC__) && !defined(__clang__)
__attribute__((noinline,noclone))
#else
__attribute__((noinline))
#endif
static void child(void) {
    ++act;
    ++seq;
    printf("r1 %d I %d hit 42 %d %c/I\n", seq, act, parent, site);
}

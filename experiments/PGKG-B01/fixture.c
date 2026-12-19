/* Standalone model of the Genie WAL decision, not a PostgreSQL build. */
enum { UNMODIFIED, ADDITEMS, REPLACE };
struct State { int summarize; };
struct Segment { int action; };
static void record_action(int action) { (void)action; }
int decide(struct State *state, struct Segment *seginfo)
{
    if (state && state->summarize && seginfo->action == ADDITEMS)
        seginfo->action = REPLACE;
    record_action(seginfo->action);
    return seginfo->action;
}
int main(int argc, char **argv)
{
    (void)argv;
    struct State off = {0}, on = {1};
    struct Segment a = {ADDITEMS}, b = {REPLACE};
    if (argc == 1) return decide(&on, &a) != REPLACE;
    if (argc == 2) return decide(&off, &a) != ADDITEMS;
    if (argc == 3) return decide(0, &a) != ADDITEMS;
    return decide(&on, &b) != REPLACE;
}

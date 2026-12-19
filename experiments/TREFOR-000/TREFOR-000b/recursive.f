      int main(int argc, char **argv){
  if (argc!=2) return 1;
  runtime_init();
  for (const char *p=argv[1]; *p; ++p) {
    if (*p!='A' && *p!='B') return 2;
    if (*p=='A') {
      enter_root('A');
      log '-->Entering Node %_a:'
      log '-->Entering Node %_a_inner:'
      nest(3);
log '<--Leaving  Node %_a_inner:'
log '<--Leaving  Node %_a:'
      leave_root();
    } else {
      enter_root('B');
      log '-->Entering Node %_a:'
      log '-->Entering Node %_a_inner:'
      nest(3);
log '<--Leaving  Node %_a_inner:'
log '<--Leaving  Node %_a:'
      leave_root();
    }
  }
  return 0;
}

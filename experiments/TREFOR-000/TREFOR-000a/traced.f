      int main(int argc, char **argv){
  if (argc!=2) return 1;
  for (const char *p=argv[1]; *p; ++p) {
    if (*p=='A') {
      enter('A');
      log '-->Entering Node %_a:'
      log '-->Entering Node %_a_inner:'
      child();
log '<--Leaving  Node %_a_inner:'
log '<--Leaving  Node %_a:'
      leave();
    } else {
      enter('B');
      log '-->Entering Node %_a:'
      log '-->Entering Node %_a_inner:'
      child();
log '<--Leaving  Node %_a_inner:'
log '<--Leaving  Node %_a:'
      leave();
    }
  }
  return 0;
}

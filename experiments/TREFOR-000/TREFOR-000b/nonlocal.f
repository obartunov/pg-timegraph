      int main(int argc, char **argv){
  if (argc!=2) return 1;
  runtime_init();
  input = argv[1];
  for (pos=0; input[pos]; ++pos) {
    char branch;
    int abnormal;
    if (input[pos]!='A' && input[pos]!='a' &&
        input[pos]!='B' && input[pos]!='b') return 2;
    branch = (input[pos]=='A' || input[pos]=='a') ? 'A' : 'B';
    abnormal = (input[pos]=='A' || input[pos]=='B');
    if (setjmp(escape)==0) {
      if (branch=='A') {
        enter_root('A');
        log '-->Entering Node %_a:'
      log '-->Entering Node %_a_inner:'
      nest_or_escape(3,abnormal);
log '<--Leaving  Node %_a_inner:'
log '<--Leaving  Node %_a:'
        leave_root();
      } else {
        enter_root('B');
        log '-->Entering Node %_a:'
      log '-->Entering Node %_a_inner:'
      nest_or_escape(3,abnormal);
log '<--Leaving  Node %_a_inner:'
log '<--Leaving  Node %_a:'
        leave_root();
      }
    } else {
      recover_after_longjmp();
    }
  }
  return 0;
}
